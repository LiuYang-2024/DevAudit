"""Validate all resolved addresses, pin a literal, preserve TLS hostname and Host."""

import asyncio
import ipaddress
import json
import logging
from contextvars import ContextVar
import re
import socket
import ssl
from functools import cache
from urllib.parse import urlsplit, urlencode

import httpx

from devaudit.domain.safety import Problem, canonical, require

from . import agents
from .local import OFFLINE, UNSAFE, endpoint


# HTTP core DEBUG records can include raw Set-Cookie and response headers.
# Suppress only the current credential-bearing operation, never other tasks.
_confidential = ContextVar("credential_request", default=False)


def _public_record(record):
    return not _confidential.get()


for _name in (
    "httpcore.http11",
    "httpcore.http2",
    "httpcore.connection",
    "httpx",
    "http.cookiejar",
):
    logging.getLogger(_name).addFilter(_public_record)


async def private_exchange(*args, **kwargs):
    token = _confidential.set(True)
    try:
        return await exchange(*args, **kwargs)
    finally:
        _confidential.reset(token)


def model_endpoint(url, local):
    p = urlsplit(url)
    if local or p.hostname in {"localhost", "127.0.0.1", "::1"}:
        return endpoint(url, local)
    require(
        p.scheme == "https"
        and p.hostname
        and p.username is None
        and p.port != 0
        and not re.search(r"[\s\\?#%]", url)
        and ".." not in p.path.split("/")
        and re.fullmatch(r"[a-zA-Z0-9.-]+", p.hostname),
        UNSAFE,
    )
    return p, p.port or 443


@cache
def tls_context():
    # Avoid global proxy and key-log environment settings.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_default_certs()
    return ctx


async def exchange(
    method,
    url,
    headers,
    timeout,
    *,
    local=True,
    content=None,
    limit=2_000_000,
    declaration=None,
):
    query = None
    if (
        local
        and method in ("GET", "HEAD", "OPTIONS")
        and re.fullmatch(
            r"https?://(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?/[A-Za-z0-9_./-]*\?[A-Za-z_][A-Za-z0-9_-]*=-?\d{1,12}",
            url,
        )
    ):
        url, query = url.split("?", 1)
    parsed, port = model_endpoint(url, local)
    async with asyncio.timeout(timeout):
        addresses = await asyncio.get_running_loop().getaddrinfo(
            parsed.hostname, port, type=socket.SOCK_STREAM
        )
        ips = [addr[4][0] for addr in addresses]
        is_loop = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        require(
            ips
            and all(
                ip in {"127.0.0.1", "::1"}
                if is_loop
                else ipaddress.ip_address(ip).is_global
                and not ipaddress.ip_address(ip).is_multicast
                and ip != "168.63.129.16"
                for ip in ips
            ),
            UNSAFE,
        )
        ip = "127.0.0.1" if "127.0.0.1" in ips else ips[0]
        target = httpx.URL(url).copy_with(host=ip)
        async with httpx.AsyncClient(
            verify=tls_context(),
            trust_env=False,
            follow_redirects=False,
            timeout=timeout,
        ) as client:
            async with client.stream(
                method,
                target,
                content=content,
                params=query,
                headers={
                    **headers,
                    "Host": parsed.netloc,
                    "Accept-Encoding": "identity",
                },
                extensions={"sni_hostname": parsed.hostname},
            ) as r:
                require(not 300 <= r.status_code < 400, UNSAFE)
                require(
                    r.headers.get("content-encoding", "identity").lower() == "identity",
                    UNSAFE,
                )
                if method != "HEAD" and "content-length" in r.headers:
                    require(
                        int(r.headers["content-length"]) <= limit, "RESPONSE_TOO_LARGE"
                    )
                data = bytearray()
                async for chunk in r.aiter_raw():
                    require(len(data) + len(chunk) <= limit, "RESPONSE_TOO_LARGE")
                    data.extend(chunk)
                if declaration:
                    require(200 <= r.status_code < 300)
                    return extract_login(declaration, r.headers, data)
                return r.status_code, r.headers.get("content-type", ""), bytes(data)


