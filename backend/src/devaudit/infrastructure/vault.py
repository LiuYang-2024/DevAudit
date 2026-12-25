from secrets import token_urlsafe
from contextlib import contextmanager
from threading import RLock

from devaudit.domain.safety import conflict


class Vault:
    def __init__(self, sanitizer):
        self.cleaner = sanitizer
        self.pools = {"ai": {}, "target": {}, "login_exchange": {}}
        self.bindings = {}
        self.used = set()
        self.exchanges = {}
        self.protected = set()
        self.raw = {}
        self.lock = RLock()
        self.active = 0

    @contextmanager
    def lease(self):
        # Keep redaction coverage through settlement of all concurrent sends.
        with self.lock:
            self.active += 1
        try:
            yield
        finally:
            with self.lock:
                self.active -= 1
                self.sweep()

    def sweep(self):
        if self.active:
            return
        live = set(self.raw.values())
        for pool in self.pools.values():
            for ref, (_, value) in pool.items():
                if isinstance(value, dict):
                    live.update(value.values())
                    live.add(ref)
                else:
                    live.add(value)
        self.cleaner.known = self.cleaner.known.difference(self.protected - live)
        self.protected.intersection_update(live)

    def release_login(self, ref):
        with self.lock:
            self.pools["login_exchange"].pop(ref, None)
            self.sweep()

    def protect(self, *values):
        with self.lock:
            self.protected.update(values)
            self.cleaner.remember(*values)

    def install(self, owner, base, declaration, login_ref, raw, ref=None):
        value = (
            declaration["inject_name"] + "=" + raw
            if declaration["inject_as"] == "cookie"
            else raw
        )
        self.protect(raw, value)
        ref = self.put(owner, value, ref)
        self.raw[ref] = raw
        self.bindings[ref] = (base, declaration, login_ref)
        return ref

    def unbind(self, ref):
        binding = self.bindings.pop(ref, None)
        if binding:
            self.raw.pop(ref, None)
            self.release_login(binding[2])

    def owns(self, owner, ref):
        return self.pools[owner[0]].get(ref, (None,))[0] == owner

    def get(self, owner, ref):
        entry = self.pools[owner[0]].get(ref)
        conflict(entry and entry[0] == owner)
        return entry[1]

    def compatible(self, owner, ref):
        return ref.startswith("session:") and (
            self.owns(owner, ref)
            or all(ref not in pool for pool in self.pools.values())
        )

    def put(self, owner, value, ref=None):
        pool = self.pools[owner[0]]
        if ref:
            conflict(ref not in pool or self.owns(owner, ref))
        ref = ref or "session:" + token_urlsafe(24)
        old = pool.get(ref)
        pool[ref] = (owner, value)
        if owner[0] == "login_exchange":
            self.protect(ref, *value.values())
        else:
            self.cleaner.remember(value)
        self.forget_unused(old)
        return ref

    def bind(self, ref, owner):
        pool = self.pools["ai"]
        conflict(self.owns(("ai", owner[1], None), ref))
        pool[ref] = (owner, pool[ref][1])

    def remove_target(self, ref):
        self.unbind(ref)
        self.forget_unused(self.pools["target"].pop(ref, None))
        with self.lock:
            self.sweep()

    def remove(self, ref):
        self.forget_unused(self.pools["ai"].pop(ref, None))

    def forget_unused(self, old):
        if (
            old
            and old[1] not in self.protected
            and not any(
                value == old[1]
                for pool in self.pools.values()
                for _, value in pool.values()
            )
        ):
            self.cleaner.known = self.cleaner.known.difference([old[1]])
