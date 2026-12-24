"""Run the installed console script against a fresh, local-only database."""

import http.client
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from devaudit.cli import SUITE


def test_live_loopback_process(tmp_path):
    token = secrets.token_urlsafe(24)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    command = shutil.which("devaudit", path=str(Path(sys.executable).parent))
    assert command
    with subprocess.Popen(
        [
            command,
            "serve",
            "--root",
            str(SUITE),
            "--database",
            str(tmp_path / "live.db"),
            "--port",
            str(port),
        ],
        env={**os.environ, "DEVAUDIT_TOKEN": token},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as process:
        try:
            origin = f"http://127.0.0.1:{port}"
            url = process.stdout.readline().decode().strip()
            assert url.startswith(origin + "/?code=")
            code = url.partition("?code=")[2]

            def request(path, headers=None):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
                try:
                    conn.request("GET", path, headers=headers or {})
                    response = conn.getresponse()
                    return (
                        response.status,
                        response.read(),
                        response.getheader("Set-Cookie"),
                    )
                finally:
                    conn.close()

            until = time.monotonic() + 8
            while True:
                try:
                    assert request("/api/v1/projects")[0] == 401
                    break
                except ConnectionRefusedError:
                    if time.monotonic() > until:
                        raise
                    time.sleep(0.05)
            status, _, cookie = request("/?code=" + code)
            assert (
                status == 303 and "HttpOnly" in cookie and "SameSite=strict" in cookie
            )
            assert request("/?code=" + code)[0] == 401
            for h in [{"Cookie": cookie.split(";")[0]}, {"X-DevAudit-Token": token}]:
                status, body, _ = request("/api/v1/projects", h)
                assert status == 200 and json.loads(body)["total"] == 0
        finally:
            if sys.platform == "win32":
                # The pip console launcher owns a child interpreter on Windows.
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True,
                    check=False,
                )
            else:
                process.terminate()
            stdout, stderr = process.communicate(timeout=10)
    for value in [token, code, cookie.split(";")[0]]:
        assert value.encode() not in stdout + stderr
