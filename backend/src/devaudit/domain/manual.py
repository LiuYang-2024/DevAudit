"""Compare explicit declarations, preserving direction and source coordinates."""

import json
import re
from collections import defaultdict

from .safety import digest
from .verdict import blocking

OP = re.compile(
    r"\b(GET|PUT|DELETE|PATCH|POST|OPTIONS|HEAD)\s+(/[^\s\047\x60?#]*)", re.I
)
FIELD = re.compile(r"[\w-]+(?:\.[\w-]+)*")


def normalized(op):
    return re.sub(r"\{[^}]+\}", "{}", op)


def parse(text, path):
    groups = defaultdict(dict)
    complete = set()
    ambiguous = set()
    headings = {}
    op = group = anchor = fence = None
    comment = False
    block = []
    for number, line in enumerate(text.splitlines(), 1):
        if comment:
            if "-->" in line:
                comment = False
            continue
        if "<!--" in line:
            comment = "-->" not in line
            continue
        line = (
            line.strip().replace(chr(96), "")
            if not line.strip().startswith(chr(96) * 3)
            else line.strip()
        )
        if line.startswith((chr(96) * 3, "~~~")):
            if fence == "json" and op and group:
                try:
                    obj = json.loads("\n".join(block))

                    def keys(value, parent=""):
                        if isinstance(value, list):
                            for v in value:
                                yield from keys(v, parent)
                        if isinstance(value, dict):
                            for k, v in value.items():
                                yield parent + k
                                yield from keys(v, parent + k + ".")

                    for field in keys(obj):
                        places = [
                            i
                            for i, row in enumerate(block)
                            if re.search(
                                re.escape(json.dumps(field.split(".")[-1])) + r"\s*:",
                                row,
                            )
                        ]
                        if len(places) == 1:
                            n = number - len(block) + places[0]
                            groups[op, group].setdefault(
                                field,
                                dict(
                                    kind="md",
                                    ref=path + anchor,
                                    start=n,
                                    end=n,
                                    field=field,
                                ),
                            )
                except (ValueError, RecursionError):
                    ambiguous.add((op, group))
            fence = None if fence is not None else line[3:].strip().lower()
            block = []
            continue
        if fence is not None:
            block.append(line)
            continue
        if "://" in line:
            continue
        if line.startswith("#"):
            found = OP.search(line)
            explicit = re.search(r"\{#([\w-]+)\}", line)
            anchor = "#" + (explicit[1] if explicit else "L" + str(number))
            if found:
                op = found[1].upper() + " " + found[2]
                if op in headings:
                    ambiguous.add(op)
                headings[op] = dict(
                    kind="md", ref=path + anchor, start=number, end=number
                )
                group = None
                continue
            if not op:
                continue
            if re.search("status|状态码", line, re.I):
                group = "status"
            elif re.search("response|响应|返回", line, re.I):
                code = re.search(r"\b[1-5]\d\d\b", line)
                group = "response:" + (code[0] if code else "200")
            elif re.search("request|请求|参数|query|path|body|header", line, re.I):
                kind = re.search(r"query|path|header|cookie|body", line, re.I)
                group = "request:" + (kind[0].lower() if kind else "body")
            else:
                group = None
            continue
        if not group or not op:
            continue
        key = (op, group)
        if "|" in line:
            field = line.strip("|").split("|")[0].strip()
            if field.lower() in (
                "status",
                "status code",
                "code",
                "状态码",
                "field",
                "name",
                "parameter",
                "字段",
                "字段名",
                "参数名",
                "参数",
            ):
                complete.add(key)
                continue
            if key not in complete:
                continue
        elif line.startswith(("- ", "* ")):
            field = re.split(r"[\s:：]", line[2:].strip())[0]
        else:
            continue
        if not FIELD.fullmatch(field) or not field.strip("-"):
            continue
        if field in groups[key]:
            ambiguous.add(key)
        groups[key][field] = dict(
            kind="md", ref=path + anchor, start=number, end=number, field=field
        )
    return groups, complete, ambiguous, headings


