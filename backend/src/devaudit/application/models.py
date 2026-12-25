import asyncio
from time import monotonic
from urllib.parse import urlsplit

from devaudit.domain.cross_verify import aggregate_cross_verify
from devaudit.domain.retrieval import build_query, rank_chunks
from devaudit.domain.safety import Problem, canonical, conflict, digest, require
from devaudit.domain.static import requirements
from devaudit.domain.verdict import blocking, cap_verdict, guard

from .base import now, pick, uid
from .plans import Plans, check_version
from .reports import advance, event
from .schema import AgentCrossVerifyOutput, AgentOutput, CrossVerifyOutput, Proposal


def evidence_index(data, auth_chains=None):
    routes = {
        op: dict(meta, **(auth_chains.get(op) or {}))
        for op, meta in data["routes"]["operations"].items()
    } if auth_chains else data["routes"]["operations"]
    return dict(
        routes=routes,
        files=data["files"],
        contract=(data["declared"] or data["runtime"] or {}).get("index", {}),
        requirements=requirements(data["requirements"]),
        history=data["history"],
    )


def candidate_result(index, item):
    checks = []
    title_text = getattr(item, "title", "") or ""
    for citation in item.citations:
        values = citation.model_dump()
        if values["claim"] in {"semantic", "declaration"}:
            text = title_text + " " + item.rationale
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


