import html
import io
import json
import zipfile
from inspect import getsource

from fastapi.responses import Response

from devaudit.domain import assertions
from devaudit.domain.safety import canonical

RUNNER = """
import os
import socket
from pathlib import Path
import httpx
import pytest

rows = json.loads(Path(__file__).with_name("manifest.json").read_text(encoding="utf8"))["cases"]


@pytest.mark.parametrize("row", rows)
def test_approved(row):
    headers = {}
    url = httpx.URL(row["url"])
    assert row["method"] in ("GET","HEAD","OPTIONS")
    assert url.host in ("localhost","127.0.0.1","::1")
    addresses = {addr[4][0] for addr in socket.getaddrinfo(url.host, url.port or 80, type=socket.SOCK_STREAM)}
    assert addresses and addresses <= {"127.0.0.1","::1"}
    ip = "127.0.0.1" if "127.0.0.1" in addresses else "::1"
    headers["Host"] = url.netloc.decode()
    if row["env"]:
        headers[row["name"]] = row["prefix"] + os.environ[row["env"][2:-1]]
    with httpx.Client(trust_env=False, follow_redirects=False) as client:
        response = client.request(row["method"], url.copy_with(host=ip), headers=headers, extensions={"sni_hostname":url.host})
    if not matches(row["expected"], response.status_code, response.headers.get("content-type", ""), response.text):
        pytest.fail("Response did not meet approved expectations", pytrace=False)
"""


def attachment(op, bid, value, query):
    headers = {}
    if op == 27:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", canonical(value))
            z.writestr("test_approved.py", getsource(assertions) + RUNNER)
        data = buf.getvalue()
        kind = "application/zip"
        filename = f"{bid}-pytest.zip"
    elif op == 16:
        data = canonical(value)
        kind = "application/json"
        filename = f"{bid}-preview.json"
    else:
        rev = value["report_revision"]
        headers["X-Report-Revision"] = str(rev)
        filename = f"{bid}-r{rev}.{query.format}"
        title = f"DevAudit · r{rev} · {value['delivery_recommendation']}"
        raw = json.dumps(value, indent=2, ensure_ascii=False)
        if query.format == "html":
            kind = "text/html"
            data = (
                '<!doctype html><meta charset="utf-8"><title>'
                + html.escape(title)
                + "</title>"
                "<style>body{font:16px system-ui;max-width:70em;margin:auto}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style>"
                "<h1>" + html.escape(title) + "</h1><pre>" + html.escape(raw) + "</pre>"
            )
        else:
            kind = "text/markdown"
            data = "# " + title + "\n\n    " + raw.replace("\n", "\n    ") + "\n"
    headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return Response(data, media_type=kind, headers=headers)
