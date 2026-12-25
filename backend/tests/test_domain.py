import json

import pytest

from devaudit.cli import SUITE, main
from devaudit.domain.evidence import primary_attempt
from devaudit.domain.safety import Sanitizer
from devaudit.domain.score import located, score
from devaudit.domain.static import reconcile, sample_state
from devaudit.domain.verdict import (
    DIFF,
    MATCH,
    UNKNOWN,
    blocking,
    delivery,
    guard,
    manifest,
    response_for,
    verdict,
)


@pytest.mark.parametrize(
    "build,commit,dirty,expected",
    [
        (None, None, None, "user_declared_only"),
        ("a", None, None, UNKNOWN),
        ("a", "a", True, UNKNOWN),
        ("a", "b", True, DIFF),
        ("a", "a", False, MATCH),
    ],
)
def test_independent_build(build, commit, dirty, expected):
    m = manifest(
        {
            "git": {"git_commit": commit, "git_dirty": dirty},
            "build_ref": build,
            "comparable": False,
            "declared": None,
            "runtime": None,
        }
    )
    assert m["build_consistency"] == expected and m["contract_consistency"] == UNKNOWN


def test_guard_dimensions():
    op = "GET /x"
    idx = {
        "files": {"x.py": "# unrelated\n" * 6 + "def read():\n    pass"},
        "routes": {
            op: {"file": "x.py", "start": 7, "end": 8, "depends": ["require_admin"]}
        },
        "contract": {op: {"responses": ["403"]}},
        "requirements": {"REQ-1": "public"},
    }

    def code(**kw):
        return guard(
            idx,
            "code",
            **(
                {
                    "file": "./x.py",
                    "operation": op,
                    "line": 7,
                    "quote": "def read",
                    "req_id": "REQ-1",
                }
                | kw
            ),
        )

    assert verdict(code()) == "pass"
    assert not code(file="other")["path_valid"]
    assert not code(line=1)["symbol_aligned"]
    assert not code(line=9)["path_valid"]
    assert not code(req_id="REQ-9")["evidence_verified"]
    assert code(quote="unwritten")["evidence_support"] == "unverified_semantic"
    assert code(claim="missing_role")["evidence_support"] == "contradicted_by_fact"
    assert verdict(code(claim="missing_role"), violation=True) == "needs_human_review"
    assert not guard(idx, "contract", "get /x", claim="missing_403")[
        "evidence_verified"
    ]
    assert verdict(code(), adequate=False) == "insufficient_evidence"
    assert verdict(code(), semantic=True) == "needs_human_review"


def test_proposal_cannot_set_verdict():
    from pydantic import ValidationError

    from devaudit.application.schema import Candidate

    candidate = {
        "title": "Review declaration",
        "category": "unverified",
        "severity": "Info",
        "citations": [
            {"kind": "contract", "operation": "GET /x", "quote": "responses"}
        ],
        "rationale": "declaration only",
        "fix": "review",
    }
    Candidate.model_validate(candidate)
    for key in (
        "verdict",
        "is_blocking",
        "evidence_verified",
        "delivery_recommendation",
    ):
        with pytest.raises(ValidationError):
            Candidate.model_validate(candidate | {key: "pass"})


def test_policy_and_response_precedence():
    for i, level in enumerate(["Critical", "High", "Medium", "Low", "Info"]):
        assert blocking({}, level, "doc_missing") == (i < 2)
    assert not blocking(
        {"blocking_category_overrides": {"doc_missing": False}},
        "Critical",
        "doc_missing",
    )
    assert blocking({}, "Info", "unverified", mandatory=True)
    assert response_for(["4XX", "403", "default"], 403) == "403"
    assert response_for(["default", "4XX"], 403) == "4XX"
    assert response_for(["default"], 403) == "default"


def test_priority_and_review_cutoff():
    def item(value, block=True, fid="f"):
        return {"finding_id": fid, "verdict": value, "is_blocking": block}

    def result(*entries, decision=None, build=MATCH, contract=MATCH, revision=2, **kw):
        args = {"dynamic": True, "all_executed": True} | kw
        reviews = (
            [{"finding_id": "f", "decision": decision, "report_revision": 2}]
            if decision
            else []
        )
        return delivery(entries, reviews, revision, build, contract, **args)[0]

    failed = item("fail_confirmed")
    review = item("needs_human_review")
    good = item("pass", False)
    assert result(failed, contract=DIFF) == "BLOCKED"
    assert result(review, decision="confirm_defect") == "BLOCKED"
    assert result(failed, decision="approve_exception", revision=1) == "BLOCKED"
    assert result(failed, decision="approve_exception") == "CONDITIONAL"
    assert (
        result(
            failed,
            item("insufficient_evidence", True, "b"),
            decision="approve_exception",
        )
        == "UNDETERMINED"
    )
    assert result(failed, decision="mark_false_positive") == "UNDETERMINED"
    assert result(good, build=UNKNOWN, strong=True) == "UNDETERMINED"
    assert result(good, build=UNKNOWN) == "CONDITIONAL"
    assert result(good, dynamic=False) == "CONDITIONAL"
    assert result(good) == "READY_TO_SHIP"
    assert result(good, all_executed=False) == "UNDETERMINED"
    assert result(good, contract="unexpected") == "UNDETERMINED"
    assert result(item("mystery")) == "UNDETERMINED"
    assert result() == "UNDETERMINED"