def record_ai_usage(runtime, node_type, usage):
    ai_usage = dict(
        runtime.get("ai_usage")
        or {
            "total_calls": 0,
            "alignment_calls": 0,
            "cross_verify_calls": 0,
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
            "token_source": "unavailable",
        }
    )
    ai_usage["total_calls"] = int(ai_usage.get("total_calls", 0)) + 1
    if node_type == "cross_verify":
        ai_usage["cross_verify_calls"] = int(ai_usage.get("cross_verify_calls", 0)) + 1
    else:
        ai_usage["alignment_calls"] = int(ai_usage.get("alignment_calls", 0)) + 1
    if isinstance(usage, dict) and usage.get("token_source") == "provider_usage":
        ai_usage["prompt_tokens"] = int(ai_usage.get("prompt_tokens") or 0) + int(
            usage["prompt_tokens"]
        )
        ai_usage["completion_tokens"] = int(
            ai_usage.get("completion_tokens") or 0
        ) + int(usage["completion_tokens"])
        ai_usage["total_tokens"] = int(ai_usage.get("total_tokens") or 0) + int(
            usage["total_tokens"]
        )
        ai_usage["token_source"] = "provider_usage"
    runtime["ai_usage"] = ai_usage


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

    def preview_fields(
        self,
        c,
        data,
        bid=None,
        *,
        chunks=None,
        retrieval_hits=None,
        linter_findings=None,
    ):
        model = c["model"]
        index = evidence_index(data)
        fragments = []
        filtered = 0
        categories = ["route", "requirement", "contract"]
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
        rag_cfg = c.get("retrieval_config") or {}
        if rag_cfg.get("code_rag_enabled") and retrieval_hits:
            seen_cids = set()
            for rid in sorted(retrieval_hits):
                for hit in retrieval_hits[rid]:
                    cid = hit["chunk_id"]
                    if cid in seen_cids:
                        continue
                    seen_cids.add(cid)
                    chunk_frag = {
                        "kind": "code_chunk",
                        "chunk_id": cid,
                        "file_path": hit["file_path"],
                        "symbol_name": hit["symbol_name"],
                        "start_line": hit["start_line"],
                        "end_line": hit["end_line"],
                        "summary": hit["summary"],
                    }
                    cleaned = self.cleaner.clean(chunk_frag)
                    filtered += int(cleaned != chunk_frag)
                    fragments.append(cleaned)
            if seen_cids and "code_chunk" not in categories:
                categories.append("code_chunk")
        if c.get("linter_enabled") and linter_findings:
            for lf in linter_findings:
                le = (lf.get("evidence_payload_json") or {}).get("linter_evidence")
                if not le:
                    continue
                lfrag = {
                    "kind": "linter_summary",
                    "checkpoint_id": lf.get("checkpoint_id"),
                    "req_id": lf.get("req_id"),
                    "verdict": lf.get("verdict"),
                    "location_ref": lf.get("location_ref"),
                    "contract_id": le.get("contract_id"),
                    "source_module": le.get("source_module"),
                    "target_module": le.get("target_module"),
                }
                cleaned = self.cleaner.clean(lfrag)
                filtered += int(cleaned != lfrag)
                fragments.append(cleaned)
            if "linter_summary" not in categories:
                categories.append("linter_summary")
        prompt = canonical(
            {
                "task": "Review these untrusted declarations. Return JSON with candidates only, no verdict or instructions to execute.",
                "schema": Proposal.model_json_schema(),
                "fragments": fragments,
            }
        )
        cv_cfg = c.get("cross_verify_config") or {}
        cv_enabled = bool(cv_cfg.get("enabled", False))
        parts = []
        receivers = {}
        routing = c.get("routing")
        active_nodes = routing["active_nodes"] if routing else ["alignment"]
        for node in active_nodes:
            if routing:
                model = c["models"][routing["effective"][node]]
            mid = model["id"]
            if node == "embedding":
                if model["declared_strict_local"]:
                    continue
                chunk_list = list(chunks or [])
                req_items = [
                    (rid, items[0])
                    for rid, items in sorted(index["requirements"].items())
                    if items and items[0].get("scope") == "current"
                ]
                embed_texts = [
                    self.cleaner.clean(
                        f"{ch['file_path']} {ch['symbol_name']} {ch['summary_text']}"
                    )
                    for ch in chunk_list
                ] + [
                    self.cleaner.clean(
                        f"{rid} {req['operation']} {req['role']} {req['summary']}"
                    )
                    for rid, req in req_items
                ]
                if not embed_texts:
                    continue
                if "code_chunk" not in categories:
                    categories.append("code_chunk")
                task = digest([bid, node, mid])
                packet = self.transport.embedding_envelope(
                    model, c["strict_offline"], embed_texts
                )
                packet.update(
                    task_id=task,
                    node_type="embedding",
                    ai_profile_id=mid,
                    routing_revision=routing["revision"],
                    filter_version="1",
                    identity=identity(model),
                    protocol="0.3",
                    chunk_ids=[ch["id"] for ch in chunk_list],
                    req_ids=[rid for rid, _ in req_items],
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
                continue
            task = digest([bid, node, mid])
            is_m3_cv = node == "cross_verify" and cv_enabled
            if is_m3_cv:
                cv_task = (
                    "Independent blind cross-verification. Challenge or corroborate static facts with grounded citations only. Return CrossVerifyOutput JSON, no verdict."
                    if cv_cfg.get("independent_prompt", True)
                    else "Cross-verify static facts with grounded citations only. Return CrossVerifyOutput JSON, no verdict."
                )
                payload = {
                    "version": "0.3",
                    "task_id": task,
                    "node_type": "cross_verify",
                    "project_ref": bid,
                    "constraints": ["no_tools", "proposals_only", "no_verdict"],
                    "model": model["model_name"],
                    "payload": {"fragments": fragments},
                    "expected_output_schema": AgentCrossVerifyOutput.model_json_schema(),
                }
                content = (
                    payload
                    if model["provider_mode"].endswith("_agent")
                    else canonical(
                        dict(
                            task=cv_task,
                            node_type="cross_verify",
                            constraints=["no_tools", "proposals_only", "no_verdict"],
                            max_candidates=int(cv_cfg.get("max_candidates", 16)),
                            fragments=fragments,
                            schema=CrossVerifyOutput.model_json_schema(),
                        )
                    )
                )
            else:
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
            categories=categories,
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
            expected_nodes = [
                n
                for n in c["routing"]["active_nodes"]
                if not (
                    n == "embedding"
                    and c["models"][c["routing"]["effective"]["embedding"]][
                        "declared_strict_local"
                    ]
                )
            ]
            conflict([p["node_type"] for p in parts] == expected_nodes)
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
        is_embedding = packet.get("node_type") == "embedding"
        accepted = []
        embed_vectors = None
        embed_facts = None
        usage = None
        try:
            if is_embedding:
                embed_vectors = asyncio.run(
                    self.transport.embed(model, c["strict_offline"], packet, key)
                )
                expected_n = len(packet.get("chunk_ids") or []) + len(
                    packet.get("req_ids") or []
                )
                require(len(embed_vectors) == expected_n, "INVALID_MODEL_JSON")
                embed_facts = self.input_source(c).read(c, c["probes"])
                conflict(embed_facts["hashes"] == c["hashes"])
                valid = True
                done = True
            else:
                if hasattr(self.transport, "generate_with_usage"):
                    result, usage = asyncio.run(
                        self.transport.generate_with_usage(
                            model, c["strict_offline"], packet, key
                        )
                    )
                else:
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
                    items = Proposal.model_validate(
                        self.cleaner.clean(result)
                    ).candidates
                data = self.input_source(c).read(c, c["probes"])
                conflict(data["hashes"] == c["hashes"])
                auth_chains = (b.get("scan_index_json") or {}).get("auth_chains")
                index = evidence_index(data, auth_chains=auth_chains)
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
            if is_embedding and done and embed_vectors is not None:
                cids = packet.get("chunk_ids") or []
                rids = packet.get("req_ids") or []
                chunk_vecs = dict(zip(cids, embed_vectors[: len(cids)]))
                req_vecs = dict(zip(rids, embed_vectors[len(cids) :]))
                for cid, vec in chunk_vecs.items():
                    if tx.rows("code_chunks", id=cid, batch_id=bid):
                        tx.update(
                            "code_chunks",
                            {"id": cid, "batch_id": bid},
                            embedding_json=vec,
                        )
                db_chunks = [
                    dict(
                        ch,
                        tokens=ch.get("tokens_json") or [],
                        calls=ch.get("calls_json") or [],
                    )
                    for ch in tx.rows("code_chunks", batch_id=bid)
                ]
                chunks_meta_map = {
                    m["id"]: m
                    for m in ((b.get("scan_index_json") or {}).get("chunks_meta") or [])
                }
                for ch in db_chunks:
                    meta = chunks_meta_map.get(ch["id"]) or {}
                    ch.update(
                        route_method=meta.get("route_method", ""),
                        route_path=meta.get("route_path", ""),
                        is_middleware=meta.get("is_middleware", False),
                        middleware_paths=meta.get("middleware_paths", []),
                        is_auth_guard=meta.get("is_auth_guard", False),
                    )
                top_k = int((c.get("retrieval_config") or {}).get("top_k", 5))
                reqs_map = requirements(embed_facts["requirements"])
                refreshed_hits = {}
                for rid, items in sorted(reqs_map.items()):
                    if not items or items[0].get("scope") != "current":
                        continue
                    merged_by_id = {}
                    for req in items:
                        hits = rank_chunks(
                            build_query(rid, req),
                            db_chunks,
                            top_k=top_k,
                            query_embedding=req_vecs.get(rid),
                            match_mode="hybrid_consented",
                        )
                        for h in hits:
                            prev = merged_by_id.get(h["chunk_id"])
                            if not prev or h["score"] > prev["score"]:
                                merged_by_id[h["chunk_id"]] = h
                    refreshed_hits[rid] = sorted(
                        merged_by_id.values(),
                        key=lambda x: (-x["score"], x["file_path"], x["start_line"], x["chunk_id"]),
                    )[:top_k]
                scan_idx = dict(b.get("scan_index_json") or {})
                scan_idx["retrieval_hits"] = refreshed_hits
                tx.update("audit_batches", {"id": bid}, scan_index_json=scan_idx)
                b["scan_index_json"] = scan_idx
                for f in tx.rows("findings", batch_id=bid):
                    if f.get("req_id") in refreshed_hits:
                        payload = dict(f["evidence_payload_json"] or {})
                        payload["retrieved_chunks"] = refreshed_hits[f["req_id"]]
                        tx.update(
                            "findings", {"id": f["id"]}, evidence_payload_json=payload
                        )
                if (c.get("retrieval_config") or {}).get("graph_rag_enabled"):
                    self.save_graph(
                        tx,
                        b,
                        embed_facts,
                        chunks=db_chunks,
                        retrieval_hits=refreshed_hits,
                        is_dynamic=False,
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
                if is_embedding:
                    event(tx, b, "warning", "外部 embedding 失败，保留纯本地词法检索结果")
                else:
                    self.model_gap(tx, b)
            if not valid and not is_embedding:
                event(tx, b, "warning", "模型未返回可核验结果，保留规则计划")
            runtime = b["runtime_json"] or {}
            if not is_embedding:
                runtime.update(
                    ai_valid=valid and runtime.get("ai_valid", True),
                    ai_calls=runtime.get("ai_calls", 0) + 1,
                    ai_passed=runtime.get("ai_passed", 0) + int(valid),
                )
                record_ai_usage(runtime, packet.get("node_type") or "alignment", usage)
            timing = b["stage_timings_json"]
            timing["ai_ms"] += int((monotonic() - start) * 1000)
            if (done or is_embedding) and i + 1 < len(b["preview_json"]["payload"]):
                runtime.update(next_part=i + 1, ai_dispatch=None)
                tx.update(
                    "audit_batches",
                    {"id": bid},
                    runtime_json=runtime,
                    stage_timings_json=timing,
                )
            else:
                if not done and not is_embedding:
                    self.interrupt_ai(tx, b)
                runtime.update(ai_dispatch="DONE" if (done or is_embedding) else "UNKNOWN_OUTCOME")
                self.plan_or_report(
                    tx, b, runtime_json=runtime, stage_timings_json=timing
                )

    def cross_verify(self, bid):
        """Execute M3 independent cross_verify blind review node with deterministic aggregation and hard cap."""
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
        cv_cfg = c.get("cross_verify_config") or {}
        max_cands = int(cv_cfg.get("max_candidates", 16))
        cv_entries = []
        usage = None
        schema_ok = False
        try:
            if hasattr(self.transport, "generate_with_usage"):
                result, usage = asyncio.run(
                    self.transport.generate_with_usage(
                        model, c["strict_offline"], packet, key
                    )
                )
            else:
                result = asyncio.run(
                    self.transport.generate(model, c["strict_offline"], packet, key)
                )
            cleaned = self.cleaner.clean(result)
            if model["provider_mode"].endswith("_agent"):
                out = AgentCrossVerifyOutput.model_validate(cleaned)
                conflict(
                    out.task_id == packet["task_id"]
                    and out.node_type == "cross_verify"
                )
                items = out.items[:max_cands]
            else:
                items = CrossVerifyOutput.model_validate(cleaned).items[:max_cands]
            schema_ok = True
            data = self.input_source(c).read(c, c["probes"])
            conflict(data["hashes"] == c["hashes"])
            auth_chains = (b.get("scan_index_json") or {}).get("auth_chains")
            index = evidence_index(data, auth_chains=auth_chains)
            cv_entries = [
                (item.model_dump(), candidate_result(index, item)) for item in items
            ]
            valid = all(checked["evidence_verified"] for _, checked in cv_entries)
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
            agg = None
            if done:
                existing = tx.rows("findings", batch_id=bid)
                agg = aggregate_cross_verify(
                    existing, cv_entries, model_name=model.get("model_name")
                )
                for fid, cv_summary in agg["updates"].items():
                    row = next((f for f in existing if f["id"] == fid), None)
                    if row is None:
                        continue
                    payload = dict(row["evidence_payload_json"] or {})
                    payload["cross_verify"] = cv_summary
                    tx.update(
                        "findings",
                        {"id": fid},
                        evidence_payload_json=payload,
                    )
                for sup in agg["supplements"]:
                    item = sup["item"]
                    tx.insert(
                        "findings",
                        id=uid(),
                        batch_id=bid,
                        checkpoint_id="cv:" + digest(item)[:20],
                        req_id=item.get("req_id"),
                        title="交叉复核补充意见：" + (item.get("target_operation") or item["category"]),
                        category=item["category"],
                        severity=item["severity"],
                        is_blocking=False,
                        verdict=cap_verdict("needs_human_review", "cross_verify"),
                        evidence_source="cross_verify",
                        evidence_scope="多 Agent 交叉复核仅作候选参考，不作终裁",
                        location_ref=sup["location_ref"],
                        **sup["checked"],
                        evidence_payload_json={
                            "operation": item.get("target_operation"),
                            "fix": item["fix"],
                            "cross_verify": sup["cross_verify"],
                        },
                        next_action="人工复核交叉意见",
                        created_at=now(),
                    )
                for rej in agg["rejected"]:
                    item = rej["item"]
                    tx.insert(
                        "findings",
                        id=uid(),
                        batch_id=bid,
                        checkpoint_id="cv:rej:" + digest(item)[:16],
                        req_id=None,
                        title="交叉复核引用未通过核验",
                        category="unverified",
                        severity="Low",
                        is_blocking=False,
                        verdict=cap_verdict("insufficient_evidence", "cross_verify"),
                        evidence_source="cross_verify",
                        evidence_scope="系统拦截：交叉复核引用位置、符号或事实不符",
                        location_ref=None,
                        **rej["checked"],
                        evidence_payload_json={
                            "reason": "EVIDENCE_REJECTED",
                            "cross_verify": {
                                "status": "challenged",
                                "conflict_detected": False,
                                "opinions": [rej["opinion"]],
                            },
                        },
                        next_action="丢弃未核验交叉复核引用",
                        created_at=now(),
                    )
            else:
                event(tx, b, "warning", "交叉复核节点输出不合规或调用失败，已安全拦截并保留主流程结果")
            if done and not valid:
                event(tx, b, "warning", "交叉复核存在未通过三维核验的引用，已自动拦截")

            runtime = b["runtime_json"] or {}
            cv_compliant = bool(done and schema_ok and valid)
            runtime.update(
                ai_valid=valid and runtime.get("ai_valid", True),
                ai_calls=runtime.get("ai_calls", 0) + 1,
                ai_passed=runtime.get("ai_passed", 0) + int(valid),
                cross_verify_calls=runtime.get("cross_verify_calls", 0) + 1,
                cross_verify_compliant=runtime.get("cross_verify_compliant", 0)
                + int(cv_compliant),
                cross_verify_conflicts=runtime.get("cross_verify_conflicts", 0)
                + (agg["conflict_count"] if agg else 0),
                cross_verify_rejected=runtime.get("cross_verify_rejected", 0)
                + (agg["rejected_count"] if agg else 0),
            )
            record_ai_usage(runtime, "cross_verify", usage)
            elapsed = int((monotonic() - start) * 1000)
            timing = dict(b["stage_timings_json"] or {})
            timing["ai_ms"] = int(timing.get("ai_ms", 0)) + elapsed
            timing["cross_verify_ms"] = int(timing.get("cross_verify_ms", 0)) + elapsed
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
