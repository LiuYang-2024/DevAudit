import hashlib
import json
import re


class Problem(Exception):
    def __init__(self, code="INVALID_INPUT", status=400, message="请修正字段", **extra):
        super().__init__(code)
        self.status = status
        self.body = dict(code=code, message=message, **extra)


def require(condition, code="INVALID_INPUT", status=400, message="请修正字段", **extra):
    if not condition:
        raise Problem(code, status, message, **extra)


def conflict(condition):
    require(condition, "STATE_CONFLICT", 409, "当前状态不允许此操作，请刷新或重建批次")


def canonical(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


KEY = re.compile(
    r"(?i)^(?:.*[-_])?(?:authorization|cookie|(?:access|refresh|id)?token|password|passwd|api[-_]?key|(?:client)?secret|accesskey|private[-_]?key|email|phone|credential|sessionid)$"
)
RISK = re.compile(r"""(?ix)
    \b(?:bearer|basic)\s+\S+ |
    (?:authorization|cookie|token|password|passwd|api[-_]?key|secret|sessionid|private[-_]?key)["']?\s*[:=] |
    (?:sk-|ghp_|AKIA)[a-z0-9_-]{6,} | eyJ[\w-]+\.[\w-]+\.[\w-]+ |
    https?://[^/\s]*@ | https?://[^\s]*[?#] | \?\w+= |
    [\w.+-]+@[\w.-]+\.\w+ | (?<!\w)1[3-9]\d{9}(?!\w) |
    \b[a-z]:[\\/] | (?:^|\s)/(?:home|users|root|etc|var|private|tmp)/ |
    traceback\s*\( | -----BEGIN | \x00 | \\\\[^\\]+\\
""")


SAFE_META_KEYS = frozenset(
    {
        "requires_secret",
        "graph_ready",
        "has_broken_link",
        "purged",
        "code_rag_enabled",
        "graph_rag_enabled",
        "is_auth_guard",
        "comparable",
        "linter_enabled",
        "capture_screenshots",
        "independent_prompt",
        "e2e_available",
        "e2e_enabled",
        "confirm_e2e",
        "redacted",
        "conflict_detected",
        "evidence_verified",
        "cross_verify_enabled",
        "available",
        "total_tokens",
        "prompt_tokens",
        "completion_tokens",
    }
)


class Sanitizer:
    def __init__(self):
        self.known = frozenset()

    def remember(self, *values):
        self.known = self.known.union(v for v in values if v)

    def clean(self, value, depth=0):
        if depth > 40:
            return "***"
        if isinstance(value, dict):
            return {
                self.clean(str(k), depth + 1): "***"
                if KEY.fullmatch(str(k))
                and not (str(k) in SAFE_META_KEYS and isinstance(v, (bool, int)))
                else self.clean(v, depth + 1)
                for k, v in value.items()
            }
        if isinstance(value, (tuple, list)):
            return [self.clean(v, depth + 1) for v in value]
        if isinstance(value, bytes):
            return {
                "type": "binary",
                "length": len(value),
                "digest": hashlib.sha256(value).hexdigest(),
            }
        if isinstance(value, str) and (
            RISK.search(value)
            or any(
                s == value
                or (len(s) >= 4 and s in value)
                or (
                    len(s) < 4
                    and re.search(r"(?<!\w)" + re.escape(s) + r"(?!\w)", value)
                )
                for s in self.known
            )
        ):
            return "***"
        return value
