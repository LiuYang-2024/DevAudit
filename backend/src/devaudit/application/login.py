"""No network I/O inside the single-writer section."""

import asyncio
from urllib.parse import urlsplit
from devaudit.domain.safety import conflict, require, Problem


def login_target(service, config):
    base = config.get("base_url")
    require(
        base and config["mode"] != "static_only" and config["environment"] != "prod",
        "PROJECT_POLICY_VIOLATION",
    )
    parsed = urlsplit(base)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    require(
        parsed.hostname in ("127.0.0.1", "localhost", "::1")
        and port != getattr(service, "management_port", 8765),
        "UNSAFE_PATH_OR_SSRF_BLOCKED",
    )
    return base


class Login:
    def login(self, pid, key, request):
        with self.vault.lease():
            return self.exchange_once(pid, key, request)

    def exchange_once(self, pid, key, request):
        self.ordinary(pid)
        role, ref = request.role, request.login_ref
        owner = ("login_exchange", self.workspace, pid, role)
        d = request.login_exchange.model_dump(exclude_none=True)
        receipt = (self.workspace, pid, key)
        vault = self.vault
        with self.store.transaction(True) as tx:
            config, _ = self.current(tx, pid)
            stamp = self.project(tx, pid)["updated_at"]
            base = login_target(self, config)
            if receipt in vault.exchanges:
                body, result = vault.exchanges[receipt]
                require(request.model_dump() == body, "IDEMPOTENCY_CONFLICT", 409)
                conflict(
                    result
                    and vault.bindings.get(result["secret_ref"]) == (base, d, ref)
                )
                return result
            values = vault.get(owner, ref)
            conflict(ref not in vault.used)
            vault.used.add(ref)
            vault.exchanges[receipt] = (request.model_dump(), None)
        try:
            raw = asyncio.run(self.transport.login(base, d, values))
            vault.protect(raw)
            with self.store.transaction(True) as tx:
                conflict(
                    self.project(tx, pid)["updated_at"] == stamp
                    and vault.owns(owner, ref)
                )
                target = vault.install(
                    ("target", self.workspace, pid, role), base, d, ref, raw
                )
                result = dict(secret_ref=target, secret_mask="***")
                vault.exchanges[receipt] = (request.model_dump(), result)
                return result
        except Exception as error:
            vault.release_login(ref)
            if isinstance(error, Problem):
                raise
            if isinstance(error, TimeoutError):
                raise Problem("LOGIN_EXCHANGE_TIMEOUT", 504, "登录换取超时") from None
            raise Problem("LOGIN_EXCHANGE_FAILED", 502, "登录换取失败") from None

    def check_binding(self, config, old, profile):
        ref = profile["secret_ref"]
        binding = self.vault.bindings.get(ref)
        prior = next(
            (p for p in old.get("auth_profiles", []) if p["secret_ref"] == ref), None
        )
        d = profile.get("login_exchange")
        if d:
            base = login_target(self, config)
            require(
                binding
                and binding[:2] == (base, d)
                or not binding
                and prior == profile
                and old["base_url"] == base
            )
        else:
            require(not binding and not (prior and prior.get("login_exchange")))
            if prior:
                require(old["base_url"] == config["base_url"])
