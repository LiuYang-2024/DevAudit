"""Select a representative observation without changing the checkpoint verdict."""

import re

from .verdict import MATCH
from .graph_rules import compute_stats


def primary_attempt(records, payload):
    """Only rank attempts already linked to this finding."""
    # An unselected role can cause insufficient evidence with no supporting
    # attempt at all. Do not substitute a successful exchange from another role.
    if "primary_attempt_id" in payload and payload["primary_attempt_id"] is None:
        return None
    preferred = payload.get("primary_attempt_id") or payload.get("attempt_id")

    def rank(a):
        status = a["exec_status"]
        checks = a.get("assertion_details_json") or {}
        original_failed = checks.get("original_passed") is False
        if status == "UNKNOWN_OUTCOME" and a["is_mutating"]:
            priority = 0
        elif original_failed or status == "ASSERTION_FAILED":
            priority = 1
        elif status in {"CIRCUIT_BROKEN", "NETWORK_ERROR"}:
            priority = 2
        else:
            priority = 3
        return (
            a["id"] != preferred,
            priority,
            not original_failed,
            original_failed and not (200 <= (a.get("actual_status") or 0) < 300),
            a["role"] != payload.get("role"),
            -a["attempt_no"],
            a["role"],
            a["id"],
        )

    return min(records, key=rank, default=None)


def operation_ref(operation, role):
    method, _, path = operation.strip().partition(" ")
    path = path.strip()
    if not re.fullmatch(r"/[^\s?#]*", path):
        return None
    operation = f"{method.upper()} {path}"
    return f"{operation} [role={role}]" if role else operation


def runtime_fields(build, scope, operation, role):
    if build == MATCH:
        return {"evidence_scope": scope}
    limit = f"未核验构建（{build}），动态结论仅归因于运行操作与角色，不直接归因源码行号"
    return {
        "location_ref": operation_ref(operation, role),
        "symbol_aligned": None,
        "evidence_scope": scope if limit in scope else f"{scope}；{limit}",
    }


BOUNDARY = "仅基于契约与运行态观测"


def blackbox(entry):
    result = dict(
        entry, code_location=None, observation_boundary=BOUNDARY, symbol_aligned=None
    )
    location = entry.get("location_ref") or ""
    if not re.fullmatch(r"[A-Z]+ /[^?#\s]*(?: \[role=[^\]]+\])?", location):
        result["location_ref"] = None
    if "locations" in result:
        result.update(locations=[], retrieved_chunks=[], linter_evidence=None)
        if result.get("cross_verify"):
            result["cross_verify"] = {
                k: result["cross_verify"].get(k)
                for k in ("status", "conflict_detected")
            }
    return result


def scoped_graph(graph):
    nodes = [
        dict(n, snippet=None, location_ref=None, meta={})
        for n in graph["nodes"]
        if n["kind"]
        in {
            "requirement",
            "openapi_op",
            "contract_operation",
            "operation",
            "test_case",
            "finding",
            "attempt",
            "execution_attempt",
        }
    ]
    ids = {n["id"] for n in nodes}
    edges = [
        e
        for e in graph["edges"]
        if e["source"] in ids and e["target"] in ids and not e.get("chunk_id")
    ]
    broken = [
        dict(link, candidate_chunk_ids=[])
        for link in graph["broken_links"]
        if link["source_node_id"] in ids
        and link.get("target_node_id") in (ids | {None})
        and link["type"] not in ("op_unimplemented", "route_undocumented")
    ]
    return dict(
        graph,
        nodes=nodes,
        edges=edges,
        broken_links=broken,
        stats=compute_stats(nodes, edges, broken),
        observation_boundary=BOUNDARY,
        code_location=None,
    )
