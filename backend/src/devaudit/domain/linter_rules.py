"""Pure standard-library import-linter contract evaluation over static AST edges."""

from collections import defaultdict, deque
import fnmatch


def module_matches(module_name: str, pattern: str) -> bool:
    if not module_name or not pattern:
        return False
    if "*" in pattern or "?" in pattern:
        return fnmatch.fnmatch(module_name, pattern)
    return module_name == pattern or module_name.startswith(pattern + ".")


def parse_ignore_imports(lines: list[str]) -> list[tuple[str, str]]:
    rules = []
    for raw in lines or []:
        text = raw.strip()
        if not text or text.startswith("#") or "->" not in text:
            continue
        left, _, right = text.partition("->")
        src, dst = left.strip(), right.strip()
        if src and dst:
            rules.append((src, dst))
    return rules


def is_ignored_edge(src: str, dst: str, ignore_rules: list[tuple[str, str]]) -> bool:
    return any(
        module_matches(src, sp) and module_matches(dst, dp)
        for sp, dp in ignore_rules
    )


def _expand_layers(layers: list[str], containers: list[str]) -> list[list[str]]:
    if not containers:
        return [[layer] for layer in layers]
    expanded = []
    for layer in layers:
        group = []
        for container in containers:
            if "." in layer and (
                layer == container or layer.startswith(container + ".")
            ):
                group.append(layer)
            else:
                group.append(f"{container}.{layer}")
        expanded.append(group)
    return expanded


def _find_shortest_path(
    start: str,
    target_pred,
    adj: dict[str, list[tuple[str, dict]]],
    ignore_rules: list[tuple[str, str]],
    *,
    allow_indirect: bool = True,
    max_depth: int = 16,
):
    """BFS shortest path from start to any module matching target_pred."""
    direct_ignored = []
    for dst, edge in adj.get(start, ()):
        if is_ignored_edge(start, dst, ignore_rules):
            if target_pred(dst):
                direct_ignored.append((dst, edge))
            continue
        if target_pred(dst):
            return [start, dst], edge, direct_ignored
    if not allow_indirect:
        return None, None, direct_ignored

    visited = {start}
    queue = deque()
    for dst, edge in adj.get(start, ()):
        if is_ignored_edge(start, dst, ignore_rules):
            continue
        if dst not in visited:
            visited.add(dst)
            queue.append((dst, [start, dst], edge, 1))
    while queue:
        cur, chain, first_edge, depth = queue.popleft()
        if depth >= max_depth:
            continue
        for nxt, _edge in adj.get(cur, ()):
            if is_ignored_edge(cur, nxt, ignore_rules):
                continue
            if target_pred(nxt):
                return [*chain, nxt], first_edge, direct_ignored
            if nxt not in visited:
                visited.add(nxt)
                queue.append((nxt, [*chain, nxt], first_edge, depth + 1))
    return None, None, direct_ignored


def evaluate_contracts(contracts: list[dict], edges: list[dict]) -> dict:
    """Evaluate layers / forbidden / independence contracts purely from extracted AST edges."""
    adj: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    all_sources: list[str] = []
    seen_src = set()
    for edge in edges:
        src = edge["source_module"]
        dst = edge["target_module"]
        adj[src].append((dst, edge))
        if src not in seen_src:
            seen_src.add(src)
            all_sources.append(src)

    violations = []
    seen_violations = set()
    ignored_details = []
    seen_ignored = set()

    def record_violation(contract, chain, edge, target_mod):
        key = (
            contract["contract_id"],
            edge["file"],
            edge["line"],
            edge["source_module"],
            target_mod,
        )
        if key in seen_violations:
            return
        seen_violations.add(key)
        violations.append(
            {
                "contract_id": contract["contract_id"],
                "contract_name": contract["name"],
                "contract_type": contract["type"],
                "source_module": edge["source_module"],
                "target_module": target_mod,
                "chain": chain,
                "file": edge["file"],
                "line": edge["line"],
                "statement": edge["statement"],
            }
        )

    def record_ignored(contract, edge, dst):
        key = (contract["contract_id"], edge["file"], edge["line"], edge["source_module"], dst)
        if key in seen_ignored:
            return
        seen_ignored.add(key)
        ignored_details.append(
            {
                "contract_id": contract["contract_id"],
                "contract_name": contract["name"],
                "source_module": edge["source_module"],
                "target_module": dst,
                "file": edge["file"],
                "line": edge["line"],
            }
        )

    for contract in contracts:
        ctype = contract.get("type")
        ignore_rules = parse_ignore_imports(contract.get("ignore_imports") or [])

        if ctype == "forbidden":
            sources = contract.get("source_modules") or []
            forbidden = contract.get("forbidden_modules") or []
            allow_indirect = bool(contract.get("allow_indirect_imports", False))
            check_indirect = not allow_indirect
            for src in all_sources:
                if not any(module_matches(src, pat) for pat in sources):
                    continue
                for dst, edge in adj.get(src, ()):
                    if any(module_matches(dst, fpat) for fpat in forbidden):
                        if is_ignored_edge(src, dst, ignore_rules):
                            record_ignored(contract, edge, dst)
                        else:
                            record_violation(contract, [src, dst], edge, dst)
                if check_indirect:
                    chain, edge, _ = _find_shortest_path(
                        src,
                        lambda m, fb=forbidden: any(module_matches(m, p) for p in fb),
                        adj,
                        ignore_rules,
                        allow_indirect=True,
                    )
                    if chain and edge and len(chain) > 2:
                        record_violation(contract, chain, edge, chain[-1])

        elif ctype == "layers":
            layers = contract.get("layers") or []
            containers = contract.get("containers") or []
            groups = _expand_layers(layers, containers)
            for lower_idx in range(1, len(groups)):
                lower_pats = groups[lower_idx]
                upper_pats = [
                    pat for upper_idx in range(lower_idx) for pat in groups[upper_idx]
                ]
                for src in all_sources:
                    if not any(module_matches(src, pat) for pat in lower_pats):
                        continue
                    chain, edge, ignored = _find_shortest_path(
                        src,
                        lambda m, up=upper_pats: any(module_matches(m, p) for p in up),
                        adj,
                        ignore_rules,
                        allow_indirect=True,
                    )
                    for dst, iedge in ignored:
                        record_ignored(contract, iedge, dst)
                    if chain and edge:
                        record_violation(contract, chain, edge, chain[-1])

        elif ctype == "independence":
            modules = contract.get("modules") or []
            for idx, mod in enumerate(modules):
                others = [m for j, m in enumerate(modules) if j != idx]
                for src in all_sources:
                    if not module_matches(src, mod):
                        continue
                    chain, edge, ignored = _find_shortest_path(
                        src,
                        lambda m, ot=others: any(module_matches(m, p) for p in ot),
                        adj,
                        ignore_rules,
                        allow_indirect=True,
                    )
                    for dst, iedge in ignored:
                        record_ignored(contract, iedge, dst)
                    if chain and edge:
                        record_violation(contract, chain, edge, chain[-1])

    for v in violations:
        v["ignored_imports_count"] = sum(
            1 for ig in ignored_details if ig["contract_id"] == v["contract_id"]
        )

    return {
        "violations": violations,
        "ignored_imports_count": len(ignored_details),
        "ignored_imports": ignored_details,
    }
