import os
import subprocess
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from conftest import key

from devaudit.cli import SUITE
from devaudit.domain.safety import Problem, Sanitizer
from devaudit.infrastructure.contracts import contract, document
from devaudit.infrastructure.local import LocalInputs, endpoint
from devaudit.infrastructure.syntax import parse_routes


@pytest.mark.parametrize(
    "name",
    [
        ".env.test",
        "sub/.ENVrc",
        "private.PEM",
        "secrets/a",
        "credentials/config",
        ".aws/config",
        ".ssh/id_rsa",
        "AppData/Local/test",
        "a.key",
        "cert.pfx",
        ".git/config",
    ],
)
def test_forced_exclusions(tmp_path, name):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("excluded")
    with pytest.raises(Problem):
        LocalInputs(tmp_path, Sanitizer()).path(name)


def test_escape_and_link_recheck(tmp_path):
    root = tmp_path / "allowed"
    root.mkdir()
    (tmp_path / "outside").write_text("synthetic")
    local = LocalInputs(root, Sanitizer())
    for invalid in ("../outside", str(tmp_path / "outside"), "//server/share/file"):
        with pytest.raises(Problem):
            local.path(invalid)
    item = root / "a.py"
    item.write_text("first")
    assert local.path("a.py") == item
    with pytest.raises(Problem):
        local.path("a.py", ["*.py"])
    item.unlink()
    os.link(tmp_path / "outside", item)
    with pytest.raises(Problem):
        local.bytes("a.py", {"exclude_globs": []})
    folder = tmp_path / "files"
    folder.mkdir()
    (folder / "file.py").write_text("outside")
    link = root / "joined"
    if os.name == "nt":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(folder)],
            check=True,
            capture_output=True,
        )
    else:
        link.symlink_to(folder, target_is_directory=True)
    with pytest.raises(Problem):
        local.path("joined/file.py")


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254",
        "http://127.1",
        "http://127.0.0.1.example",
        "http://user@localhost",
        "http://localhost?token=x",
        "file:///foo",
        "https://[::1]#bad",
        "http://127.0.0.1:0",
    ],
)
def test_local_only(url):
    with pytest.raises(Problem):
        endpoint(url)


def test_no_unsafe_yaml_and_local_refs():
    for raw in ["a: !!python/object:fake {}", "k: 1\nk: 2", "k: &x [1]\na: *x"]:
        with pytest.raises(Problem):
            document(raw)
    raw = (SUITE / "openapi.yaml").read_text()
    clean = Sanitizer()
    record = contract(raw, "one", clean)
    assert record["complete"] and record["operations"] == 8
    assert not record["index"]["GET /health"]["security"]
    assert record["index"]["GET /reports/export"]["security"]
    assert record["index"]["GET /reports/{report_id}/summary"]["parameters"] == [
        "report_id"
    ]
    assert not contract(
        raw.replace("#/components/parameters/Report", "https://invalid.example/ref"),
        "two",
        clean,
    )["complete"]
    assert (
        record["digest"]
        != contract(raw.replace("type: string", "type: number"), "three", clean)[
            "digest"
        ]
    )


@contextmanager
def loopback():
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(302 if "redirect" in self.path else 200)
            self.send_header("X-Build-Commit", "a" * 40)
            self.send_header("Location", "/unexpected")
            self.end_headers()
            body = (SUITE / "openapi.yaml").read_bytes()
            if "different" in self.path:
                body = body.replace(b"4XX", b"403")
            if "partial" in self.path:
                body = body.replace(b"parameters/Report", b"parameters/Unknown")
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        t = Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", hits
        finally:
            server.shutdown()
            t.join()


