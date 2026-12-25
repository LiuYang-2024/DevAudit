from secrets import token_urlsafe

from devaudit.domain.safety import conflict


class Vault:
    def __init__(self, sanitizer):
        self.cleaner = sanitizer
        self.pools = {"ai": {}, "target": {}}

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
        self.cleaner.remember(value)
        self.forget_unused(old)
        return ref

    def bind(self, ref, owner):
        pool = self.pools["ai"]
        conflict(self.owns(("ai", owner[1], None), ref))
        pool[ref] = (owner, pool[ref][1])

    def remove_target(self, ref):
        self.forget_unused(self.pools["target"].pop(ref, None))

    def remove(self, ref):
        self.forget_unused(self.pools["ai"].pop(ref, None))

    def forget_unused(self, old):
        if old and not any(
            value == old[1]
            for pool in self.pools.values()
            for _, value in pool.values()
        ):
            self.cleaner.known = self.cleaner.known.difference([old[1]])
