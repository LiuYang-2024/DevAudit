"""Pure stdlib deterministic broken-link rules and stats for lightweight GraphRAG."""

from collections import defaultdict

NODE_KINDS = (
    "requirement",
    "openapi_op",
    "code_route",
    "code_symbol",
    "test_case",
    "finding",
)
EDGE_RELATIONS = (
    "DECLARES_OP",
    "IMPLEMENTS_OP",
    "DEPENDS_ON",
    "TESTED_BY",
    "EVIDENCES",
    "RETRIEVED_FOR",
)
BROKEN_TYPES = (
    "req_unmapped",
    "op_unimplemented",
    "route_undocumented",
    "restricted_untested",
)


def compute_stats(nodes, edges, broken_links):
    """Independent counts by kind/origin/broken type. Never emit a composite score."""
    nodes_by_kind = {k: 0 for k in NODE_KINDS}
    for n in nodes:
        k = n.get("kind")
        if k in nodes_by_kind:
            nodes_by_kind[k] += 1
    edges_by_origin = {"deterministic": 0, "retrieved": 0}
    for e in edges:
        o = e.get("origin")
        if o in edges_by_origin:
            edges_by_origin[o] += 1
    broken_by_type = {t: 0 for t in BROKEN_TYPES}
    for bl in broken_links:
        t = bl.get("type")
        if t in broken_by_type:
            broken_by_type[t] += 1
    return {
        "nodes_by_kind": nodes_by_kind,
        "edges_by_origin": edges_by_origin,
        "broken_by_type": broken_by_type,
    }


def empty_stats():
    return compute_stats([], [], [])