def test_samples():
    path = "/items/{id}"
    config = {
        "sample_vars": {"id": "global"},
        "scoped_samples": [
            {"path": path, "method": "GET", "param_name": "id", "value": "local"}
        ],
    }
    assert sample_state(path, "GET", config) == ({"id": "local"}, "provided_unverified")
    assert sample_state(path, "POST", config)[0] == {"id": "global"}
    assert sample_state("/plain", "GET", config) == ({}, "not_applicable")
    assert sample_state("/items/{item_id}", "GET", config) == ({}, "missing")


def test_scoring_non_circularity_and_dedup(env):
    data = env.s.inputs.read(env.config | {"exclude_globs": []}, {})
    predictions, _, _ = reconcile(data, env.config)
    gold = json.loads((SUITE / "golden.json").read_text())
    assert score(predictions, gold)[2]
    predictions[0]["location_ref"] = None
    metrics, _, _ = score(predictions, gold)
    assert metrics["location_accuracy"] == 6 / 7 and metrics["verdict_accuracy"] == 1
    inverted = predictions[0] | {"verdict": "fail_confirmed"}
    metrics, _, passed = score([*predictions, inverted], gold)
    assert not passed and metrics["fpr"] == 1 / 4 and metrics["duplicate_rate"] == 1 / 9
    assert score([], gold)[0]["location_accuracy"] is None


def test_no_rules_no_contract_failure(env):
    data = env.s.inputs.read(env.config | {"exclude_globs": []}, {})
    data["rules"] = {}
    predictions, _, _ = reconcile(data, env.config)
    assert not any(p["verdict"] == "fail_confirmed" for p in predictions)


def test_primary_attempt_priority_and_stable_ties():
    def attempt(status, role, *, write=False, original=None, number=1):
        return dict(
            id=f"{role}-{status}-{number}",
            attempt_no=number,
            role=role,
            is_mutating=write,
            exec_status=status,
            assertion_details_json={"original_passed": original},
        )

    unknown = attempt("UNKNOWN_OUTCOME", "admin", write=True)
    custom = attempt("PASSED_CUSTOM", "normal_user", original=False)
    failed = attempt("ASSERTION_FAILED", "admin", original=True)
    network = attempt("NETWORK_ERROR", "admin")
    circuit = attempt("CIRCUIT_BROKEN", "normal_user")
    passed = attempt("PASSED", "admin", original=True)
    rows = [unknown, custom, failed, network, circuit, passed]
    for ordered in (rows, rows[::-1]):
        assert primary_attempt(ordered, {}) == unknown
        assert primary_attempt(ordered, {"primary_attempt_id": passed["id"]}) == passed
    assert primary_attempt(rows[1:], {"primary_attempt_id": "unrelated"}) == custom
    assert primary_attempt(rows[2:], {}) == failed
    assert primary_attempt(rows[3:], {"role": "normal_user"}) == circuit
    assert primary_attempt(rows[3:], {}) == primary_attempt(rows[:2:-1], {}) == network
    assert primary_attempt(rows[4:], {}) == circuit
    later = attempt("NETWORK_ERROR", "admin", number=2)
    assert primary_attempt([later, network], {}) == later


def test_dynamic_location_requires_the_gold_operation_and_observed_role():
    gold = json.loads((SUITE / "golden.json").read_text())
    standard = next(g for g in gold if g["id"] == "CP-02")
    payload = dict(
        operation="GET /reports/export", role="normal_user", build_consistency=UNKNOWN
    )
    prediction = dict(
        evidence_source="dynamic_httpx",
        evidence_payload_json=payload,
        location_ref="GET /reports/export [role=normal_user]",
    )
    assert located(prediction, standard)
    for invalid in [
        None,
        "api/report.py:24-25",
        "GET /reports/export",
        "GET /reports/export [role=admin]",
        "GET /reports [role=normal_user]",
        "POST /reports/export [role=normal_user]",
    ]:
        assert not located(prediction | {"location_ref": invalid}, standard)
    payload["build_consistency"] = MATCH
    assert not located(prediction, standard)
    assert located(prediction | {"location_ref": "api/report.py:24-25"}, standard)


def test_cli_exit_codes(tmp_path, capsys, monkeypatch):
    args = [
        "eval",
        "--suite",
        "demo-report-app",
        "--experiment",
        "E0-static",
        "--database",
        str(tmp_path / "eval.db"),
    ]
    assert main(args) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2 and json.loads(lines[1])["synthetic_leaks"] == 0
    assert main(["eval", "--suite", "other", "--experiment", "E0-static"]) == 2
    monkeypatch.setattr("devaudit.cli.evaluate", lambda *args: {"passed": False})
    assert main(args) == 1


def test_sanitizer():
    cleaner = Sanitizer()
    for raw in [
        "Authorization: Basic abc",
        "cookie: demo=demo",
        "a?token=secret",
        "https://localhost/?k=secret",
        "Traceback (most recent call last)",
        "user@example.org",
        "C:\\Users\\u\\x",
        "api_key=aaa",
        "/home/user/dir",
    ]:
        assert cleaner.clean(raw) == "***"
    assert cleaner.clean(
        {"authorization": "value", "nested": [{"X-Api-Key": "value"}]}
    ) == {"authorization": "***", "nested": [{"X-Api-Key": "***"}]}
    assert cleaner.clean("a13800138000c") == "a13800138000c"
