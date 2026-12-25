"""Each claimed attempt settles once, including bounded read retries."""

import asyncio
from time import monotonic

from devaudit.domain.safety import conflict
from devaudit.domain.transport import can_refresh, readonly
from .login import login_target


class Requests:
    def authorized(self, tx, b, row):
        current = self.batch(tx, b["id"])
        conflict(
            current["status"] == "DYNAMIC_TESTING"
            and not current["cancel_requested"]
            and current["version"] == b["version"]
        )
        tx.get(
            "execution_attempts",
            id=row["id"],
            batch_id=b["id"],
            exec_status="DISPATCHING",
        )
        conflict(
            not tx.rows(
                "execution_attempts",
                batch_id=b["id"],
                is_mutating=True,
                exec_status="UNKNOWN_OUTCOME",
            )
        )
        self.validate_approval(tx, current)
        return current

    async def throttle(self, b, row, rps):
        scope = b["project_id"], row["role"]
        while True:
            with self.store.transaction() as tx:
                self.authorized(tx, b, row)
            if not rps:
                return
            with self.rate_lock:
                now = monotonic()
                wait = self.next_send.get(scope, 0) - now
                if wait <= 0:
                    self.next_send[scope] = now + 1 / rps
                    return
            await asyncio.sleep(min(wait, 0.1))

    async def refresh(self, b, row, auth, old, summary):
        role = row["role"]
        ref = auth["secret_ref"]
        d = auth["login_exchange"]
        owner = ("target", self.workspace, b["project_id"], role)
        vault = self.vault
        with self.store.transaction(True) as tx:
            current = self.authorized(tx, b, row)
            base = login_target(self, current["input_snapshot_json"])
            binding = vault.bindings.get(ref)
            if not binding or binding[:2] != (base, d):
                return
            runtime = current["runtime_json"] or {}
            used = runtime.setdefault("refresh_used_roles", [])
            if vault.get(owner, ref) != old:
                summary["refresh"] = "shared"
                return vault.get(owner, ref)
            if role in used:
                return
            values = vault.get(("login_exchange", *owner[1:]), binding[2])
            used.append(role)
            tx.update(
                "audit_batches",
                {"id": b["id"], "version": b["version"]},
                runtime_json=runtime,
            )
        summary["refresh"] = "failed"
        try:
            async with asyncio.timeout(10):
                raw = await self.transport.login(base, d, values)
            vault.protect(raw)
            with self.store.transaction(True) as tx:
                self.authorized(tx, b, row)
                conflict(
                    vault.bindings.get(ref) == binding and vault.get(owner, ref) == old
                )
                vault.install(owner, base, d, binding[2], raw, ref)
                summary["refresh"] = "succeeded"
                return vault.get(owner, ref)
        except Exception:
            return None

    async def send_target(self, b, row, case, path, auth, key, summary):
        config = b["input_snapshot_json"]
        policy = config.get("blackbox_policy") or {}
        retries = (
            policy.get("readonly_max_retries", 0)
            if readonly(case) and not row["is_mutating"]
            else 0
        )

        async def send(credential):
            await self.throttle(b, row, policy.get("rate_limit_rps"))
            if auth:
                conflict(
                    self.vault.get(
                        ("target", self.workspace, b["project_id"], case["role"]),
                        auth["secret_ref"],
                    )
                    == credential
                )
            summary["send_count"] += 1
            async with asyncio.timeout(policy.get("timeout_sec", 10)):
                return await self.transport.target(
                    config["target_base_url"],
                    case | {"blackbox_policy": policy},
                    path,
                    auth,
                    credential,
                )

        for index in range(retries + 1):
            try:
                response = await send(key)
                break
            except (ConnectionError, TimeoutError):
                if index == retries:
                    raise
                await asyncio.sleep((index + 1) * 0.1)
        if response[0] == 401:
            summary["first_status"] = 401
            if can_refresh(config, case, row, auth):
                fresh = await self.refresh(b, row, auth, key, summary)
                if fresh:
                    response = await send(fresh)
        return response
