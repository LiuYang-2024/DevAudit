"""Pure evidence and delivery decisions. Original observations are immutable."""

import re

LEVELS = ["Critical", "High", "Medium", "Low", "Info"]
VERDICTS = ("pass", "fail_confirmed", "needs_human_review", "insufficient_evidence")
CAPPED_SOURCES = frozenset({"llm_proposal", "code_rag", "graph_rag", "cross_verify"})
MATCH = "verified_match"
DIFF = "mismatch_detected"
UNKNOWN = "unverifiable"
UNDECIDED = "UNDETERMINED"


def blocking(policy, severity, category, mandatory=False):
    return mandatory or policy.get("blocking_category_overrides", {}).get(
        category,
        LEVELS.index(severity)
        <= LEVELS.index(policy.get("blocking_min_severity", "High")),
    )


def manifest(data):
    git = data["git"]
    commit = git.get("git_commit")
    ref = data["build_ref"]
    build = "user_declared_only" if not ref and not commit else UNKNOWN
    if ref and commit:
        if ref != commit:
            build = DIFF
        elif git.get("git_dirty") is False:
            build = MATCH
    contract = UNKNOWN
    if data["comparable"]:
        contract = (
            MATCH if data["declared"]["digest"] == data["runtime"]["digest"] else DIFF
        )
    return dict(
        **git,
        build_ref=ref,
        build_consistency=build,
        contract_consistency=contract,
        declared_digest=(data["declared"] or {}).get("digest"),
        runtime_digest=(data["runtime"] or {}).get("digest"),
    )


def response_for(responses, status):
    return next(
        (
            code
            for code in (str(status), f"{status // 100}XX", "default")
            if code in responses
        ),
        None,
    )


def guard(
    index, kind, operation="", file="", line=0, req_id=None, quote="", claim=None
):
    """Support is based on indexed facts, never on a proposed verdict."""
    file = file.replace("\\", "/").removeprefix("./")
    method, _, path = operation.strip().partition(" ")
    operation = method.upper() + " " + path.strip()
    node = index["contract"].get(operation)
    route = index["routes"].get(operation)
    aligned = None
    text = ""
    contradiction = False
    if kind == "code":
        lines = index["files"].get(file, "").splitlines()
        valid = type(line) is int and 1 <= line <= len(lines)
        aligned = bool(
            valid
            and route
            and route["file"] == file
            and route["start"] - 3 <= line <= route["end"] + 3
        )
        if aligned:
            text = "\n".join(lines[max(0, route["start"] - 4) : route["end"] + 3])
    elif kind == "contract":
        valid = node is not None
        text = str(node or "")
    elif kind == "history":
        text = index["history"]
        valid = bool(quote and quote in text)
    else:
        valid = req_id in index["requirements"]
        text = str(index["requirements"].get(req_id, ""))
    if req_id:
        valid = valid and req_id in index["requirements"]
    if claim == "missing_403" and node and "403" in node["responses"]:
        contradiction = True
    if (
        claim == "missing_role"
        and route
        and (
            any(
                re.search(r"admin|role|scope", d, re.IGNORECASE)
                for d in route["depends"]
            )
            or route.get("auth_chain_detected")
        )
    ):
        contradiction = True
    support = "unverified_semantic"
    if contradiction:
        support = "contradicted_by_fact"
    elif quote and quote in text and claim in {None, "declaration", "record"}:
        support = "supported_by_fact"
    return {
        "path_valid": valid,
        "symbol_aligned": aligned,
        "evidence_support": support,
        "evidence_verified": bool(valid and aligned is not False and not contradiction),
    }


def cap_verdict(outcome, evidence_source):
    if evidence_source in CAPPED_SOURCES and outcome in ("pass", "fail_confirmed"):
        return "needs_human_review"
    return outcome


def verdict(
    checked, *, adequate=True, violation=False, semantic=False, evidence_source=None
):
    if not adequate:
        return "insufficient_evidence"
    if (
        semantic
        or evidence_source in CAPPED_SOURCES
        or not checked["evidence_verified"]
        or checked["evidence_support"] != "supported_by_fact"
    ):
        return "needs_human_review"
    return "fail_confirmed" if violation else "pass"


def delivery(
    entries,
    reviews,
    revision,
    build,
    contract,
    *,
    strong=False,
    dynamic=False,
    complete=True,
    untested=False,
    all_executed=False,
):
    decisions = {}
    for review in reviews:
        r = review.get("report_revision")
        if (
            r
            and r <= revision
            and r > decisions.get(review["finding_id"], (0, None))[0]
        ):
            decisions[review["finding_id"]] = (r, review["decision"])
    unresolved = False
    conditional = False
    positive = bool(entries)
    invalid = build not in (
        MATCH,
        DIFF,
        UNKNOWN,
        "user_declared_only",
    ) or contract not in (MATCH, DIFF, UNKNOWN)
    for item in entries:
        decision = decisions.get(
            item["finding_id"], (0, item.get("applied_memory_decision"))
        )[1]
        value = item["verdict"]
        block = item["is_blocking"]
        if value not in VERDICTS or decision not in (
            None,
            "mark_false_positive",
            "approve_exception",
            "resolve_unknown_outcome",
            "confirm_defect",
        ):
            invalid = True
        if value != "pass" or decision:
            positive = False
        if decision in ("mark_false_positive", "resolve_unknown_outcome"):
            continue
        if decision in ("confirm_defect", "approve_exception"):
            value = "fail_confirmed"
        if value == "fail_confirmed" and block and decision != "approve_exception":
            return "BLOCKED", ["P1 阻塞缺陷未豁免"]
        if value in ("insufficient_evidence", "needs_human_review") and block:
            unresolved = True
        if value != "pass":
            conditional = True
    if (
        invalid
        or not complete
        or not entries
        or DIFF in (build, contract)
        or unresolved
        or (strong and build != MATCH)
    ):
        return UNDECIDED, ["P2 结论不完整、存在冲突或阻塞项待核"]
    if conditional or untested or not dynamic or build != MATCH or contract != MATCH:
        return "CONDITIONAL", ["P3 存在豁免、非阻塞限制或未核验范围"]
    if positive and all_executed:
        return "READY_TO_SHIP", ["P4 全部计划检查点已通过且构建和契约已核验"]
    return UNDECIDED, ["未满足明确交付条件"]
