import argparse
import json
import logging
import os
import re
import sys
from pathlib import Path
from secrets import token_urlsafe

import uvicorn

from .application.base import SafeErrors, uid
from .application.evaluation import evaluate, evaluate_dynamic
from .application.noninteractive import scan
from .application.purge import purge
from .application.schema import Config, Secret
from .bootstrap import create_app, service_for
from .domain.safety import Problem, canonical, require
from .infrastructure.contracts import document
from .infrastructure.db import single_writer
from .infrastructure.lab import lab

ROOT = Path(__file__).resolve().parents[3]
SUITE = ROOT / "fixtures" / "demo-report-app"


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **(kwargs | {"allow_abbrev": False}))

    def error(self, message):
        raise Problem()


class SafeLog(logging.Filter):
    def __init__(self, cleaner):
        super().__init__()
        self.cleaner = cleaner

    def filter(self, record):
        record.msg = self.cleaner.clean(record.getMessage().split("?")[0])
        record.args = ()
        record.exc_info = record.exc_text = record.stack_info = None
        return True


def serve(args):
    require(1 <= args.port <= 65535)
    code = token_urlsafe(32)
    token = os.environ.get("DEVAUDIT_TOKEN") or token_urlsafe(32)
    app = create_app(
        args.root, args.database, args.port, token, code, args.unauthorized_threshold
    )
    handler = logging.StreamHandler()
    handler.addFilter(SafeLog(app.state.service.cleaner))
    logging.basicConfig(handlers=[handler], level=logging.WARNING, force=True)
    print(f"http://127.0.0.1:{args.port}/?code={code}", flush=True)
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=args.port,
        access_log=False,
        log_config=None,
        proxy_headers=False,
        server_header=False,
    )


def config_from_yaml(data):
    require(isinstance(data, dict))
    if "project" in data:
        require(data.keys() <= {"project", "inputs", "runtime", "ai_provider"})
        config = {}
        for name in ("project", "inputs", "runtime"):
            group = data.get(name, {})
            require(isinstance(group, dict) and not config.keys() & group.keys())
            config.update(group)
        ai = data.get("ai_provider", {})
        require(isinstance(ai, dict) and ai.keys() <= {"mode", "profile_ref"})
        for name, field in (
            ("mode", "ai_provider_mode"),
            ("profile_ref", "ai_profile_id"),
        ):
            if name in ai:
                require(field not in config)
                config[field] = ai[name]
    else:
        config = data.copy()
    policy = config.get("blocking_policy", {})
    require(isinstance(policy, dict))
    for short in ("min_severity", "category_overrides"):
        if short in policy:
            require("blocking_" + short not in policy)
            policy["blocking_" + short] = policy.pop(short)
    return Config.model_validate(config).model_dump()


def create_project(service, path, allowed):
    raw = service.inputs.bytes(str(Path(os.path.abspath(path))), {"exclude_globs": []})
    config = config_from_yaml(document(raw))
    credentials = []
    for auth in config["auth_profiles"]:
        ref = auth["secret_ref"]
        require(re.fullmatch(r"env:[A-Za-z_][A-Za-z0-9_]*", ref))
        name = ref[4:]
        require(name in allowed and os.environ.get(name))
        value = os.environ[name]
        service.cleaner.remember(value)
        credentials.append(value)
    pid = service.save(config | {"auth_profiles": []}, uid())["project_id"]
    if credentials:
        for auth, value in zip(config["auth_profiles"], credentials):
            response = service.secret(
                Secret(scope="target", project_id=pid, role=auth["role"], value=value)
            )
            auth["secret_ref"] = response["secret_ref"]
        service.save(config, None, pid)
    return pid


def run_scan(args):
    require(args.non_interactive or args.on_gate == "fail")
    path = args.project or (args.root or Path.cwd()) / "devaudit.project.yaml"
    root = args.root or (Path.cwd() if args.project_id else path.absolute().parent)
    service = service_for(root, args.database, None)
    pid = args.project_id
    if pid is None:
        pid = create_project(service, path, args.allow_env)
    else:
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,160}", pid))
    result, status = scan(service, pid, args.on_gate)
    print(canonical(service.cleaner.clean(result)))
    return status