def analyze_broken_links(
    nodes,
    edges,
    *,
    has_source_dir=True,
    has_declared_openapi=True,
    is_dynamic=False,
):
    """Detect the 4 explainable broken-link categories using deterministic edges only.

    Never treat origin='retrieved' edges as deterministic implementation proof.
    Explicitly exclude scope='future' requirements (e.g., REQ-010).
    """
    node_map = {n["id"]: n for n in nodes}
    det_out = defaultdict(list)
    det_in = defaultdict(list)
    retrieved_chunks_by_source = defaultdict(list)
    findings_by_target = defaultdict(list)

    for e in edges:
        origin = e.get("origin")
        rel = e.get("relation")
        src = e.get("source")
        tgt = e.get("target")
        if origin == "retrieved":
            if rel == "RETRIEVED_FOR" and e.get("chunk_id"):
                if e["chunk_id"] not in retrieved_chunks_by_source[src]:
                    retrieved_chunks_by_source[src].append(e["chunk_id"])
            continue
        if origin != "deterministic":
            continue
        det_out[(src, rel)].append(tgt)
        det_in[(tgt, rel)].append(src)
        if rel == "EVIDENCES":
            fnode = node_map.get(src)
            if fnode and fnode.get("finding_id"):
                fid = fnode["finding_id"]
                if fid not in findings_by_target[tgt]:
                    findings_by_target[tgt].append(fid)

    def candidate_chunks_for(nid, req_id=None):
        result = list(retrieved_chunks_by_source.get(nid, []))
        if req_id:
            for cid in retrieved_chunks_by_source.get(f"req:{req_id}", []):
                if cid not in result:
                    result.append(cid)
        return result

    def related_findings_for(*nids):
        result = []
        for nid in nids:
            if not nid:
                continue
            for fid in findings_by_target.get(nid, []):
                if fid not in result:
                    result.append(fid)
        return result

    broken_links = []

    # 1) req_unmapped
    for n in sorted(nodes, key=lambda x: x["id"]):
        if n["kind"] != "requirement":
            continue
        meta = n.get("meta") or {}
        if meta.get("scope") == "future":
            continue
        if meta.get("scope") != "current":
            continue
        has_op = bool(det_out[(n["id"], "DECLARES_OP")])
        has_route = bool(det_out[(n["id"], "IMPLEMENTS_OP")])
        if not has_op and not has_route:
            broken_links.append(
                {
                    "id": f"bl:req_unmapped:{n['id']}",
                    "type": "req_unmapped",
                    "source_node_id": n["id"],
                    "target_node_id": None,
                    "req_id": n.get("req_id"),
                    "reason": "当前范围需求未映射到任何 OpenAPI 契约操作或源码路由",
                    "recommended_action": "核对需求操作声明，补齐 OpenAPI 契约与对应路由实现",
                    "related_finding_ids": related_findings_for(n["id"]),
                    "candidate_chunk_ids": candidate_chunks_for(
                        n["id"], n.get("req_id")
                    ),
                }
            )

    # 2) op_unimplemented (only when source_dir is configured)
    if has_source_dir:
        for n in sorted(nodes, key=lambda x: x["id"]):
            if n["kind"] != "openapi_op":
                continue
            routes = [
                t
                for t in det_out[(n["id"], "IMPLEMENTS_OP")]
                if (node_map.get(t) or {}).get("kind") == "code_route"
            ]
            if not routes:
                broken_links.append(
                    {
                        "id": f"bl:op_unimplemented:{n['id']}",
                        "type": "op_unimplemented",
                        "source_node_id": n["id"],
                        "target_node_id": None,
                        "req_id": n.get("req_id"),
                        "reason": "OpenAPI 声明的操作在授权源码目录中未找到确定性路由实现",
                        "recommended_action": "核对路由路径与前缀挂载，或补齐接口实现",
                        "related_finding_ids": related_findings_for(n["id"]),
                        "candidate_chunk_ids": candidate_chunks_for(
                            n["id"], n.get("req_id")
                        ),
                    }
                )

    # 3) route_undocumented (only when declared OpenAPI is valid)
    if has_declared_openapi:
        for n in sorted(nodes, key=lambda x: x["id"]):
            if n["kind"] != "code_route":
                continue
            ops = [
                s
                for s in det_in[(n["id"], "IMPLEMENTS_OP")]
                if (node_map.get(s) or {}).get("kind") == "openapi_op"
            ]
            if not ops:
                broken_links.append(
                    {
                        "id": f"bl:route_undocumented:{n['id']}",
                        "type": "route_undocumented",
                        "source_node_id": n["id"],
                        "target_node_id": None,
                        "req_id": n.get("req_id"),
                        "reason": "源码中实现的路由未在声明的 OpenAPI 契约中登记",
                        "recommended_action": "在 OpenAPI 契约中补充该路由声明，或移除未登记端点",
                        "related_finding_ids": related_findings_for(n["id"]),
                        "candidate_chunk_ids": candidate_chunks_for(
                            n["id"], n.get("req_id")
                        ),
                    }
                )

    # 4) restricted_untested
    for n in sorted(nodes, key=lambda x: x["id"]):
        if n["kind"] != "requirement":
            continue
        meta = n.get("meta") or {}
        if meta.get("scope") != "current":
            continue
        role = meta.get("role")
        if not role or role == "public":
            continue
        checks = set(meta.get("checks") or [])
        if not (checks & {"access", "history"}):
            continue

        # Gather all TESTED_BY test_case nodes reachable from req, its openapi_op, or its code_route
        op_ids = det_out[(n["id"], "DECLARES_OP")]
        route_ids = list(det_out[(n["id"], "IMPLEMENTS_OP")])
        for oid in op_ids:
            for rid in det_out[(oid, "IMPLEMENTS_OP")]:
                if rid not in route_ids:
                    route_ids.append(rid)

        tc_ids = []
        for anchor in [n["id"], *op_ids, *route_ids]:
            for tid in det_out[(anchor, "TESTED_BY")]:
                if tid not in tc_ids and (node_map.get(tid) or {}).get("kind") == "test_case":
                    tc_ids.append(tid)

        tcs = [node_map[tid] for tid in tc_ids]
        hist_tcs = [t for t in tcs if (t.get("meta") or {}).get("source") == "history"]
        dyn_tcs = [t for t in tcs if (t.get("meta") or {}).get("source") == "dynamic"]

        has_hist_pos = any(
            (t.get("meta") or {}).get("role") == role
            and str((t.get("meta") or {}).get("expected_status")) == "200"
            for t in hist_tcs
        )
        has_hist_neg = any(
            (t.get("meta") or {}).get("role") != role
            and str((t.get("meta") or {}).get("expected_status")) in ("401", "403")
            for t in hist_tcs
        )
        has_dyn_neg = any(
            (t.get("meta") or {}).get("role") not in (role, None, "")
            and (t.get("meta") or {}).get("exec_status")
            in ("PASSED", "ASSERTION_FAILED")
            for t in dyn_tcs
        )

        broken = False
        if "history" in checks and not (has_hist_pos and has_hist_neg):
            broken = True
        elif not is_dynamic and not (has_hist_pos and has_hist_neg):
            broken = True
        elif is_dynamic and not has_dyn_neg:
            broken = True

        if broken:
            target_id = route_ids[0] if route_ids else (op_ids[0] if op_ids else None)
            broken_links.append(
                {
                    "id": f"bl:restricted_untested:{n['id']}",
                    "type": "restricted_untested",
                    "source_node_id": n["id"],
                    "target_node_id": target_id,
                    "req_id": n.get("req_id"),
                    "reason": "受限操作缺少非授权角色 403 拒绝样本或已核准负向实跑",
                    "recommended_action": "补充普通用户越权负向用例并经人工核准执行",
                    "related_finding_ids": related_findings_for(
                        n["id"], *op_ids, *route_ids
                    ),
                    "candidate_chunk_ids": candidate_chunks_for(
                        n["id"], n.get("req_id")
                    ),
                }
            )

    broken_node_ids = set()
    for bl in broken_links:
        if bl.get("source_node_id"):
            broken_node_ids.add(bl["source_node_id"])
        if bl.get("target_node_id"):
            broken_node_ids.add(bl["target_node_id"])
        for fid in bl.get("related_finding_ids", []):
            broken_node_ids.add(f"fnd:{fid}")

    for n in nodes:
        n["has_broken_link"] = n["id"] in broken_node_ids

    return broken_links
