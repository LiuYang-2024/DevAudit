"""Eligibility is independent of the HTTP client and its retry defaults."""


def readonly(case):
    return (
        case["method"] in {"GET", "HEAD"}
        and not case["is_mutating"]
        and ":write:" not in case["source_ref"]
    )


def can_refresh(config, case, row, auth):
    return (
        readonly(case)
        and row["runner"] == "httpx"
        and not row["is_mutating"]
        and case["role"] != "anonymous"
        and auth
        and auth.get("login_exchange")
        and config["environment"] != "prod"
        and all(
            401 not in (case.get(field) or {}).get("expected_statuses", [])
            for field in ("original_expected_json", "custom_expected_json")
        )
    )
