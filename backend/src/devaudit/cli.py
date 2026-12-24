import argparse
import json
import logging
import os
from pathlib import Path
from secrets import token_urlsafe

import uvicorn

from .application.base import SafeErrors
from .application.evaluation import evaluate, evaluate_dynamic
from .bootstrap import create_app, service_for
from .domain.safety import Problem, canonical, require
from .infrastructure.lab import lab

ROOT = Path(__file__).resolve().parents[3]
SUITE = ROOT / "fixtures" / "demo-report-app"


class Parser(argparse.ArgumentParser):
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


def main(argv=None):
    parser = Parser(prog="devaudit", allow_abbrev=False)
    commands = parser.add_subparsers(required=True, dest="action")
    run = commands.add_parser("serve")
    run.add_argument("--unauthorized-threshold", type=int, default=2)
    run.add_argument("--port", type=int, default=8765)
    run.add_argument("--root", type=Path, default=Path.cwd())
    run.add_argument("--database", type=Path, default=Path("data/devaudit.db"))
    bench = commands.add_parser("eval")
    bench.add_argument("--suite", choices=["demo-report-app"], required=True)
    bench.add_argument("--experiment", choices=["E0-static", "E0", "E1"], required=True)
    bench.add_argument("--database", type=Path, default=Path("data/eval.db"))
    try:
        with SafeErrors():
            args = parser.parse_args(argv)
            if args.action == "serve":
                serve(args)
                return 0
            print(canonical({"suite": args.suite, "experiment": args.experiment}))
            service = service_for(SUITE, args.database, None)

            def gold():
                return json.loads(
                    service.inputs.bytes("golden.json", {"exclude_globs": []})
                )

            if args.experiment == "E0-static":
                result = evaluate(service, gold)
            else:
                with lab(SUITE) as sandbox:
                    result = evaluate_dynamic(service, gold, sandbox, args.experiment)
            print(canonical(result))
            return 0 if result["passed"] else 1
    except Problem:
        print(
            canonical(
                {"code": "INVALID_INPUT", "message": "请检查参数、数据库和授权输入"}
            )
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