def differences(data, c, reqs):
    path = c["manual_api_doc_path"].removeprefix("./")
    groups, complete, ambiguous, heads = parse(data["manual"], path)
    declared = data["declared"] or {}
    contract = declared.get("index", {}) if declared.get("complete") else {}
    routes = data["routes"]["operations"]

    def lookup(source, op):
        matches = [v for k, v in source.items() if normalized(k) == normalized(op)]
        return matches[0] if len(matches) == 1 else {}

    def result(op, locations, diff, confirmed=False, kind="contract_mismatch"):
        cp = op == "GET /reports" and any(
            x.get("field") in ("createdAt", "created_at") for x in locations
        )
        req = (
            "REQ-004"
            if cp
            else next(
                (
                    r
                    for r, items in reqs.items()
                    if any(
                        x["operation"] == op and "fields" in x["checks"] for x in items
                    )
                ),
                None,
            )
        )
        category = kind if confirmed else "unverified"
        return dict(
            checkpoint_id="CP-04" if cp else "manual:" + op + ":" + digest(diff)[:12],
            req_id=req,
            title=diff,
            category=category,
            severity="Medium",
            is_blocking=confirmed
            and blocking(c["blocking_policy"], "Medium", category),
            verdict="fail_confirmed" if confirmed else "insufficient_evidence",
            evidence_source="deterministic_md_diff",
            evidence_scope="手工文档静态对照",
            location_ref=locations[0]["ref"] if locations else None,
            path_valid=bool(locations),
            symbol_aligned=None,
            evidence_support="supported_by_fact"
            if confirmed
            else "unverified_semantic",
            evidence_verified=confirmed,
            evidence_payload_json=dict(
                check="manual_api",
                operation=op,
                diff=diff,
                locations=locations,
                hashes={
                    k: v
                    for k, v in data["hashes"].items()
                    if k in ("openapi_ref", "manual_api_doc_path")
                    or any(
                        loc["kind"] == "ast"
                        and loc["ref"].endswith(k.removeprefix("src/"))
                        for loc in locations
                    )
                },
            ),
            next_action="核对字段声明" if confirmed else "补充对照依据",
        )

    if not groups:
        yield result("", [], "未找到可比较的文档声明")
    for (op, group), md in groups.items():
        api = lookup(contract, op).get("fields", {}).get(group, {})
        route = lookup(routes, op)
        ast = (
            route.get("response_fields", {})
            if group == "response:200" and not route.get("ambiguous")
            else {}
        )
        if group.startswith("request:") and not route.get("ambiguous"):
            ast = route.get("request_fields", {}).get(group, {})
        if op in ambiguous or (op, group) in ambiguous or not (api or ast):
            yield result(op, list(md.values())[:1], "字段重复或缺少独立对照依据")
            continue
        sources = defaultdict(list)
        for field, ptr in api.items():
            sources[field].append(
                dict(
                    kind="openapi",
                    ref=declared["source"].removeprefix("./") + ptr,
                    field=field,
                )
            )
        for field, item in ast.items():
            sources[field].append(
                dict(
                    kind="ast",
                    ref=c["source_dir"].removeprefix("./") + "/" + item["file"],
                    field=field,
                    start=item["start"],
                    end=item["end"],
                    symbol=route["symbol"],
                )
            )

        def variant(name):
            parent, _, leaf = name.rpartition(".")
            return parent, leaf.replace("_", "").casefold()

        if ast and api and set(ast) != set(api):
            for field in sorted(set(ast) ^ set(api)):
                yield result(
                    op,
                    [md.get(field, heads[op]), *sources[field]],
                    "契约及代码声明不一致 " + field,
                )
            continue
        extras = set(sources) - md.keys()
        for name in sorted(md.keys() - sources.keys()):
            pairs = [k for k in extras if variant(name) == variant(k)]
            if len(pairs) == 1 and sum(variant(n) == variant(name) for n in md) == 1:
                other = pairs[0]
                extras.remove(other)
                yield result(
                    op, [md[name], *sources[other]], name + " ≠ " + other, True
                )
            elif (op, group) in complete:
                yield result(
                    op,
                    [md[name], *next(iter(sources.values()))],
                    "对照源未声明 " + name,
                    True,
                )
        if (op, group) in complete:
            for name in sorted(extras):
                yield result(
                    op,
                    [heads[op], *sources[name]],
                    "文档缺少 " + name,
                    True,
                    "doc_missing",
                )
