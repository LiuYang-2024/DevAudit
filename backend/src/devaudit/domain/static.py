"""Conservative reconciliation of explicitly declared local requirements."""

import re

from .manual import differences
from .verdict import blocking, guard, response_for, verdict


def requirements(text):
    # Markdown table: ID | operation | audience | scope | evidence requested | summary
    result = {}
    for line in text.splitlines():
        fields = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(fields) != 6 or not re.fullmatch(r"REQ-[\w-]+", fields[0]):
            continue
        rid, operation, role, scope, checks, summary = fields
        if scope not in {"future", "current"} or not summary:
            continue
        result.setdefault(rid, []).append(
            {
                "operation": operation,
                "role": role,
                "scope": scope,
                "checks": [v.strip() for v in checks.split(",")],
                "summary": summary,
            }
        )
    return result


def reconcile(data, config):
    ast = data["routes"]
    declared = data.get("declared") or data.get("runtime") or {}
    reqs = requirements(data["requirements"])
    index = {
        "routes": ast["operations"],
        "contract": declared.get("index", {}),
        "files": data["files"],
        "history": data["history"],
        "requirements": reqs,
    }
    rules = data["rules"] or {}
    policy = config.get("blocking_policy", {})
    findings = []
    plan = []

    def add(
        check,
        kind,
        title,
        category,
        severity,
        location,
        quote="",
        *,
        adequate=True,
        semantic=False,
        violation=False,
        mandatory=False,
        diff=None,
    ):
        route = index["routes"].get(op, {})
        checked = guard(
            index,
            kind,
            op,
            route.get("file", ""),
            route.get("start", 0),
            rid,
            quote,
            "declaration",
        )
        outcome = verdict(
            checked, adequate=adequate, semantic=semantic, violation=violation
        )
        if outcome == "pass":
            severity = "Info"
        checkpoint = f"{rid or 'input'}:{check}:{op}"
        source, scope = {
            "code": ("deterministic_ast", "源码声明，未实跑"),
            "contract": ("deterministic_openapi", "有效契约声明"),
            "history": ("deterministic_md_diff", "历史记录，独立于本批执行"),
            "requirement": ("deterministic_md_diff", "需求范围"),
        }[kind]
        payload = {
            "requirement": req.get("summary"),
            "audience": req.get("role"),
            "diff": diff,
            "code_location": location if kind == "code" else None,
            "check": check,
            "operation": op,
            "quoted_excerpt": quote,
            "reason": None if checked["evidence_verified"] else "引用不可核验",
        }
        findings.append(
            dict(
                checkpoint_id=checkpoint,
                req_id=rid,
                title=title,
                category=category,
                severity=severity,
                is_blocking=blocking(policy, severity, category, mandatory)
                and outcome != "pass",
                verdict=outcome,
                evidence_source=source,
                evidence_scope=scope,
                location_ref=location,
                **checked,
                evidence_payload_json=payload,
                next_action="保留依据"
                if outcome == "pass"
                else "补齐契约"
                if violation
                else "人工核实或补充证据",
            )
        )
        return checkpoint

    rid, op, req = None, "", {}
    if not reqs:
        add(
            "baseline",
            "requirement",
            "缺少可解析业务需求",
            "unverified",
            "High",
            None,
            adequate=False,
            mandatory=True,
        )
    for item in ast["uncertain"]:
        op = item
        add(
            "dynamic",
            "code",
            "动态声明无法静态定位",
            "unverified",
            "Medium",
            item,
            semantic=True,
        )
    for rid, items in reqs.items():
        for req in items:
            op = req["operation"]
            role = req["role"]
            checks = req["checks"]
            route = index["routes"].get(op)
            node = index["contract"].get(op)
            if req["scope"] == "future":
                add(
                    "scope",
                    "requirement",
                    "未来范围，未验证",
                    "unverified",
                    "Info",
                    rid,
                    req["summary"],
                    adequate=False,
                )
                continue
            if "contract" in checks:
                missing = []
                if node and role != "public":
                    if rules.get("require_security") and not node["security"]:
                        missing.append("security")
                    if rules.get("require_role") and not re.search(
                        r"(?<!\w)" + re.escape(role) + r"(?!\w)", node["description"]
                    ):
                        missing.append(role)
                    status = response_for(node["responses"], 403)
                    if rules.get("require_explicit_403") and status != "403":
                        missing.append("403")
                    elif rules.get("require_denial") and not status:
                        missing.append("denial")
                adequate = bool(
                    node
                    and any(
                        rules.get(k)
                        for k in (
                            "require_role",
                            "require_security",
                            "require_explicit_403",
                            "require_denial",
                        )
                    )
                    and declared.get("complete")
                )
                add(
                    "contract",
                    "contract",
                    "缺少 " + ", ".join(missing)
                    if missing and adequate
                    else "受限操作契约核对",
                    "doc_missing" if missing and adequate else "unverified",
                    "High",
                    op,
                    "responses",
                    adequate=adequate,
                    violation=bool(missing),
                    diff=", ".join(missing) or None,
                )
            if "history" in checks:
                records = []
                for line in index["history"].splitlines():
                    cols = [x.strip() for x in line.strip().strip("|").split("|")]
                    if (
                        len(cols) == 5
                        and cols[1:3] == [rid, op]
                        and re.fullmatch(r"TC-[\w-]+", cols[0])
                    ):
                        records.append(cols)
                anchor = records[0][0] if records else ""
                location = (
                    (config.get("test_records_path", "") + "#" + anchor)
                    if anchor
                    else None
                )
                sufficient = any(
                    x[3] != role and x[4] == "403" for x in records
                ) and any(x[3] == role and x[4] == "200" for x in records)
                add(
                    "history",
                    "history",
                    "历史正反例核对",
                    "test_insufficient" if not sufficient else "unverified",
                    "Medium",
                    location,
                    anchor,
                    adequate=sufficient,
                    diff=None if sufficient else "历史允许或拒绝样本缺失",
                )
            if "access" in checks:
                public = role == "public"
                location = (
                    f"{route['file']}:{route['start']}-{route['end']}"
                    if route
                    else None
                )
                review = (
                    not public
                    or not node
                    or not declared.get("complete")
                    or node["security"]
                    or (route and (route["ambiguous"] or route["depends"]))
                )
                category = "unverified"
                if (
                    route
                    and not public
                    and not any(
                        re.search(r"admin|role|scope", d, re.IGNORECASE)
                        for d in route["depends"]
                    )
                    and route["depends"]
                ):
                    category = "impl_defect"
                check = add(
                    "access",
                    "code" if route or config.get("source_dir") else "contract",
                    "访问范围待核" if review else "公开接口声明一致",
                    category,
                    "High" if not public else "Medium",
                    location or (op if node else None),
                    route["symbol"] if route else "security",
                    semantic=bool(review),
                    adequate=bool(route or node),
                    mandatory=not public,
                    diff="存在中间件，不能从装饰器推断实际结果"
                    if ast["middleware"]
                    else None,
                )
                plan.append((check, op, role))
            if "write" in checks:
                plan.append((f"{rid}:write:{op}", op, role))
    if data.get("manual") is not None:
        findings.extend(differences(data, config, reqs))
    if config.get("teaching_pages"):
        plan.append(("CP-09", "GET /reports", "normal_user"))
    return (
        findings,
        plan,
        {
            "requirements": list(reqs),
            "routes": ast,
            "operations": list(index["contract"]) if declared.get("complete") else [],
            "query_bounds": {
                op: meta["query_bounds"]
                for op, meta in index["contract"].items()
                if meta.get("query_bounds")
            }
            if declared.get("complete")
            else {},
        },
    )


def sample_state(path, method, config):
    names = re.findall(r"{([^}:]+)(?::[^}]+)?}", path)
    if not names:
        return {}, "not_applicable"
    values = dict(config.get("sample_vars", {}))
    for sample in config.get("scoped_samples", []):
        if (method, path) == (sample["method"], sample["path"]):
            values[sample["param_name"]] = sample["value"]
    params = {name: values[name] for name in names if name in values}
    return params, "provided_unverified" if len(params) == len(names) else "missing"
