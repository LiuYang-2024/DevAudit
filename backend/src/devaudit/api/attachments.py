import html
import io
import re
import zipfile
from inspect import getsource

from fastapi.responses import Response

from devaudit.domain import assertions
from devaudit.domain.safety import canonical, require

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


def sharing(report):
    # Only machine-generated identifiers, enumerations and aggregate counts.
    def atom(v):
        return (
            v
            if isinstance(v, (bool, int))
            or (isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,160}", v))
            else None
        )

    def rows(key, fields):
        return [
            {k: atom(row.get(k)) for k in fields.split()} for row in report.get(key, [])
        ]

    result = {
        k: atom(report.get(k))
        for k in (
            "batch_id",
            "report_revision",
            "delivery_recommendation",
            "mode",
            "build_consistency",
            "contract_consistency",
            "execution_scope",
            "findings",
            "cases",
            "requirements",
            "checkpoints",
        )
    }
    result["delivery_reasons"] = [
        r
        for r in report.get("delivery_reasons", [])
        if re.fullmatch(r"[P1-4 0-9、，；\u4e00-\u9fff]+", r)
    ]
    if report.get("mode") == "blackbox":
        result["observation_boundary"] = "仅基于契约与运行态观测"
    result["untested"] = [
        r
        for r in report.get("untested", [])
        if r == "仅静态核对，未验证运行行为"
        or re.fullmatch(r"[a-z0-9]{32} · (?:[A-Z_]+|未勾选)", r)
    ]
    result["counts"] = {
        k: atom(report["counts"].get(k))
        for k in (
            "pass",
            "fail_confirmed",
            "needs_human_review",
            "insufficient_evidence",
        )
    }
    result["memory_hits"] = rows(
        "memory_hits", "finding_id memory_rule_id applied_memory_decision effective"
    )
    result["reviews"] = rows(
        "reviews", "finding_id decision report_revision promote_to_memory"
    )
    result["entries"] = rows(
        "entries",
        "finding_id req_id category severity verdict is_blocking evidence_source evidence_verified memory_rule_id applied_memory_decision",
    )
    result["case_attempts_summary"] = rows(
        "case_attempts_summary", "case_id exec_status actual_status runner"
    )
    return result


def render(title, value, fmt):
    sections = [
        (
            "交付建议与范围",
            [
                f"批次 {value['batch_id']} · 修订 {value['report_revision']}",
                f"{value['mode']} · {value['execution_scope']}",
                *value["delivery_reasons"],
                *(
                    [value["observation_boundary"]]
                    if "observation_boundary" in value
                    else []
                ),
            ],
        ),
        (
            "一致性",
            [
                "build_consistency · " + str(value["build_consistency"]),
                "contract_consistency · " + str(value["contract_consistency"]),
            ],
        ),
        ("未测范围", value["untested"]),
        ("原始判定", [f"{k} · {v}" for k, v in value["counts"].items()]),
    ]
    for label, key in [
        ("记忆命中", "memory_hits"),
        ("人工复核", "reviews"),
        ("证据摘要", "entries"),
        ("执行记录", "case_attempts_summary"),
    ]:
        lines = [
            " · ".join(f"{k}={v}" for k, v in row.items() if v is not None)
            for row in value[key]
        ]
        sections.append((label + " · " + key, lines))
    if fmt == "md":
        parts = ["# " + title]
        for label, lines in sections:
            parts.extend(
                ["## " + label, "\n".join("    " + line for line in (lines or ["无"]))]
            )
        return "\n\n".join(parts) + "\n"
    parts = [
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>" + html.escape(title) + "</title>",
        "<style>body{font:16px/1.6 system-ui;color:#142f3c;max-width:64rem;margin:auto;padding:2rem}"
        "h1{border-bottom:3px solid #07715b}h2{font-size:1.2rem;color:#07715b;margin-top:2rem}"
        "p{padding:.5rem 1rem;margin:.3rem 0;background:#f1f6f7;overflow-wrap:anywhere}</style>",
        "<body><h1>" + html.escape(title) + "</h1>",
    ]
    for label, lines in sections:
        parts.append("<h2>" + html.escape(label) + "</h2>")
        parts.extend("<p>" + html.escape(line) + "</p>" for line in (lines or ["无"]))
    return "\n".join(parts) + "</body></html>"


def attachment(op, bid, value, query, cleaner):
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
        value = sharing(value)
        title = f"DevAudit · r{rev} · {value['delivery_recommendation']}"
        kind = "text/html" if query.format == "html" else "text/markdown"
        data = render(title, value, query.format)
        encoded = data.encode("utf8")
        require(
            cleaner.clean(encoded.decode("utf8")) == data
            and not any(
                v.encode("utf8") in encoded for v in cleaner.known if len(v) >= 4
            ),
            "EXPORT_PRIVACY_BLOCKED",
            409,
            "分享件未通过脱敏检查",
        )
    headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return Response(data, media_type=kind, headers=headers)