@pytest.mark.parametrize(
    "suffix,expected",
    [
        ("", "verified_match"),
        ("/different", "mismatch_detected"),
        ("/partial", "unverifiable"),
    ],
)
def test_independent_probes_and_cache_invalidation(env, suffix, expected):
    with loopback() as (url, hits):
        config = env.dynamic | {"base_url": url + suffix}
        pid = env.project(config)
        api = f"projects/{pid}"
        r = env.client.post(api + "/probe-openapi")
        assert r.status_code == 200, r.text
        assert set(r.json()["probed_slots"]) == {
            "declared_openapi_probe",
            "runtime_openapi_probe",
        }
        probe = env.client.post(api + "/probe-runtime")
        assert probe.json()["build_ref"] == "a" * 40
        assert env.state(env.batch(pid))["contract_consistency"] == expected
        assert len(hits) == 2
        assert (
            env.client.put(
                api + "/inputs", json=config | {"base_url": url + "/changed"}
            ).status_code
            == 200
        )
        with env.s.store.transaction() as tx:
            assert list(env.s.current(tx, pid)[1]) == ["declared_openapi_probe"]


def test_matching_urls_never_self_attest(env):
    with loopback() as (url, hits):
        config = env.dynamic | {
            "base_url": url,
            "strict_offline": False,
            "openapi_ref": url.replace("127.0.0.1", "localhost") + "/openapi.json",
        }
        pid = env.project(config)
        api = f"projects/{pid}"
        assert env.client.post(api + "/batches", headers=key()).status_code == 409
        assert hits == []
        for slot in ("declared_openapi", "runtime_openapi"):
            assert (
                env.client.post(
                    api + "/probe-openapi", json={"source": slot}
                ).status_code
                == 200
            )
        assert env.state(env.batch(pid))["contract_consistency"] == "unverifiable"
        assert len(hits) == 2
        assert (
            env.client.put(
                api + "/inputs", json=config | {"openapi_ref": "./openapi.yaml"}
            ).status_code
            == 200
        )
        with env.s.store.transaction() as tx:
            assert list(env.s.current(tx, pid)[1]) == ["runtime_openapi_probe"]


def test_redirect_and_static_no_traffic(env):
    with loopback() as (url, hits):
        pid = env.project(env.dynamic | {"base_url": url + "/redirect"})
        r = env.client.post(f"projects/{pid}/probe-runtime")
        assert r.status_code == 400 and hits == ["/redirect"]
        pid = env.project()
        assert env.client.post(f"projects/{pid}/probe-runtime").status_code == 400
        assert (
            env.client.post(
                f"projects/{pid}/probe-openapi", json={"source": "runtime_openapi"}
            ).status_code
            == 400
        )
        assert env.client.post(f"projects/{pid}/probe-openapi").status_code == 200
        assert hits == ["/redirect"]


def test_ast_import_free_prefix_and_cycles():
    source = """
raise RuntimeError('must never run')
app=FastAPI()
r=APIRouter(prefix='/admin')
app.include_router(r,prefix='/v1')
def first(x=Depends(second)): ...
def second(x=Depends(first)): ...
@r.get('/{thing}', dependencies=[Depends(first)])
def read(thing:str, x=Depends(first), y=Header(None)):
    return {}
@r.get(dynamic_name)
def unknown(): ...
"""
    routes = parse_routes({"app.py": source})
    item = routes["operations"]["GET /v1/admin/{thing}"]
    assert item["depends"] == ["first", "second"]
    assert item["parameters"] == {"thing": "path", "x": "depends", "y": "header"}
    assert routes["uncertain"] and item["end"] > item["start"]


def test_drift_before_scan_fails_closed(env, tmp_path):
    local = LocalInputs(tmp_path, env.s.cleaner)
    path = tmp_path / "app.py"
    path.write_text("pass")
    env.s.inputs = local
    queue = []
    env.s.schedule = lambda *job: queue.append(job)
    pid = env.project(
        {"mode": "static_only", "name": "drift", "version_ref": "v1", "source_dir": "."}
    )
    bid = env.batch(pid)
    path.write_text("raise RuntimeError()")
    fn, arg = queue.pop()
    fn(arg)
    assert env.state(bid)["status"] == "FAILED"
    assert not env.entries(bid)
