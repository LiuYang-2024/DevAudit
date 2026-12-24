from time import monotonic

from devaudit.domain.safety import conflict, require

from .base import Context, now, pick, uid
from .schema import FINAL, Profile

PROJECT = "name mode environment strict_offline strong_build_check description"
INPUT = "version_ref source_dir requirements_path openapi_ref contract_rules_path arch_doc_path test_records_path base_url ai_profile_id confirm_remote confirm_prod"
ARRAYS = [
    "exclude_globs",
    "allowed_methods",
    "sample_vars",
    "scoped_samples",
    "auth_profiles",
]
PROFILE = "label provider_mode preset_type base_url model_name declared_strict_local secret_ref timeout_sec is_default"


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


class Projects(Context):
    def current(self, tx, pid):
        project = self.project(tx, pid)
        inputs = tx.get("project_inputs", workspace_id=self.workspace, project_id=pid)
        c = pick(project, PROJECT) | pick(inputs, INPUT)
        c.update(
            blocking_policy=project["blocking_policy_json"],
            ai_provider_mode="byom_api" if c["ai_profile_id"] else "disabled",
        )
        c.update({k: inputs[column(k)] for k in ARRAYS})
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
        return {"project_id": pid, "config": c, "warnings": warnings}

    def model(self, tx, c):
        if not c["ai_profile_id"]:
            return {}
        row = self.profile(tx, c["ai_profile_id"])
        require(row["provider_mode"] == "byom_api")
        require(
            not c["strict_offline"] or row["declared_strict_local"],
            "STRICT_OFFLINE_CONFLICT",
            400,
            "离线设置冲突",
            suggestion="改用本机模型或 disabled",
        )
        return row

    def save(self, body, key, pid=None):
        if not pid:
            with self.store.transaction() as tx:
                if replay := self.replay(tx, 2, self.workspace, key, body):
                    return replay
        else:
            with self.store.transaction() as tx:
                self.project(tx, pid)
        c = self.inputs.aliases(body)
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
                role, ref = a["role"], a["secret_ref"]
                require(
                    self.vault.owns(("target", self.workspace, pid, role), ref)
                    or target_ref(old, role) == ref
                )
            values = pick(c, INPUT) | {column(k): c[k] for k in ARRAYS}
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
            result = self.view_project(tx, pid)
            return (
                self.receipt(tx, 2, self.workspace, key, body, result)
                if new
                else result
            )

    def probe(self, pid, source):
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
                else:
                    config, _ = self.current(tx, pid)
                    if ref:
                        conflict(target_ref(config, request.role) == ref)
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
                merged = body
            else:
                require(body and set(body) <= set(PROFILE.split()))
                old = self.profile(tx, mid)
                old_ref = old["secret_ref"]
                merged = pick(old, PROFILE) | body
                if any(
                    old[k] != merged[k]
                    for k in ("base_url", "provider_mode", "preset_type")
                ):
                    if "secret_ref" not in body:
                        merged["secret_ref"] = None
                    require(not old_ref or merged["secret_ref"] != old_ref)
                for p in tx.rows(
                    "project_inputs", workspace_id=self.workspace, ai_profile_id=mid
                ):
                    conflict(merged["provider_mode"] == "byom_api")
                    require(
                        not self.project(tx, p["project_id"])["strict_offline"]
                        or merged["declared_strict_local"],
                        "STRICT_OFFLINE_CONFLICT",
                    )
            data = Profile.model_validate(merged).model_dump()
            if data["provider_mode"] == "byom_api":
                self.transport.validate(data, False)
            if not new and any(
                old[k] != data[k]
                for k in (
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
                            b["status"] not in FINAL
                            and b["input_snapshot_json"].get("ai_profile_id") == mid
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
                    conflict(
                        batch["status"] in FINAL
                        or batch["input_snapshot_json"].get("ai_profile_id") != mid
                    )
            tx.delete("ai_profiles", id=mid)
            self.vault.remove(row["secret_ref"])
        return {"deleted": True}
