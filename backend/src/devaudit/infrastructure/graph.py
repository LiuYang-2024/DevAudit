"""Pure in-memory NetworkX GraphRAG builder and read-only snapshot filter (zero Neo4j)."""

import re
from collections import defaultdict

import networkx as nx

from devaudit.domain.graph_rules import analyze_broken_links, compute_stats
from devaudit.domain.retrieval import normalize_path
from devaudit.domain.static import requirements as parse_requirements


def _norm_op(operation):
    if not operation:
        return ""
    method, _, path = operation.strip().partition(" ")
    if not path.strip():
        return operation.strip()
    return f"{method.upper()} {normalize_path(path)}"


def _short_sym(symbol_name):
    return (symbol_name or "").rsplit(".", 1)[-1]


def _middleware_covers(mw_paths, route_path):
    if not mw_paths or not route_path:
        return False
    norm_route = normalize_path(route_path)
    for mp in mw_paths:
        norm_mp = normalize_path(mp)
        if norm_route == norm_mp:
            return True
        if norm_mp != "/" and norm_route.startswith(norm_mp + "/"):
            return True
    return False


class NetworkXGraphEngine:
    def build(
        self,
        facts,
        config,
        *,
        chunks=None,
        retrieval_hits=None,
        test_cases=None,
        attempts=None,
        findings=None,
        is_dynamic=False,
        cleaner=None,
    ):
        G = nx.DiGraph()
        edges_list = []
        edge_keys = set()

        def add_node(
            nid,
            kind,
            label,
            *,
            req_id=None,
            location_ref=None,
            snippet=None,
            finding_id=None,
            meta=None,
        ):
            if nid in G:
                return
            G.add_node(
                nid,
                id=nid,
                kind=kind,
                label=label,
                req_id=req_id,
                location_ref=location_ref,
                snippet=snippet,
                has_broken_link=False,
                finding_id=finding_id,
                meta=meta or {},
            )

        def add_edge(source, target, relation, origin="deterministic", score=None, chunk_id=None):
            if source not in G or target not in G:
                return
            key = (source, target, relation, origin, chunk_id)
            if key in edge_keys:
                return
            edge_keys.add(key)
            eid = f"e:{len(edges_list) + 1}"
            edge = {
                "id": eid,
                "source": source,
                "target": target,
                "relation": relation,
                "origin": origin,
                "score": score,
                "chunk_id": chunk_id,
            }
            edges_list.append(edge)
            G.add_edge(source, target, **edge)

        reqs_map = parse_requirements(facts.get("requirements") or "")
        req_path_alias = (
            (config.get("requirements_path") or "docs/requirements.md").removeprefix("./")
        )
        req_by_norm_op = defaultdict(list)

        # 1) requirement nodes
        for rid, items in sorted(reqs_map.items()):
            first = items[0]
            ops = [x["operation"] for x in items]
            checks = []
            for x in items:
                for ck in x["checks"]:
                    if ck not in checks:
                        checks.append(ck)
            summary = "；".join(dict.fromkeys(x["summary"] for x in items))
            nid = f"req:{rid}"
            add_node(
                nid,
                "requirement",
                f"{rid} · {first['summary'][:48]}",
                req_id=rid,
                location_ref=req_path_alias,
                snippet=summary[:240],
                meta={
                    "scope": first["scope"],
                    "role": first["role"],
                    "operation": first["operation"],
                    "operations": ops,
                    "checks": checks,
                },
            )
            for x in items:
                req_by_norm_op[_norm_op(x["operation"])].append(rid)

        # 2) openapi_op nodes
        declared = facts.get("declared")
        runtime_spec = facts.get("runtime")
        active_spec = declared or runtime_spec or {}
        spec_source = "declared" if declared else ("runtime" if runtime_spec else None)
        op_node_by_norm = {}
        for op_name, op_meta in sorted((active_spec.get("index") or {}).items()):
            method, _, path = op_name.partition(" ")
            norm = _norm_op(op_name)
            linked_reqs = req_by_norm_op.get(norm, [])
            nid = f"op:{op_name}"
            op_node_by_norm[norm] = nid
            add_node(
                nid,
                "openapi_op",
                op_name,
                req_id=linked_reqs[0] if linked_reqs else None,
                location_ref=op_name,
                snippet=f"responses: {op_meta.get('responses', [])}",
                meta={
                    "method": method,
                    "path": path,
                    "has_security": bool(op_meta.get("security")),
                    "has_403": "403" in (op_meta.get("responses") or []),
                    "source": spec_source,
                },
            )
            for rid in linked_reqs:
                add_edge(f"req:{rid}", nid, "DECLARES_OP", "deterministic")

        # 3) code_route nodes
        routes_ops = (facts.get("routes") or {}).get("operations") or {}
        files = facts.get("files") or {}
        route_node_by_norm = {}
        route_node_by_op = {}
        route_node_by_file_sym = {}
        chunk_by_key = {}
        for ch in chunks or []:
            chunk_by_key[(ch["file_path"], _short_sym(ch["symbol_name"]))] = ch
            chunk_by_key[(ch["file_path"], ch["symbol_name"])] = ch

        for op_name, route in sorted(routes_ops.items()):
            method, _, path = op_name.partition(" ")
            norm = _norm_op(op_name)
            linked_reqs = req_by_norm_op.get(norm, [])
            nid = f"route:{route['file']}:{route['symbol']}"
            route_node_by_norm[norm] = nid
            route_node_by_op[op_name] = nid
            route_node_by_file_sym[(route["file"], route["symbol"])] = nid
            lines = (files.get(route["file"]) or "").splitlines()
            start = max(1, route.get("start") or 1)
            end = min(len(lines), route.get("end") or start)
            snippet = "\n".join(lines[start - 1 : min(end, start + 5)])[:240]
            add_node(
                nid,
                "code_route",
                f"{op_name} · {route['symbol']}",
                req_id=linked_reqs[0] if linked_reqs else None,
                location_ref=f"{route['file']}:{route['start']}-{route['end']}",
                snippet=snippet or f"def {route['symbol']}(...):",
                meta={
                    "method": method,
                    "path": path,
                    "symbol": route["symbol"],
                    "ambiguous": bool(route.get("ambiguous")),
                    "depends": list(route.get("depends") or []),
                    "auth_chain_detected": False,
                    "auth_chain": [],
                },
            )
            if norm in op_node_by_norm:
                add_edge(op_node_by_norm[norm], nid, "IMPLEMENTS_OP", "deterministic")
            else:
                for rid in linked_reqs:
                    add_edge(f"req:{rid}", nid, "IMPLEMENTS_OP", "deterministic")

        # 4) code_symbol nodes (from AST chunks)
        sym_by_qname = {}
        sym_by_short = defaultdict(list)
        middleware_nodes = []
        chunk_node_map = {}

        for ch in chunks or []:
            fp = ch["file_path"]
            qname = ch["symbol_name"]
            short = _short_sym(qname)
            if ch["chunk_kind"] == "route_handler":
                rnid = route_node_by_file_sym.get((fp, short))
                if rnid:
                    chunk_node_map[ch["id"]] = rnid
                continue
            nid = f"sym:{fp}:{short}"
            if nid in G and G.nodes[nid]["meta"].get("symbol_name") != qname:
                nid = f"sym:{fp}:{qname}"
            chunk_node_map[ch["id"]] = nid
            sym_by_qname[qname] = nid
            sym_by_short[short].append(nid)
            is_mw = bool(ch.get("is_middleware") or ch["chunk_kind"] == "middleware")
            is_guard = bool(ch.get("is_auth_guard"))
            mw_paths = list(ch.get("middleware_paths") or [])
            add_node(
                nid,
                "code_symbol",
                f"{short} · {fp}",
                req_id=None,
                location_ref=f"{fp}:{ch['start_line']}-{ch['end_line']}",
                snippet=(ch.get("summary_text") or "")[:240],
                meta={
                    "chunk_kind": ch["chunk_kind"],
                    "symbol_name": qname,
                    "is_auth_guard": is_guard,
                    "is_middleware": is_mw,
                    "middleware_paths": mw_paths,
                },
            )
            if is_mw:
                middleware_nodes.append((nid, mw_paths))

        def resolve_sym(target_name):
            if target_name in sym_by_qname:
                return sym_by_qname[target_name]
            short = _short_sym(target_name)
            cands = sym_by_short.get(short, [])
            return cands[0] if cands else None

        # Deterministic DEPENDS_ON edges: route -> symbol & symbol -> symbol
        for op_name, route in sorted(routes_ops.items()):
            rnid = route_node_by_op[op_name]
            rchunk = chunk_by_key.get((route["file"], route["symbol"]))
            raw_targets = list(route.get("depends") or [])
            if rchunk:
                raw_targets.extend(rchunk.get("calls") or rchunk.get("calls_json") or [])
            for tgt in raw_targets:
                snid = resolve_sym(tgt)
                if snid and snid != rnid:
                    add_edge(rnid, snid, "DEPENDS_ON", "deterministic")
            # Middleware path protection edges
            _, _, rpath = op_name.partition(" ")
            for mwnid, mw_paths in middleware_nodes:
                if _middleware_covers(mw_paths, rpath):
                    add_edge(rnid, mwnid, "DEPENDS_ON", "deterministic")

        for ch in chunks or []:
            if ch["chunk_kind"] == "route_handler":
                continue
            src_nid = chunk_node_map.get(ch["id"])
            if not src_nid:
                continue
            for tgt in ch.get("calls") or ch.get("calls_json") or []:
                dst_nid = resolve_sym(tgt)
                if dst_nid and dst_nid != src_nid:
                    add_edge(src_nid, dst_nid, "DEPENDS_ON", "deterministic")

        # NetworkX deterministic auth-chain traversal (max depth 6, cycle-safe)
        dep_edges = [
            (u, v)
            for u, v, d in G.edges(data=True)
            if d.get("origin") == "deterministic" and d.get("relation") == "DEPENDS_ON"
        ]
        dep_graph = nx.DiGraph()
        dep_graph.add_nodes_from(G.nodes)
        dep_graph.add_edges_from(dep_edges)

        auth_chains = {}
        for op_name, route in sorted(routes_ops.items()):
            rnid = route_node_by_op[op_name]
            lengths = nx.single_source_shortest_path_length(dep_graph, rnid, cutoff=6)
            best_chain = None
            for target_nid, dist in sorted(lengths.items(), key=lambda kv: (kv[1], kv[0])):
                if dist == 0:
                    continue
                tmeta = G.nodes[target_nid].get("meta") or {}
                if tmeta.get("is_auth_guard") or (
                    tmeta.get("is_middleware") and tmeta.get("middleware_paths")
                ):
                    best_chain = nx.shortest_path(dep_graph, rnid, target_nid)
                    break
            if best_chain:
                G.nodes[rnid]["meta"]["auth_chain_detected"] = True
                G.nodes[rnid]["meta"]["auth_chain"] = best_chain
                auth_chains[op_name] = {
                    "auth_chain_detected": True,
                    "auth_chain": best_chain,
                }

        # 5) test_case nodes: historical + dynamic
        hist_path = (
            (config.get("test_records_path") or "tests/test_report.md").removeprefix("./")
        )
        for line in (facts.get("history") or "").splitlines():
            cols = [x.strip() for x in line.strip().strip("|").split("|")]
            if len(cols) == 5 and re.fullmatch(r"TC-[\w-]+", cols[0]):
                tc_id, rid, op_name, role, status_str = cols
                nid = f"hist:{tc_id}"
                norm = _norm_op(op_name)
                add_node(
                    nid,
                    "test_case",
                    f"{tc_id} · {op_name} [{role}→{status_str}]",
                    req_id=rid,
                    location_ref=f"{hist_path}#{tc_id}",
                    snippet=f"{tc_id} {op_name} role={role} status={status_str}",
                    meta={
                        "source": "history",
                        "role": role,
                        "expected_status": status_str,
                        "is_mutating": False,
                        "exec_status": None,
                    },
                )
                if f"req:{rid}" in G:
                    add_edge(f"req:{rid}", nid, "TESTED_BY", "deterministic")
                if norm in op_node_by_norm:
                    add_edge(op_node_by_norm[norm], nid, "TESTED_BY", "deterministic")
                if norm in route_node_by_norm:
                    add_edge(route_node_by_norm[norm], nid, "TESTED_BY", "deterministic")

        last_attempt = {}
        for a in attempts or []:
            if a.get("runner") == "httpx":
                last_attempt[a["test_case_id"]] = a

        for case in test_cases or []:
            cid = case["id"]
            nid = f"tc:{cid}"
            op_name = f"{case['method']} {case['path']}"
            norm = _norm_op(op_name)
            att = last_attempt.get(cid)
            exec_status = att["exec_status"] if att else None
            src_ref = case.get("source_ref") or ""
            req_id = (
                src_ref.split(":")[0]
                if src_ref.startswith("REQ-")
                else (req_by_norm_op.get(norm) or [None])[0]
            )
            add_node(
                nid,
                "test_case",
                f"{op_name} [{case['role']}]",
                req_id=req_id,
                location_ref=f"{op_name} [{case['role']}]",
                snippet=f"role={case['role']} status={exec_status or 'PLANNED'}",
                meta={
                    "source": "dynamic",
                    "role": case["role"],
                    "is_mutating": bool(case.get("is_mutating")),
                    "exec_status": exec_status,
                },
            )
            if req_id and f"req:{req_id}" in G:
                add_edge(f"req:{req_id}", nid, "TESTED_BY", "deterministic")
            if norm in op_node_by_norm:
                add_edge(op_node_by_norm[norm], nid, "TESTED_BY", "deterministic")
            if norm in route_node_by_norm:
                add_edge(route_node_by_norm[norm], nid, "TESTED_BY", "deterministic")

        # 6) finding nodes
        for f in findings or []:
            fid = f["id"]
            nid = f"fnd:{fid}"
            payload = f.get("evidence_payload_json") or {}
            op_name = payload.get("operation") or ""
            norm = _norm_op(op_name)
            add_node(
                nid,
                "finding",
                f"{f['title']} · {f['verdict']}",
                req_id=f.get("req_id"),
                location_ref=f.get("location_ref"),
                snippet=(payload.get("diff") or f.get("evidence_scope") or "")[:240],
                finding_id=fid,
                meta={
                    "checkpoint_id": f["checkpoint_id"],
                    "category": f["category"],
                    "severity": f["severity"],
                    "verdict": f["verdict"],
                    "evidence_source": f["evidence_source"],
                    "is_blocking": bool(f.get("is_blocking")),
                },
            )
            if f.get("req_id") and f"req:{f['req_id']}" in G:
                add_edge(nid, f"req:{f['req_id']}", "EVIDENCES", "deterministic")
            if norm in op_node_by_norm:
                add_edge(nid, op_node_by_norm[norm], "EVIDENCES", "deterministic")
            if norm in route_node_by_norm:
                add_edge(nid, route_node_by_norm[norm], "EVIDENCES", "deterministic")
            if payload.get("chunk_id") and payload["chunk_id"] in chunk_node_map:
                add_edge(
                    nid, chunk_node_map[payload["chunk_id"]], "EVIDENCES", "deterministic"
                )
            if payload.get("test_case_id") and f"tc:{payload['test_case_id']}" in G:
                add_edge(nid, f"tc:{payload['test_case_id']}", "EVIDENCES", "deterministic")

        # 7) RETRIEVED_FOR edges (strictly origin='retrieved')
        for rid, hits in sorted((retrieval_hits or {}).items()):
            req_nid = f"req:{rid}"
            if req_nid not in G:
                continue
            for hit in hits:
                target_nid = chunk_node_map.get(hit["chunk_id"])
                if not target_nid:
                    short = _short_sym(hit.get("symbol_name"))
                    target_nid = route_node_by_file_sym.get((hit["file_path"], short))
                    if not target_nid:
                        cand = f"sym:{hit['file_path']}:{short}"
                        if cand in G:
                            target_nid = cand
                if target_nid and target_nid in G:
                    add_edge(
                        req_nid,
                        target_nid,
                        "RETRIEVED_FOR",
                        origin="retrieved",
                        score=hit["score"],
                        chunk_id=hit["chunk_id"],
                    )

        nodes_list = [dict(G.nodes[nid]) for nid in G.nodes]
        broken_links = analyze_broken_links(
            nodes_list,
            edges_list,
            has_source_dir=bool(config.get("source_dir")),
            has_declared_openapi=bool((facts.get("declared") or {}).get("complete")),
            is_dynamic=is_dynamic,
        )
        stats = compute_stats(nodes_list, edges_list, broken_links)

        graph_json = {"nodes": nodes_list, "edges": edges_list}
        if cleaner is not None:
            graph_json = cleaner.clean(graph_json)
            broken_links = cleaner.clean(broken_links)
            stats = cleaner.clean(stats)

        return {
            "graph_json": graph_json,
            "broken_links_json": broken_links,
            "stats_json": stats,
            "auth_chains": auth_chains,
        }

    def filter_snapshot(
        self,
        graph_json,
        broken_links,
        stats,
        *,
        kind=None,
        only_broken=False,
        req_id=None,
    ):
        nodes = list(graph_json.get("nodes") or [])
        edges = list(graph_json.get("edges") or [])
        bl = list(broken_links or [])

        G = nx.DiGraph()
        for n in nodes:
            G.add_node(n["id"], **n)
        for e in edges:
            G.add_edge(e["source"], e["target"], **e)

        kept_ids = {n["id"] for n in nodes}

        # 1) Filter by req_id (matching nodes + 1-hop neighbors)
        if req_id:
            seeds = {
                n["id"]
                for n in nodes
                if n.get("req_id") == req_id or n["id"] == f"req:{req_id}"
            }
            neighbors = set(seeds)
            for s in seeds:
                if s in G:
                    neighbors.update(G.successors(s))
                    neighbors.update(G.predecessors(s))
            kept_ids &= neighbors
            bl = [
                item
                for item in bl
                if item.get("req_id") == req_id
                or item.get("source_node_id") in kept_ids
                or item.get("target_node_id") in kept_ids
            ]

        # 2) Filter by only_broken
        if only_broken:
            broken_ids = set()
            for item in bl:
                if item.get("source_node_id"):
                    broken_ids.add(item["source_node_id"])
                if item.get("target_node_id"):
                    broken_ids.add(item["target_node_id"])
                for fid in item.get("related_finding_ids") or []:
                    broken_ids.add(f"fnd:{fid}")
            kept_ids &= broken_ids

        # 3) Filter by kind
        if kind:
            kept_ids = {
                n["id"] for n in nodes if n["id"] in kept_ids and n.get("kind") == kind
            }

        filtered_nodes = [n for n in nodes if n["id"] in kept_ids]
        filtered_edges = [
            e for e in edges if e["source"] in kept_ids and e["target"] in kept_ids
        ]
        return {
            "nodes": filtered_nodes,
            "edges": filtered_edges,
            "broken_links": bl,
            "stats": stats,
        }