def extract_login(d, headers, data):
    def unique(pairs):
        require(len(pairs) == len(dict(pairs)))
        return dict(pairs)

    name = d["extract_key"]
    if d["extract_from"] == "json_path":
        value = json.loads(data.decode("utf8"), object_pairs_hook=unique)
        canonical(value)
        for part in name.split("."):
            require(isinstance(value, dict))
            value = value[part]
    elif d["extract_from"] == "header":
        (value,) = headers.get_list(name)
        require("," not in value)
    else:
        (value,) = [
            s.split(";", 1)[0].partition("=")[2]
            for s in headers.get_list("set-cookie")
            if s.partition("=")[0].strip() == name
        ]
        require("," not in value)
    require(
        isinstance(value, str)
        and value.strip()
        and len(value) <= 8192
        and re.fullmatch(r"[ -~]+", value)
    )
    if d["inject_as"] == "cookie":
        require(not re.search(r'[;,\s"\\]', value))
    return value


def _extract_usage(data, preset):
    """Extract genuine provider token usage only; never fabricate estimates."""
    if not isinstance(data, dict):
        return None
    if preset == "gemini":
        meta = data.get("usageMetadata")
        if isinstance(meta, dict):
            pt = meta.get("promptTokenCount")
            ct = meta.get("candidatesTokenCount")
            tt = meta.get("totalTokenCount")
            if all(
                isinstance(v, int) and not isinstance(v, bool) and v >= 0
                for v in (pt, ct, tt)
            ):
                return {
                    "prompt_tokens": pt,
                    "completion_tokens": ct,
                    "total_tokens": tt,
                    "token_source": "provider_usage",
                }
        return None
    if preset == "ollama":
        pt = data.get("prompt_eval_count")
        ct = data.get("eval_count")
        if all(
            isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in (pt, ct)
        ):
            return {
                "prompt_tokens": pt,
                "completion_tokens": ct,
                "total_tokens": pt + ct,
                "token_source": "provider_usage",
            }
        return None
    usage = data.get("usage")
    if isinstance(usage, dict):
        pt = usage.get("prompt_tokens")
        ct = usage.get("completion_tokens")
        tt = usage.get("total_tokens")
        if all(
            isinstance(v, int) and not isinstance(v, bool) and v >= 0
            for v in (pt, ct, tt)
        ):
            return {
                "prompt_tokens": pt,
                "completion_tokens": ct,
                "total_tokens": tt,
                "token_source": "provider_usage",
            }
    return None


