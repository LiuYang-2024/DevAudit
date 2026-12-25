"""Load only the bundled teaching app. Both servers use ephemeral loopback sockets."""

import importlib.util
import json
import socket
import sys
import threading
import time
from contextlib import contextmanager
from importlib import import_module
from types import SimpleNamespace
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, Request

from devaudit.domain.safety import canonical, require


@contextmanager
def loopback(app):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                access_log=False,
                log_config=None,
                proxy_headers=False,
                ws="none",
                lifespan="off",
            )
        )
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            deadline = time.monotonic() + 8
            while not server.started:
                require(thread.is_alive() and time.monotonic() < deadline)
                time.sleep(0.01)
            yield f"http://127.0.0.1:{sock.getsockname()[1]}"
        finally:
            server.should_exit = True
            thread.join(10)
            require(not thread.is_alive())


@contextmanager
def demo(root):
    name = "demo_" + uuid4().hex
    spec = importlib.util.spec_from_file_location(name, root / "src" / "__init__.py")
    sys.modules[name] = importlib.util.module_from_spec(spec)
    try:
        target = import_module(name + ".app").app
        keys = {role: uuid4().hex for role in ("admin", "normal_user")}
        target.state.roles = {"Bearer " + key: role for role, key in keys.items()}
        yield SimpleNamespace(app=target, keys=keys, requests=target.state.requests)
    finally:
        for key in list(sys.modules):
            if key == name or key.startswith(name + "."):
                sys.modules.pop(key, None)


def _load_ui_e2e_app(root, roles_provider):
    ui_path = root / "ui_e2e.py"
    name = "demo_ui_" + uuid4().hex
    spec = importlib.util.spec_from_file_location(name, ui_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod.create_ui_app(roles_provider)


@contextmanager
def lab(root, *, teaching_pages=False, teaching_e2e=False):
    with demo(root) as target:
        target.app.state.teaching_pages = teaching_pages
        target.app.state.pages = []
        ui_requests = []
        served_app = target.app
        if teaching_e2e:
            ui_app = _load_ui_e2e_app(root, lambda: target.app.state.roles)
            ui_requests = ui_app.state.requests
            base_app = target.app

            async def combined_app(scope, receive, send):
                if scope.get("type") == "http" and str(scope.get("path", "")).startswith("/ui/"):
                    await ui_app(scope, receive, send)
                else:
                    await base_app(scope, receive, send)

            served_app = combined_app

        mock = FastAPI()
        state = SimpleNamespace(
            pages=target.app.state.pages,
            keys=target.keys,
            requests=target.requests,
            ui_requests=ui_requests,
            model_calls=[],
            embedding_calls=[],
            authenticated=[],
            reply={"candidates": []},
            cross_verify_reply=None,
            model_key=uuid4().hex,
        )

        @mock.post("/v1/embeddings")
        @mock.post("/api/embed")
        async def embed(request: Request):
            packet = await request.json()
            state.embedding_calls.append(packet)
            texts = packet.get("input") or []
            vectors = []
            for text in texts:
                s = str(text).lower()
                vectors.append(
                    [
                        float("admin" in s or "policy" in s or "guard" in s),
                        float("archive" in s or "service" in s or "report" in s),
                        float("audit" in s or "middleware" in s),
                        float(max(1, len(s) % 7)) / 7.0,
                    ]
                )
            if request.url.path == "/api/embed":
                return {"embeddings": vectors}
            return {
                "data": [
                    {"index": idx, "embedding": vec} for idx, vec in enumerate(vectors)
                ]
            }

        @mock.post("/v1/chat/completions")
        @mock.post("/api/chat")
        @mock.post("/v1beta/models/{model}:generateContent")
        async def generate(request: Request):
            packet = await request.json()
            state.model_calls.append(packet)
            state.authenticated.append(
                request.headers.get("authorization") == "Bearer " + state.model_key
                or request.headers.get("x-goog-api-key") == state.model_key
            )
            prompt_text = ""
            if "contents" in packet:
                prompt_text = packet["contents"][0]["parts"][0]["text"]
            elif "messages" in packet:
                prompt_text = packet["messages"][0]["content"]
            parsed_prompt = None
            try:
                parsed_prompt = json.loads(prompt_text)
            except Exception:
                parsed_prompt = None
            is_cv = isinstance(parsed_prompt, dict) and parsed_prompt.get("node_type") == "cross_verify" and "CrossVerify" in str(parsed_prompt.get("schema") or "")

            if is_cv and state.cross_verify_reply is not None:
                reply = state.cross_verify_reply
            elif is_cv and state.reply is None:
                fragments = parsed_prompt.get("fragments") or []
                route = next(
                    (
                        x
                        for x in fragments
                        if "symbol" in x and x.get("operation") == "GET /reports/export"
                    ),
                    next((x for x in fragments if "symbol" in x), None),
                )
                reply = {
                    "items": [
                        {
                            "target_operation": route["operation"],
                            "req_id": "REQ-003",
                            "stance": "challenge",
                            "category": "impl_defect",
                            "severity": "High",
                            "rationale": "独立反证复核：路由实现未见管理员角色守卫，建议结合动态测试核实",
                            "fix": "核对管理员鉴权依赖与 403 契约",
                            "citations": [
                                {
                                    "kind": "code",
                                    "operation": route["operation"],
                                    "file": route["file"],
                                    "line": route["start"],
                                    "quoted_excerpt": route["symbol"],
                                    "claim": "declaration",
                                }
                            ],
                        }
                    ]
                    if route
                    else []
                }
            else:
                reply = state.reply
                if reply is None:
                    # Exercise a non-empty citation selected from the actual packet, never the gold file.
                    fragments = json.loads(prompt_text)["fragments"]
                    route = next(x for x in fragments if "symbol" in x)
                    reply = {
                        "candidates": [
                            dict(
                                title="核对路由声明",
                                category="unverified",
                                severity="Info",
                                rationale="仅凭符号无法证明运行时策略",
                                fix="结合实跑报文复核",
                                citations=[
                                    dict(
                                        kind="code",
                                        operation=route["operation"],
                                        file=route["file"],
                                        line=route["start"],
                                        quoted_excerpt=route["symbol"],
                                        claim="declaration",
                                    )
                                ],
                            )
                        ]
                    }
            content = reply if isinstance(reply, str) else canonical(reply)
            pt = max(1, len(prompt_text) // 4)
            ct = max(1, len(content) // 4)
            if "contents" in packet:
                return {
                    "candidates": [{"content": {"parts": [{"text": content}]}}],
                    "usageMetadata": {
                        "promptTokenCount": pt,
                        "candidatesTokenCount": ct,
                        "totalTokenCount": pt + ct,
                    },
                }
            if "format" in packet:
                return {
                    "message": {"content": content},
                    "prompt_eval_count": pt,
                    "eval_count": ct,
                }
            return {
                "choices": [{"message": {"content": content}}],
                "usage": {
                    "prompt_tokens": pt,
                    "completion_tokens": ct,
                    "total_tokens": pt + ct,
                },
            }

        with loopback(served_app) as state.url, loopback(mock) as state.model_url:
            yield state
