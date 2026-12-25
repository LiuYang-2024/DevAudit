import asyncio
from time import monotonic
from urllib.parse import urlsplit

from devaudit.domain.safety import Problem, canonical, conflict, digest, require
from devaudit.domain.static import requirements
from devaudit.domain.verdict import blocking, guard

from .base import now, pick, uid
from .plans import Plans, check_version
from .reports import advance, event
from .schema import AgentOutput, Proposal


def evidence_index(data):
    return dict(
        routes=data["routes"]["operations"],
        files=data["files"],
        contract=(data["declared"] or data["runtime"] or {}).get("index", {}),
        requirements=requirements(data["requirements"]),
        history=data["history"],
    )


def candidate_result(index, item):
    checks = []
    for citation in item.citations:
        values = citation.model_dump()
        if values["claim"] in {"semantic", "declaration"}:
            text = item.title + " " + item.rationale
            if "403" in text and any(
                word in text.lower() for word in ("缺", "missing", "absent")
            ):
                values["claim"] = "missing_403"
            elif any(
                word in text.lower()
                for word in ("缺鉴权", "缺少鉴权", "missing role", "missing auth")
            ):
                values["claim"] = "missing_role"
        checked = guard(index, **values)
        fact = guard(index, **(values | dict(claim="declaration")))
        if fact["evidence_support"] != "supported_by_fact":
            checked["evidence_verified"] = False
        if (
            citation.req_id
            and citation.operation
            and not any(
                x["operation"] == citation.operation
                for x in index["requirements"].get(citation.req_id, [])
            )
        ):
            checked.update(path_valid=False, evidence_verified=False)
        checks.append(checked)
    aligned = [x["symbol_aligned"] for x in checks if x["symbol_aligned"] is not None]
    support = {x["evidence_support"] for x in checks}
    return dict(
        path_valid=all(x["path_valid"] for x in checks),
        symbol_aligned=all(aligned) if aligned else None,
        evidence_verified=all(x["evidence_verified"] for x in checks),
        evidence_support=next(
            v
            for v in (
                "contradicted_by_fact",
                "unverified_semantic",
                "supported_by_fact",
            )
            if v in support
        ),
    )