class OpenAICompatAdapter:
    def detect(self):
        rows, warnings = agents.catalog(model_endpoint)
        return dict(
            items=[
                {k: v for k, v in item.items() if k not in ("fingerprint", "policy")}
                for item in rows.values()
            ],
            warnings=warnings,
        )

    def managed(self, profile, strict):
        require(not strict, OFFLINE)
        item = agents.catalog(model_endpoint)[0].get(profile["allowlist_id"])
        require(
            item
            and item["availability"] == "available"
            and item["provider_mode"] == profile["provider_mode"]
            and profile["model_name"] in item["models"]
        )
        policy = item["policy"]
        require(bool(profile.get("secret_ref")) == policy.get("requires_secret", False))
        return item

    def validate(self, profile, strict):
        if profile["provider_mode"].endswith("_agent"):
            item = self.managed(profile, strict)
            require(
                profile["base_url"] == item["policy"].get("base_url")
                and profile.get("fingerprint", item["fingerprint"])
                == item["fingerprint"]
            )
            return item["fingerprint"]
        require(
            profile["provider_mode"] == "byom_api"
            and (not strict or profile["declared_strict_local"]),
            OFFLINE,
            400,
            "离线设置冲突",
        )
        p, _ = model_endpoint(profile["base_url"], profile["declared_strict_local"])
        if not profile.get("secret_ref"):
            require(
                p.hostname in {"localhost", "127.0.0.1", "::1"}
                and profile["preset_type"] != "gemini"
            )
        require(
            re.fullmatch(r"[\w.:/-]+", profile["model_name"])
            and ".." not in profile["model_name"]
        )

    def envelope(self, profile, strict, prompt):
        self.validate(profile, strict)
        model = profile["model_name"]
        if profile["provider_mode"].endswith("_agent"):
            return {
                "model": model,
                "url": profile["base_url"] or "cli:" + profile["allowlist_id"],
                "body": prompt,
            }
        base = profile["base_url"].rstrip("/")
        preset = profile["preset_type"]
        if preset == "gemini":
            if not re.search(r"/v\d+(?:beta)?$", base):
                base += "/v1beta"
            url = base + "/models/" + model.removeprefix("models/") + ":generateContent"
            body = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json"},
            }
        else:
            messages = [{"role": "user", "content": prompt}]
            body = {"messages": messages, "model": model, "stream": False}
            if preset == "ollama":
                url = base.removesuffix("/api") + "/api/chat"
                body["format"] = "json"
            else:
                if not urlsplit(base).path:
                    base += "/v1"
                url = (
                    base
                    if base.endswith("/chat/completions")
                    else base + "/chat/completions"
                )
        return {"url": url, "model": model, "body": body}

    def embedding_envelope(self, profile, strict, texts):
        require(profile["provider_mode"] == "byom_api")
        self.validate(profile, strict)
        model = profile["model_name"]
        base = profile["base_url"].rstrip("/")
        preset = profile["preset_type"]
        if preset == "gemini":
            if not re.search(r"/v\d+(?:beta)?$", base):
                base += "/v1beta"
            mname = model.removeprefix("models/")
            url = base + "/models/" + mname + ":batchEmbedContents"
            body = {
                "requests": [
                    {
                        "model": "models/" + mname,
                        "content": {"parts": [{"text": t}]},
                    }
                    for t in texts
                ]
            }
        elif preset == "ollama":
            url = base.removesuffix("/api") + "/api/embed"
            body = {"model": model, "input": list(texts)}
        else:
            if not urlsplit(base).path:
                base += "/v1"
            url = base if base.endswith("/embeddings") else base + "/embeddings"
            body = {"model": model, "input": list(texts)}
        return {"url": url, "model": model, "body": body}

    async def embed(self, profile, strict, envelope, key):
        require(profile["provider_mode"] == "byom_api")
        self.validate(profile, strict)
        expected = self.embedding_envelope(profile, strict, [])
        require(
            envelope["url"] == expected["url"]
            and envelope["model"] == expected["model"],
            UNSAFE,
        )
        headers = {"Content-Type": "application/json"}
        preset = profile["preset_type"]
        if key:
            if preset == "gemini":
                headers["x-goog-api-key"] = key
            else:
                headers["Authorization"] = "Bearer " + key
        status, _, raw = await exchange(
            "POST",
            envelope["url"],
            headers,
            profile["timeout_sec"],
            local=profile["declared_strict_local"],
            content=canonical(envelope["body"]).encode(),
        )
        require(200 <= status < 300, "MODEL_UNAVAILABLE")
        try:
            data = json.loads(raw)
            if preset == "gemini":
                vectors = [item["values"] for item in data["embeddings"]]
            elif preset == "ollama":
                vectors = data["embeddings"]
            else:
                items = sorted(data["data"], key=lambda x: x.get("index", 0))
                vectors = [item["embedding"] for item in items]
            require(
                isinstance(vectors, list)
                and all(
                    isinstance(vec, list)
                    and vec
                    and all(
                        isinstance(v, (int, float)) and not isinstance(v, bool)
                        for v in vec
                    )
                    for vec in vectors
                ),
                "INVALID_MODEL_JSON",
            )
            return [[float(v) for v in vec] for vec in vectors]
        except (ValueError, TypeError, KeyError, IndexError, RecursionError):
            raise Problem("INVALID_MODEL_JSON") from None

    async def generate(self, profile, strict, envelope, key):
        result, _ = await self.generate_with_usage(profile, strict, envelope, key)
        return result

    async def generate_with_usage(self, profile, strict, envelope, key):
        self.validate(profile, strict)
        expected = self.envelope(profile, strict, "")
        require(
            envelope["url"] == expected["url"]
            and envelope["model"] == expected["model"],
            UNSAFE,
        )
        headers = {"Content-Type": "application/json"}
        if profile["provider_mode"].endswith("_agent"):
            if key:
                headers["Authorization"] = "Bearer " + key
            if profile["provider_mode"] == agents.CLI:
                raw = await agents.invoke(
                    self.managed(profile, strict)["policy"],
                    envelope["body"],
                    profile["timeout_sec"],
                )
            else:
                status, _, raw = await exchange(
                    "POST",
                    expected["url"],
                    headers,
                    profile["timeout_sec"],
                    local=False,
                    content=canonical(envelope["body"]).encode(),
                )
                require(200 <= status < 300, "MODEL_UNAVAILABLE")
            return agents.decode(raw), None
        preset = profile["preset_type"]
        if key:
            if preset == "gemini":
                headers["x-goog-api-key"] = key
            else:
                headers["Authorization"] = "Bearer " + key
        status, _, raw = await exchange(
            "POST",
            envelope["url"],
            headers,
            profile["timeout_sec"],
            local=profile["declared_strict_local"],
            content=canonical(envelope["body"]).encode(),
        )
        require(200 <= status < 300, "MODEL_UNAVAILABLE")
        try:
            data = json.loads(raw)
            if preset == "gemini":
                text = data["candidates"][0]["content"]["parts"][0]["text"]
            elif preset == "ollama":
                text = data["message"]["content"]
            else:
                text = data["choices"][0]["message"]["content"]
            result = json.loads(text)
            canonical(result)
            require(isinstance(result, dict), "INVALID_MODEL_JSON")
            return result, _extract_usage(data, preset)
        except (ValueError, TypeError, KeyError, IndexError, RecursionError):
            raise Problem("INVALID_MODEL_JSON") from None

    def contract_status(self, method, path, status, expected):
        # No generation or transport. Verify one observed status against the approved operation.
        from datetime import timedelta

        import schemathesis
        from schemathesis.core.failures import FailureGroup
        from schemathesis.specs.openapi.checks import status_code_conformance

        responses = {str(code): {"description": "approved"} for code in expected}
        route = path.partition("?")[0]
        spec = {
            "openapi": "3.1.0",
            "info": {"title": "Approved", "version": "1"},
            "paths": {route: {method.lower(): {"responses": responses}}},
        }
        case = schemathesis.openapi.from_dict(spec)[route][method].Case()
        observation = httpx.Response(
            status,
            request=httpx.Request(method, "http://127.0.0.1" + path),
            content=b"",
        )
        observation.elapsed = timedelta(0)
        try:
            case.validate_response(observation, checks=[status_code_conformance])
        except FailureGroup:
            return False
        return True

    async def login(self, base, declaration, values):
        fields = declaration["body_template"]
        body = {
            fields["account_field"]: values["account_input"],
            fields["pass_field"]: values["pass_input"],
        }
        form = declaration["content_type"] == "form"
        content = (urlencode(body) if form else canonical(body)).encode()
        headers = {
            "Content-Type": "application/x-www-form-urlencoded"
            if form
            else "application/json"
        }
        try:
            return await private_exchange(
                "POST",
                base + declaration["endpoint_path"],
                headers,
                10,
                content=content,
                limit=65536,
                declaration=declaration,
            )
        except (TimeoutError, httpx.TimeoutException):
            raise Problem("LOGIN_EXCHANGE_TIMEOUT", 504, "登录换取超时") from None
        except Exception:
            raise Problem("LOGIN_EXCHANGE_FAILED", 502, "登录换取失败") from None

    async def target(self, base, case, path, auth, key):
        endpoint(base, True)
        headers = {}
        if auth:
            kind = auth["type"]
            name = {"bearer": "Authorization", "cookie": "Cookie"}.get(
                kind, auth["header_name"]
            )
            headers[name] = "Bearer " + key if kind == "bearer" else key
        policy = case.get("blackbox_policy") or {}
        try:
            return await private_exchange(
                case["method"],
                base + path,
                headers,
                policy.get("timeout_sec", 10),
                limit=policy.get("max_response_bytes", 2000000),
            )
        except (
            httpx.ConnectError,
            httpx.ReadError,
            httpx.RemoteProtocolError,
            httpx.TimeoutException,
        ) as exc:
            if (
                isinstance(exc.__cause__, ssl.SSLError)
                or "CERTIFICATE" in str(exc).upper()
            ):
                raise Problem("TLS_ERROR") from None
            raise ConnectionError() from None
