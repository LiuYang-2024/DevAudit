from time import monotonic

from devaudit.domain.safety import conflict, digest, require

from .login import Login
from .base import Context, now, pick, uid
from .schema import FINAL, Profile

PROJECT = "name mode environment strict_offline strong_build_check description"
INPUT = "manual_api_doc_path version_ref source_dir requirements_path openapi_ref contract_rules_path arch_doc_path linter_config_path test_records_path frontend_url base_url ai_profile_id confirm_remote confirm_prod"
ARRAYS = [
    "exclude_globs",
    "allowed_methods",
    "sample_vars",
    "scoped_samples",
    "auth_profiles",
]
PROFILE = "allowlist_id label provider_mode preset_type base_url model_name declared_strict_local secret_ref timeout_sec is_default"


def column(name):
    return "auth_profiles_meta_json" if name == "auth_profiles" else name + "_json"


def target_ref(config, role):
    return next(
        (a["secret_ref"] for a in config.get("auth_profiles", []) if a["role"] == role),
        None,
    )


def profile_view(row):
    return dict(
        **pick(
            row,
            PROFILE.replace("secret_ref", "")
            + " id secret_mask last_check_at last_check_status",
        ),
        capability_tags=row["capability_tags_json"],
    )


NODES = ("embedding", "alignment", "test_gen", "cross_verify")
DEFAULT_RETRIEVAL = {
    "code_rag_enabled": False,
    "graph_rag_enabled": False,
    "top_k": 5,
}
DEFAULT_E2E = {
    "enabled": False,
    "routes": [],
    "login_flow": None,
    "capture_screenshots": True,
    "timeout_sec": 15,
}
DEFAULT_CROSS_VERIFY = {
    "enabled": False,
    "independent_prompt": True,
    "max_candidates": 16,
}


def encode_m3_config(c):
    linter_enabled = bool(c.get("linter_enabled", False))
    e2e_cfg = c.get("e2e_config") or DEFAULT_E2E
    cv_cfg = c.get("cross_verify_config") or DEFAULT_CROSS_VERIFY
    if not linter_enabled and e2e_cfg == DEFAULT_E2E and cv_cfg == DEFAULT_CROSS_VERIFY:
        return None
    return {
        "linter_enabled": linter_enabled,
        "e2e_config": e2e_cfg,
        "cross_verify_config": cv_cfg,
    }


def decode_m3_config(raw):
    data = raw if isinstance(raw, dict) else {}
    return {
        "linter_enabled": bool(data.get("linter_enabled", False)),
        "e2e_config": dict(DEFAULT_E2E, **(data.get("e2e_config") or {})),
        "cross_verify_config": dict(
            DEFAULT_CROSS_VERIFY, **(data.get("cross_verify_config") or {})
        ),
    }


def referenced(b, mid):
    c = b["input_snapshot_json"]
    return b["status"] not in FINAL and (
        c.get("ai_profile_id") == mid
        or mid in c.get("models", {})
        or mid in c.get("routing", {}).get("routes", {}).values()
    )