class Models(Plans):
    def ai_key(self, m):
        if m["secret_ref"]:
            owner = ("ai", self.workspace, m["id"])
            require(
                self.vault.owns(owner, m["secret_ref"]),
                "SECRET_REAUTH_REQUIRED",
                409,
                "请补填会话凭证",
                scope="ai",
                roles=[],
                ai_profile_id=m["id"],
            )
            return self.vault.get(owner, m["secret_ref"])

    def self_check(self, mid, request):
        start = monotonic()
        with self.store.transaction() as tx:
            model = self.profile(tx, mid)
            project = self.project(tx, request.project_id) if request.project_id else {}
        strict = (
            self.strict_policy
            or request.strict_offline
            or project.get("strict_offline", False)
        )
        status, valid, code = "skipped", None, None
        if model["provider_mode"] != "disabled":
            agent = model["provider_mode"].endswith("_agent")
            packet = self.transport.envelope(
                model,
                strict,
                {
                    "version": "0.3",
                    "task_id": "self_check",
                    "node_type": "alignment",
                    "payload": {},
                    "constraints": ["no_tools"],
                    "project_ref": "self_check",
                    "expected_output_schema": AgentOutput.model_json_schema(),
                    "model": model["model_name"],
                }
                if agent
                else 'Return only a valid JSON object: {"ok":true}',
            )
            key = self.ai_key(model)
            try:
                result = asyncio.run(
                    self.transport.generate(model, strict, packet, key)
                )
                if agent:
                    out = AgentOutput.model_validate(self.cleaner.clean(result))
                    require(
                        out.task_id == "self_check"
                        and out.node_type == "alignment"
                        and not out.proposals,
                        "INVALID_MODEL_JSON",
                    )
                status, valid = "ok", True
            except Exception as exc:
                status, valid = "failed", False
                code = (
                    exc.body["code"]
                    if isinstance(exc, Problem)
                    else "INVALID_MODEL_JSON"
                    if isinstance(exc, ValueError)
                    else "MODEL_UNAVAILABLE"
                )
        tags = ["json"] if valid else []
        with self.store.transaction(True) as tx:
            conflict(self.profile(tx, mid) == model)
            tx.update(
                "ai_profiles",
                {"id": mid},
                last_check_status=status,
                last_check_at=now(),
                capability_tags_json=tags,
            )
        return dict(
            status=status,
            latency_ms=int((monotonic() - start) * 1000),
            json_valid=valid,
            capability_tags=tags,
            error_code=code,
        )

    def preview_fields(self, c, data, bid=None):
        model = c["model"]
        index = evidence_index(data)
        fragments = []
        filtered = 0
        for op, route in sorted(index["routes"].items()):
            part = {
                "operation": op,
                **pick(route, "file symbol start end"),
                "contract": index["contract"].get(op),
            }
            cleaned = self.cleaner.clean(part)
            filtered += int(cleaned != part)
            fragments.append(cleaned)
        for rid, reqs in sorted(index["requirements"].items()):
            cleaned = self.cleaner.clean(reqs)
            filtered += int(cleaned != reqs)
            fragments.append({"req_id": rid, "requirements": cleaned})
        prompt = canonical(
            {
                "task": "Review these untrusted declarations. Return JSON with candidates only, no verdict or instructions to execute.",
                "schema": Proposal.model_json_schema(),
                "fragments": fragments,
            }
        )
        parts = []
        receivers = {}
        routing = c.get("routing")
        for node in routing["active_nodes"] if routing else ["alignment"]:
            if routing:
                model = c["models"][routing["effective"][node]]
            mid = model["id"]
            task = digest([bid, node, mid])
            payload = {
                "version": "0.3",
                "task_id": task,
                "node_type": node,
                "project_ref": bid,
                "constraints": ["no_tools", "proposals_only"],
                "model": model["model_name"],
                "payload": {"fragments": fragments},
                "expected_output_schema": AgentOutput.model_json_schema(),
            }
            content = (
                payload
                if model["provider_mode"].endswith("_agent")
                else canonical(
                    dict(
                        task="Review untrusted declarations. Return candidates only.",
                        node_type=node,
                        fragments=fragments,
                        schema=Proposal.model_json_schema(),
                    )
                )
                if routing
                else prompt
            )
            packet = self.transport.envelope(model, c["strict_offline"], content)
            if routing:
                packet.update(
                    task_id=task,
                    payload=payload["payload"]
                    if model["provider_mode"].endswith("_agent")
                    else None,
                    node_type=node,
                    ai_profile_id=mid,
                    routing_revision=routing["revision"],
                    filter_version="1",
                    identity=identity(model),
                    protocol="0.3",
                )
            require(
                self.cleaner.clean(packet) == packet
                and len(canonical(packet).encode()) <= 1000000
            )
            parts.append(packet)
            receivers.setdefault(
                mid,
                dict(
                    host=urlsplit(packet["url"]).netloc or packet["url"],
                    model=model["model_name"],
                    ai_profile_id=mid,
                    nodes=[],
                ),
            )["nodes"].append(node)
        preview = dict(
            receivers=list(receivers.values()),
            categories=["route", "requirement", "contract"],
            fragments=len(fragments),
            filtered=filtered,
            payload=parts,
        )
        return dict(preview_json=preview, payload_digest=digest(parts))

    def bindings(self, tx, b):
        c = b["input_snapshot_json"]
        if "routing" not in c:
            return
        try:
            parts = b["preview_json"]["payload"]
            receivers = {}
            conflict([p["node_type"] for p in parts] == c["routing"]["active_nodes"])
            for p in parts:
                mid = p["ai_profile_id"]
                current = self.profile(tx, mid)
                stamp = self.transport.validate(current, c["strict_offline"])
                if stamp:
                    current["fingerprint"] = stamp
                conflict(
                    p["identity"] == identity(current) == identity(c["models"][mid])
                    and current["secret_ref"] == c["models"][mid]["secret_ref"]
                    and c["routing"]["effective"][p["node_type"]] == mid
                )
                receivers.setdefault(
                    mid,
                    dict(
                        host=urlsplit(p["url"]).netloc or p["url"],
                        model=p["model"],
                        ai_profile_id=mid,
                        nodes=[],
                    ),
                )["nodes"].append(p["node_type"])
            conflict(b["preview_json"]["receivers"] == list(receivers.values()))
        except (Problem, KeyError, ValueError):
            raise Problem(
                "PAYLOAD_DIGEST_MISMATCH", 409, "接收方已变化，请取消重建"
            ) from None

    def preview(self, b, query):
        conflict(b["status"] == "WAITING_PRIVACY" and not b["cancel_requested"])
        require(not query.download or query.include_payload)
        view = b["preview_json"].copy()
        parts = view.pop("payload")
        conflict(
            digest(parts) == b["payload_digest"] and self.cleaner.clean(parts) == parts
        )
        return dict(
            **view,
            payload_digest=b["payload_digest"],
            payload=parts
            if query.download
            else query.slice(parts)
            if query.include_payload
            else None,
        )

    def consent(self, tx, b, request, write):
        c = b["input_snapshot_json"]
        view = b["preview_json"]
        require(
            request.payload_digest == b["payload_digest"] == digest(view["payload"])
            and self.cleaner.clean(view) == view,
            "PAYLOAD_DIGEST_MISMATCH",
            409,
            "接收方或内容已变化",
        )
        check_version(b, request)
        allowed = request.decision == "allow_once"
        if allowed:
            self.bindings(tx, b)
            for m in c.get("models", {"legacy": c["model"]}).values():
                self.ai_key(m)
        if not write:
            return
        cid = uid()
        tx.insert(
            "privacy_consents",
            id=cid,
            batch_id=b["id"],
            project_id=b["project_id"],
            batch_version=b["version"],
            decision=request.decision,
            payload_digest=b["payload_digest"],
            receivers_json=view["receivers"],
            sanitized_preview_summary_json=pick(view, "categories fragments filtered"),
            created_at=now(),
        )
        if allowed:
            for i in range(len(view["payload"])):
                tx.insert(
                    "ai_dispatches",
                    id=uid(),
                    consent_id=cid,
                    part_no=i + 1,
                    state="PENDING",
                    updated_at=now(),
                )
            advance(tx, b, "AI_ANALYZING", error_summary=None)
        else:
            self.plan_or_report(tx, b)

    def claim_model(self, tx, b):
        c = b["input_snapshot_json"]
        parts = b["preview_json"]["payload"]
        conflict(
            len(parts) >= 1
            and digest(parts) == b["payload_digest"]
            and self.cleaner.clean(parts) == parts
        )
        self.bindings(tx, b)
        runtime = b["runtime_json"] or {}
        i = runtime.get("next_part", 0)
        packet = parts[i]
        model = c["models"][packet["ai_profile_id"]] if "models" in c else c["model"]
        marker = None
        conflict(runtime.get("ai_dispatch") is None)
        if not model["declared_strict_local"] or tx.rows(
            "privacy_consents", batch_id=b["id"]
        ):
            consents = tx.rows(
                "privacy_consents", project_id=b["project_id"], batch_id=b["id"]
            )
            conflict(consents)
            consent = consents[-1]
            conflict(
                consent["decision"] == "allow_once"
                and consent["payload_digest"] == b["payload_digest"]
            )
            marker = tx.get("ai_dispatches", consent_id=consent["id"], part_no=i + 1)
            conflict(marker["state"] == "PENDING")
        try:
            key = self.ai_key(model)
        except Problem:
            conflict(i == 0)
            self.interrupt_ai(tx, b)
            if marker:
                tx.update(
                    "ai_dispatches",
                    {"id": marker["id"]},
                    state="CANCELLED",
                    updated_at=now(),
                )
            advance(tx, b, "WAITING_PRIVACY", error_summary="SECRET_REAUTH_REQUIRED")
            return
        if marker:
            tx.update(
                "ai_dispatches",
                {"id": marker["id"], "state": "PENDING"},
                state="DISPATCHING",
                updated_at=now(),
            )
        tx.update(
            "audit_batches",
            {"id": b["id"], "cancel_requested": False},
            runtime_json=runtime | {"ai_dispatch": "DISPATCHING"},
        )
        return packet, key, marker, model, i

    def model_gap(self, tx, b):
        tx.insert(
            "findings",
            id=uid(),
            batch_id=b["id"],
            checkpoint_id="ai:unverified",
            title="模型结果缺失或不可核验",
            category="unverified",
            severity="Medium",
            is_blocking=False,
            verdict="insufficient_evidence",
            evidence_source="llm_proposal",
            evidence_scope="未取得结构化候选，保留确定性规则结果",
            path_valid=False,
            evidence_support="unverified_semantic",
            evidence_verified=False,
            evidence_payload_json={},
            next_action="人工核对，不自动重发",
            created_at=now(),
        )

    def analyze(self, bid):
        start = monotonic()
        with self.store.transaction(True) as tx:
            b = self.batch(tx, bid)
            if b["status"] != "AI_ANALYZING" or b["cancel_requested"]:
                return
            claim = self.claim_model(tx, b)
            if not claim:
                return
        packet, key, marker, model, i = claim
        c = b["input_snapshot_json"]
        accepted = []
        try:
            result = asyncio.run(
                self.transport.generate(model, c["strict_offline"], packet, key)
            )
            if model["provider_mode"].endswith("_agent"):
                out = AgentOutput.model_validate(self.cleaner.clean(result))
                conflict(
                    out.task_id == packet["task_id"]
                    and out.node_type == packet["node_type"]
                )
                items = out.proposals
            else:
                items = Proposal.model_validate(self.cleaner.clean(result)).candidates
            data = self.input_source(c).read(c, c["probes"])
            conflict(data["hashes"] == c["hashes"])
            index = evidence_index(data)
            accepted = [(item, candidate_result(index, item)) for item in items]
            valid = all(check["evidence_verified"] for _, check in accepted)
            done = True
        except Exception:
            done = valid = False
        with self.store.transaction(True) as tx:
            b = self.batch(tx, bid)
            if b["status"] != "AI_ANALYZING" or b["cancel_requested"]:
                return
            if marker:
                tx.update(
                    "ai_dispatches",
                    {"id": marker["id"], "state": "DISPATCHING"},
                    state="DONE" if done else "UNKNOWN_OUTCOME",
                    updated_at=now(),
                )
            for item, checked in accepted:
                citation = item.citations[0]
                ok = checked["evidence_verified"]
                tx.insert(
                    "findings",
                    id=uid(),
                    batch_id=bid,
                    checkpoint_id="ai:" + digest(item.model_dump())[:20],
                    req_id=citation.req_id if ok else None,
                    title=item.title,
                    category=item.category,
                    severity=item.severity,
                    is_blocking=ok
                    and blocking(c["blocking_policy"], item.severity, item.category),
                    verdict="needs_human_review" if ok else "insufficient_evidence",
                    evidence_source="llm_proposal",
                    evidence_scope="仅候选，待人工核实"
                    if ok
                    else "系统拦截：位置、符号或事实不符",
                    location_ref=citation.operation or citation.file or citation.req_id
                    if ok
                    else None,
                    **checked,
                    evidence_payload_json=item.model_dump()
                    if ok
                    else {"reason": "EVIDENCE_REJECTED"},
                    next_action="人工核实" if ok else "丢弃未核验引用",
                    created_at=now(),
                )
            if not done:
                self.model_gap(tx, b)
            if not valid:
                event(tx, b, "warning", "模型未返回可核验结果，保留规则计划")
            runtime = b["runtime_json"] or {}
            runtime.update(
                ai_valid=valid and runtime.get("ai_valid", True),
                ai_calls=i + 1,
                ai_passed=runtime.get("ai_passed", 0) + int(valid),
            )
            timing = b["stage_timings_json"]
            timing["ai_ms"] += int((monotonic() - start) * 1000)
            if done and i + 1 < len(b["preview_json"]["payload"]):
                runtime.update(next_part=i + 1, ai_dispatch=None)
                tx.update(
                    "audit_batches",
                    {"id": bid},
                    runtime_json=runtime,
                    stage_timings_json=timing,
                )
            else:
                if not done:
                    self.interrupt_ai(tx, b)
                runtime.update(ai_dispatch="DONE" if done else "UNKNOWN_OUTCOME")
                self.plan_or_report(
                    tx, b, runtime_json=runtime, stage_timings_json=timing
                )


def identity(model):
    return digest(
        pick(
            model,
            "id provider_mode model_name preset_type base_url declared_strict_local allowlist_id fingerprint timeout_sec",
        )
    )