def run_purge(args):
    require(args.database.is_file())
    if args.batch is not None:
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,160}", args.batch))
    service = service_for(args.root, args.database, None, initialize=False)

    def notify(rows):
        print(
            canonical(
                {"dry_run": args.dry_run, "batches": service.cleaner.clean(rows)}
            ),
            flush=True,
        )

    purge(service, args.batch, args.older_than_days, args.dry_run, notify)
    if not args.dry_run:
        print(canonical({"completed": True}))
    return 0


def main(argv=None):
    parser = Parser(prog="devaudit")
    commands = parser.add_subparsers(required=True, dest="action")
    run = commands.add_parser("serve")
    run.add_argument("--unauthorized-threshold", type=int, default=2)
    run.add_argument("--port", type=int, default=8765)
    run.add_argument("--root", type=Path, default=Path.cwd())
    run.add_argument("--database", type=Path, default=Path("data/devaudit.db"))
    check = commands.add_parser("scan")
    project = check.add_mutually_exclusive_group()
    project.add_argument("--project", type=Path)
    project.add_argument("--project-id")
    check.add_argument("--allow-env", action="append", default=[])
    check.add_argument("--root", type=Path)
    check.add_argument("--database", type=Path, default=Path("data/devaudit.db"))
    check.add_argument("--non-interactive", action="store_true")
    check.add_argument("--on-gate", choices=["fail", "static-only"], default="fail")
    clean = commands.add_parser("purge")
    clean.add_argument("--root", type=Path, default=Path.cwd())
    clean.add_argument("--database", type=Path, default=Path("data/devaudit.db"))
    target = clean.add_mutually_exclusive_group(required=True)
    target.add_argument("--batch")
    target.add_argument("--older-than-days", type=int)
    clean.add_argument("--dry-run", action="store_true")
    blind = commands.add_parser("blind")
    blind.add_argument("--root", type=Path, required=True)
    blind.add_argument("--out", type=Path, required=True)
    blind.add_argument("--sample-id", required=True)
    bench = commands.add_parser("eval")
    bench.add_argument("--suite", choices=["demo-report-app"], required=True)
    bench.add_argument(
        "--experiment",
        choices=["E0-static", "E0", "E1", "E1b", "E2", "E3", "E4"],
        required=True,
    )
    bench.add_argument("--database", type=Path, default=Path("data/eval.db"))
    argv = sys.argv[1:] if argv is None else argv
    try:
        with SafeErrors():
            args = parser.parse_args(argv)
            if args.action == "blind":
                from .application.blind import run
                from .infrastructure.blind import Sample

                return run(Sample(args.root, args.out), args.sample_id)
            with single_writer(args.database):
                return dispatch(args)
    except Problem as exc:
        print(
            canonical(
                {"code": exc.body["code"], "message": "请检查参数、数据库和授权输入"}
            )
        )
        return 3 if argv and argv[0] in ("scan", "purge") else 2


def dispatch(args):
    if args.action == "scan":
        return run_scan(args)
    if args.action == "purge":
        return run_purge(args)
    if args.action == "serve":
        serve(args)
        return 0
    print(canonical({"suite": args.suite, "experiment": args.experiment}))
    service = service_for(SUITE, args.database, None)

    def gold():
        rows = json.loads(service.inputs.bytes("golden.json", {"exclude_globs": []}))
        if args.experiment in ("E1b", "E2", "E3", "E4"):
            rows.extend(
                json.loads(
                    service.inputs.bytes("golden-m1b.json", {"exclude_globs": []})
                )
            )
        return rows

    def gold_m2():
        return json.loads(service.inputs.bytes("golden-m2.json", {"exclude_globs": []}))

    def gold_m3():
        return json.loads(service.inputs.bytes("golden-m3.json", {"exclude_globs": []}))

    if args.experiment == "E0-static":
        result = evaluate(service, gold)
    else:
        with lab(
            SUITE,
            teaching_pages=args.experiment in ("E1b", "E2", "E3", "E4"),
            teaching_e2e=args.experiment == "E4",
        ) as sandbox:
            result = evaluate_dynamic(
                service,
                gold,
                sandbox,
                args.experiment,
                gold_m2 if args.experiment in ("E2", "E3", "E4") else None,
                gold_m3 if args.experiment == "E4" else None,
            )
    print(canonical(result))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
