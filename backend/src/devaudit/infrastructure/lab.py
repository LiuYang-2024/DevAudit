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


@contextmanager
def lab(root, *, teaching_pages=False):
    with demo(root) as target:
        target.app.state.teaching_pages = teaching_pages
        target.app.state.pages = []
        mock = FastAPI()
        state = SimpleNamespace(
            pages=target.app.state.pages,
            keys=target.keys,
            requests=target.requests,
            model_calls=[],
            embedding_calls=[],
            authenticated=[],
            reply={"candidates": []},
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
            reply = state.reply
            if reply is None:
                # Exercise a non-empty citation selected from the actual packet, never the gold file.
                fragments = json.loads(packet["messages"][0]["content"])["fragments"]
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
            if "contents" in packet:
                return {"candidates": [{"content": {"parts": [{"text": content}]}}]}
            if "format" in packet:
                return {"message": {"content": content}}
            return {"choices": [{"message": {"content": content}}]}

        with loopback(target.app) as state.url, loopback(mock) as state.model_url:
            yield state