class Projects(Login, Context):
    @property
    def eval_pid(self):
        return "suite_" + digest(self.workspace)[:32]

    def ordinary(self, pid):
        require(pid != self.eval_pid, "NOT_FOUND", 404)

    def resolve(self, tx, pid, c, override=None, freeze=False):
        group = tx.rows("ai_routing", workspace_id=self.workspace, project_id=pid)
        conflict(
            not group or (len(group) == 4 and len({r["revision"] for r in group}) == 1)
        )
        revision = group[0]["revision"] if group else 0
        routes = dict.fromkeys(NODES)
        routes.update({r["node_type"]: r["ai_profile_id"] for r in group})
        routes = override or routes
        effective = dict.fromkeys(NODES)
        models = {}
        rcfg = c.get("retrieval_config") or DEFAULT_RETRIEVAL
        cv_enabled = bool((c.get("cross_verify_config") or {}).get("enabled", False))
        for node in NODES:
            if node == "embedding":
                mid = routes["embedding"]
                if not mid:
                    continue
                m = self.profile(tx, mid)
                require(
                    m["provider_mode"] in ("disabled", "byom_api"),
                    "INVALID_INPUT",
                    400,
                    "embedding 节点仅支持 disabled 或 byom_api",
                )
                if m["provider_mode"] == "disabled":
                    continue
                require(
                    not c["strict_offline"] or m["declared_strict_local"],
                    "STRICT_OFFLINE_CONFLICT",
                    400,
                    "严格离线与外部 embedding 路由冲突",
                    suggestion="将 embedding 路由改回本机或禁用，自动回退纯本地词法检索",
                )
                if freeze or override:
                    self.transport.validate(m, c["strict_offline"])
                if rcfg.get("code_rag_enabled"):
                    effective["embedding"] = mid
                    if m["secret_ref"]:
                        conflict(
                            self.vault.compatible(
                                ("ai", self.workspace, mid), m["secret_ref"]
                            )
                        )
                    models[mid] = m
                continue
            mid = routes[node] or c["ai_profile_id"]
            if not mid:
                continue
            m = self.profile(tx, mid)
            if m["provider_mode"] == "disabled":
                continue
            require(
                not c["strict_offline"] or m["declared_strict_local"],
                "STRICT_OFFLINE_CONFLICT",
            )
            if freeze or override:
                stamp = self.transport.validate(m, c["strict_offline"])
                if stamp:
                    m["fingerprint"] = stamp
            if c["ai_profile_id"] and (
                node == "alignment"
                or group
                or override
                or (node == "cross_verify" and cv_enabled)
            ):
                effective[node] = mid
                if m["secret_ref"]:
                    conflict(
                        self.vault.compatible(
                            ("ai", self.workspace, mid), m["secret_ref"]
                        )
                    )
                models[mid] = m
        return dict(
            revision=revision,
            routes=routes,
            effective=effective,
            active_nodes=[n for n in NODES if effective[n]],
        ), models

    def route(self, request):
        pid = request.project_id
        self.ordinary(pid)
        with self.store.transaction(True) as tx:
            c, _ = self.current(tx, pid)
            current, _ = self.resolve(tx, pid, c)
            routes = request.routes.model_dump()
            if routes == current["routes"] and current["revision"]:
                return current
            conflict(request.expected_revision == current["revision"])
            self.resolve(tx, pid, c, routes)
            tx.delete("ai_routing", workspace_id=self.workspace, project_id=pid)
            stamp = now()
            for node, mid in routes.items():
                tx.insert(
                    "ai_routing",
                    workspace_id=self.workspace,
                    project_id=pid,
                    node_type=node,
                    ai_profile_id=mid,
                    revision=current["revision"] + 1,
                    updated_at=stamp,
                )
            return self.resolve(tx, pid, c)[0]

    def current(self, tx, pid):
        project = self.project(tx, pid)
        inputs = tx.get("project_inputs", workspace_id=self.workspace, project_id=pid)
        c = pick(project, PROJECT) | pick(inputs, INPUT)
        c.update(
            blocking_policy=project["blocking_policy_json"],
            retrieval_config=inputs.get("retrieval_config_json")
            or DEFAULT_RETRIEVAL.copy(),
            **decode_m3_config(inputs.get("m3_config_json")),
            ai_provider_mode=self.profile(tx, c["ai_profile_id"])["provider_mode"]
            if c["ai_profile_id"]
            else "disabled",
        )
        c.update({k: inputs[column(k)] for k in ARRAYS})
        if inputs.get("blackbox_policy_json") is not None:
            c["blackbox_policy"] = inputs["blackbox_policy_json"]
        return c, inputs["probe_json"] or {}

    def view_project(self, tx, pid):
        c, _ = self.current(tx, pid)
        for field in ["confirm_prod", "confirm_remote"] + (
            ARRAYS[1:] + ["base_url"] if c["mode"] == "static_only" else []
        ):
            c.pop(field)
        warnings = []
        if not c["requirements_path"]:
            warnings.append("缺需求")
        return {
            "project_id": pid,
            "config": c,
            "warnings": warnings,
            "routing": self.resolve(tx, pid, c)[0],
        }

    def model(self, tx, c):
        if not c["ai_profile_id"]:
            return {}
        row = self.profile(tx, c["ai_profile_id"])
        require(row["provider_mode"] == c["ai_provider_mode"] != "disabled")
        require(
            not c["strict_offline"] or row["declared_strict_local"],
            "STRICT_OFFLINE_CONFLICT",
            400,
            "离线设置冲突",
            suggestion="改用本机模型或 disabled",
        )
        return row

    def save(self, body, key, pid=None):
        self.ordinary(pid)
        require(
            not self.strict_policy or body["strict_offline"], "STRICT_OFFLINE_CONFLICT"
        )
        if not pid:
            with self.store.transaction() as tx:
                if replay := self.replay(tx, 2, self.workspace, key, body):
                    return replay
        else:
            with self.store.transaction() as tx:
                self.project(tx, pid)
        c = self.inputs.aliases(body)
        for profile in c["auth_profiles"]:
            if not profile.get("login_exchange"):
                profile.pop("login_exchange", None)
            elif profile["login_exchange"]["inject_as"] == "bearer":
                profile["login_exchange"].pop("inject_name", None)
        if (
            c.get("blackbox_policy")
            and c["blackbox_policy"].get("rate_limit_rps") is None
        ):
            c["blackbox_policy"].pop("rate_limit_rps", None)
        require(self.cleaner.clean(c) == c)
        with self.store.transaction(True) as tx:
            new = not pid
            fields = dict(
                **pick(c, PROJECT),
                blocking_policy_json=c["blocking_policy"],
                updated_at=now(),
            )
            probes = {}
            if new:
                if replay := self.replay(tx, 2, self.workspace, key, body):
                    return replay
                pid = uid()
                old = {}
                tx.insert(
                    "projects",
                    id=pid,
                    workspace_id=self.workspace,
                    created_at=now(),
                    **fields,
                )
            else:
                old, probes = self.current(tx, pid)
                if old["base_url"] != c["base_url"]:
                    probes.pop("runtime_service_probe", None)
                    probes.pop("runtime_openapi_probe", None)
                if old["openapi_ref"] != c["openapi_ref"]:
                    probes.pop("declared_openapi_probe", None)
                tx.update("projects", {"id": pid}, **fields)
            self.model(tx, c)
            for a in c["auth_profiles"]:
                if not new and not a.get("login_exchange"):
                    prior = next(
                        (x for x in old["auth_profiles"] if x["role"] == a["role"]),
                        None,
                    )
                    require(not prior or not prior.get("login_exchange"))
                self.check_binding(c, old, a)
                role, ref = a["role"], a["secret_ref"]
                require(
                    self.vault.owns(("target", self.workspace, pid, role), ref)
                    or target_ref(old, role) == ref
                )
            values = (
                pick(c, INPUT)
                | {column(k): c[k] for k in ARRAYS}
                | {
                    "retrieval_config_json": c.get(
                        "retrieval_config", DEFAULT_RETRIEVAL
                    ),
                    "m3_config_json": encode_m3_config(c),
                    "blackbox_policy_json": c.get("blackbox_policy"),
                }
            )
            if new:
                tx.insert(
                    "project_inputs",
                    id=uid(),
                    project_id=pid,
                    workspace_id=self.workspace,
                    **values,
                )
            else:
                tx.update(
                    "project_inputs", {"project_id": pid}, probe_json=probes, **values
                )
            for previous in old.get("auth_profiles", []):
                if (
                    previous.get("login_exchange")
                    and previous not in c["auth_profiles"]
                ):
                    self.vault.remove_target(previous["secret_ref"])
            result = self.view_project(tx, pid)
            return (
                self.receipt(tx, 2, self.workspace, key, body, result)
                if new
                else result
            )

    def probe(self, pid, source):
        self.ordinary(pid)
        start = monotonic()
        with self.store.transaction() as tx:
            c, _ = self.current(tx, pid)
            stamp = self.project(tx, pid)["updated_at"]
        updates = self.inputs.probe(c, source)
        with self.store.transaction(True) as tx:
            conflict(self.project(tx, pid)["updated_at"] == stamp)
            _, probes = self.current(tx, pid)
            probes.update({k: {**v, "time": now()} for k, v in updates.items()})
            tx.update("project_inputs", {"project_id": pid}, probe_json=probes)
        record = next(iter(updates.values()))
        response = (
            pick(record, "reachable build_ref")
            if source == "runtime_service"
            else dict(**pick(record, "operations digest"), probed_slots=list(updates))
        )
        return dict(**response, duration_ms=int((monotonic() - start) * 1000))

    def secret(self, request):
        ref = request.secret_ref
        with self.store.transaction(True) as tx:
            if request.scope == "login_exchange":
                self.ordinary(request.project_id)
                self.project(tx, request.project_id)
                owner = (
                    request.scope,
                    self.workspace,
                    request.project_id,
                    request.role,
                )
                return dict(
                    secret_ref=self.vault.put(owner, request.value.model_dump()),
                    secret_mask="***",
                )
            if request.scope == "ai":
                owner = ("ai", self.workspace, request.ai_profile_id)
                if request.ai_profile_id:
                    ref = self.profile(tx, request.ai_profile_id)["secret_ref"]
                    conflict(ref)
            else:
                pid = request.project_id
                if request.batch_id:
                    batch = self.batch(tx, request.batch_id)
                    pid = batch["project_id"]
                    ref = target_ref(batch["input_snapshot_json"], request.role)
                    conflict(ref and ref.startswith("session:"))
                    frozen = batch["input_snapshot_json"]
                    conflict(
                        frozen["target_base_url"]
                        and frozen["target_base_url"] == frozen["base_url"]
                    )
                    if self.vault.bindings.get(ref):
                        conflict(
                            self.vault.bindings[ref][0] == frozen["target_base_url"]
                        )
                    self.vault.unbind(ref)
                else:
                    self.ordinary(pid)
                    config, _ = self.current(tx, pid)
                    if ref:
                        conflict(target_ref(config, request.role) == ref)
                        conflict(
                            not any(
                                a.get("login_exchange") and a["secret_ref"] == ref
                                for a in config["auth_profiles"]
                            )
                        )
                owner = ("target", self.workspace, pid, request.role)
            result = {
                "secret_ref": self.vault.put(owner, request.value, ref),
                "secret_mask": "***",
            }

        if request.batch_id and batch["status"] == "DYNAMIC_TESTING":
            self.schedule(self.drive, request.batch_id)
        return result

    def save_profile(self, body, key, mid=None):
        old_ref = None
        with self.store.transaction(True) as tx:
            new = not mid
            if new:
                if replay := self.replay(tx, 9, self.workspace, key, body):
                    return replay
                mid = uid()
                merged = body.copy()
            else:
                require(body and set(body) <= set(PROFILE.split()))
                old = self.profile(tx, mid)
                old_ref = old["secret_ref"]
                merged = pick(old, PROFILE) | body
                if (
                    old["provider_mode"] != merged["provider_mode"]
                    or old["allowlist_id"] != merged["allowlist_id"]
                ):
                    merged = (
                        pick(old, "label is_default timeout_sec provider_mode") | body
                    )
                    require(not old_ref or old_ref != body.get("secret_ref"))
                elif old["provider_mode"].endswith("_agent"):
                    require(not {"base_url", "preset_type"}.intersection(body))
                    for field in ("base_url", "preset_type"):
                        merged.pop(field)
                    if old["provider_mode"] == "local_cli_agent":
                        require("secret_ref" not in body)
                        merged.pop("secret_ref")
                elif any(
                    old[k] != merged[k]
                    for k in ("base_url", "provider_mode", "preset_type")
                ):
                    if "secret_ref" not in body:
                        merged["secret_ref"] = None
                    require(not old_ref or merged["secret_ref"] != old_ref)
                for p in tx.rows(
                    "project_inputs", workspace_id=self.workspace, ai_profile_id=mid
                ):
                    conflict(merged["provider_mode"] != "disabled")
                    require(
                        not self.project(tx, p["project_id"])["strict_offline"]
                        or merged.get("declared_strict_local"),
                        "STRICT_OFFLINE_CONFLICT",
                    )
            data = Profile.model_validate(merged).model_dump()
            if data["provider_mode"].endswith("_agent"):
                policy = self.transport.managed(data, self.strict_policy)["policy"]
                data.update(preset_type="custom", base_url=policy.get("base_url"))
                if not new and old_ref and old["base_url"] != data["base_url"]:
                    require(data["secret_ref"] != old_ref)
            if not new:
                for binding in tx.rows(
                    "ai_routing", workspace_id=self.workspace, ai_profile_id=mid
                ):
                    if binding["node_type"] == "embedding":
                        require(
                            data["provider_mode"] in ("disabled", "byom_api"),
                            "INVALID_INPUT",
                            400,
                            "embedding 节点仅支持 disabled 或 byom_api",
                        )
                    require(
                        data["provider_mode"] == "disabled"
                        or data["declared_strict_local"]
                        or not self.project(tx, binding["project_id"])[
                            "strict_offline"
                        ],
                        "STRICT_OFFLINE_CONFLICT",
                    )
                if pick(old, PROFILE) == data:
                    return profile_view(old)
            if data["provider_mode"] == "byom_api":
                self.transport.validate(data, False)
            if not new and any(
                old[k] != data[k]
                for k in (
                    "allowlist_id",
                    "model_name",
                    "base_url",
                    "provider_mode",
                    "secret_ref",
                    "preset_type",
                    "declared_strict_local",
                )
            ):
                data.update(
                    last_check_status=None, last_check_at=None, capability_tags_json=[]
                )
            if not new and old_ref != data["secret_ref"]:
                for p in tx.rows("projects", workspace_id=self.workspace):
                    conflict(
                        not any(
                            referenced(b, mid)
                            for b in tx.rows("audit_batches", project_id=p["id"])
                        )
                    )
            ref = data["secret_ref"]
            if ref and ref != old_ref:
                require(self.vault.owns(("ai", self.workspace, None), ref))
            if data["is_default"]:
                for other in tx.rows(
                    "ai_profiles", workspace_id=self.workspace, is_default=True
                ):
                    tx.update("ai_profiles", {"id": other["id"]}, is_default=False)
            data["secret_mask"] = "***" if ref else None
            if new:
                tx.insert(
                    "ai_profiles",
                    id=mid,
                    workspace_id=self.workspace,
                    capability_tags_json=[],
                    **data,
                )
            else:
                tx.update("ai_profiles", {"id": mid}, **data)
            result = profile_view(self.profile(tx, mid))
            if new:
                self.receipt(tx, 9, self.workspace, key, body, result)
            if ref != old_ref:
                if ref:
                    self.vault.bind(ref, ("ai", self.workspace, mid))
                self.vault.remove(old_ref)
        return result

    def delete_profile(self, mid):
        with self.store.transaction(True) as tx:
            row = self.profile(tx, mid)
            conflict(
                not tx.rows(
                    "project_inputs", workspace_id=self.workspace, ai_profile_id=mid
                )
            )
            for p in tx.rows("projects", workspace_id=self.workspace):
                for batch in tx.rows("audit_batches", project_id=p["id"]):
                    conflict(not referenced(batch, mid))
            conflict(
                not tx.rows(
                    "ai_routing", workspace_id=self.workspace, ai_profile_id=mid
                )
            )
            tx.delete("ai_profiles", id=mid)
            self.vault.remove(row["secret_ref"])
        return {"deleted": True}
