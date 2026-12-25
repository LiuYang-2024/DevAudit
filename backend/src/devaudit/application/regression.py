"""Only fixed, separately approved read-only contract examples."""

import re

from devaudit.domain.safety import digest, require

from .base import pick

LIMIT = 20
POLICY = "PROJECT_POLICY_VIOLATION"


def examples(b, cases):
    c = b["input_snapshot_json"]
    selected = [x for x in cases if x["selected"]]
    if c["environment"] != "local" or not re.fullmatch(
        r"https?://127\.0\.0\.1(?::[0-9]+)?", c["target_base_url"] or ""
    ):
        return []
    operations = (b["scan_index_json"] or {}).get("operations", [])
    result = []
    for row in selected:
        if (
            row["is_mutating"]
            or ":write:" in row["source_ref"]
            or row["method"] not in ("GET", "HEAD", "OPTIONS")
            or row["method"] not in c["allowed_methods"]
            or row["param_state"] == "missing"
            or row["method"] + " " + row["path"] not in operations
            or row["custom_expected_json"]
            or row["request_template_json"]
        ):
            continue
        sample = dict(
            case_id=row["id"], role=row["role"], method=row["method"], path=row["path"]
        )
        if c.get("teaching_pages"):
            if (
                row["source_ref"] == "CP-09"
                and row["role"] == "normal_user"
                and row["path"] == "/reports"
                and row["method"] == "GET"
            ):
                for page in (1, 0, -1):
                    result.append(
                        dict(
                            **sample, page=page, expected=[200] if page == 1 else [422]
                        )
                    )
        else:
            result.append(
                dict(
                    **sample,
                    page=None,
                    expected=row["original_expected_json"]["expected_statuses"],
                )
            )
    return result


def proposal(b, cases, enabled=False):
    samples = examples(b, cases)
    selected = [x for x in cases if x["selected"]]
    available = (
        bool(samples)
        and len(samples) + len(selected) <= LIMIT
        and not any(
            x["is_mutating"]
            or x["method"] not in ("GET", "HEAD", "OPTIONS")
            or ":write:" in x["source_ref"]
            for x in selected
        )
    )
    require(not enabled or available, POLICY)
    ids = sorted({s["case_id"] for s in samples})
    return dict(
        available=available,
        enabled=enabled,
        case_ids=ids,
        max_requests=len(samples) if available else 0,
        sample_digest=digest(samples) if available else None,
        reason=None if available else "仅限本地只读声明及单批二十次预算",
        sample_version="fixed-v1",
        seed=0,
        filtered=len(selected) - len(ids),
        engine="schemathesis",
        samples=samples if available else [],
    )


def summary(b, cases):
    plan = (b["runtime_json"] or {}).get("fuzz_plan") or proposal(b, cases)
    return pick(
        plan,
        "available enabled case_ids max_requests sample_digest reason filtered engine samples",
    )
