import asyncio
import os
import json
import re
import secrets
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, Request
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from starlette.concurrency import run_in_threadpool

from devaudit.application.base import SafeErrors
from devaudit.application.schema import (
    Cancel,
    Check,
    Compare,
    Config,
    Consent,
    Download,
    Evaluation,
    Exchange,
    RuleAction,
    Filter,
    GraphQuery,
    History,
    Page,
    Preview,
    Probe,
    Profile,
    Resume,
    Review,
    Routing,
    SavePlan,
    Secret,
)
from devaudit.domain.safety import Problem, canonical, require

from .attachments import attachment

PREFIX = "/api/v1"
DIST = Path(
    os.getenv(
        "DEVAUDIT_FRONTEND_DIST",
        Path(__file__).resolve().parents[4] / "frontend" / "dist",
    )
)
ROUTES = {
    36: ("GET", "/projects/{project_id}/memory-rules"),
    37: ("POST", "/projects/{project_id}/memory-rules/{rule_id}"),
    38: ("POST", "/projects/{project_id}/login-exchange"),
    12: ("GET", "/ai-profiles/detect-local"),
    14: ("PUT", "/ai-routing"),
    30: ("GET", "/projects/{project_id}/compare"),
    31: ("GET", "/batches/{batch_id}/graph"),
    32: ("POST", "/eval/runs"),
    33: ("GET", "/eval/runs"),
    34: ("GET", "/projects/{project_id}/batches"),
    1: ("GET", "/projects"),
    2: ("POST", "/projects"),
    3: ("GET", "/projects/{project_id}"),
    4: ("PUT", "/projects/{project_id}/inputs"),
    5: ("POST", "/projects/{project_id}/probe-openapi"),
    6: ("POST", "/projects/{project_id}/probe-runtime"),
    7: ("POST", "/secrets/session"),
    8: ("GET", "/ai-profiles"),
    9: ("POST", "/ai-profiles"),
    10: ("PATCH", "/ai-profiles/{id}"),
    11: ("DELETE", "/ai-profiles/{id}"),
    13: ("POST", "/ai-profiles/{id}/self-check"),
    16: ("GET", "/batches/{batch_id}/privacy-preview"),
    17: ("POST", "/batches/{batch_id}/privacy-consent"),
    24: ("GET", "/batches/{batch_id}/test-cases"),
    25: ("PUT", "/batches/{batch_id}/test-cases"),
    26: ("POST", "/batches/{batch_id}/resume"),
    27: ("GET", "/batches/{batch_id}/test-cases/export"),
    28: ("GET", "/batches/{batch_id}/report"),
    29: ("GET", "/batches/{batch_id}/report/export"),
    15: ("POST", "/projects/{project_id}/batches"),
    18: ("GET", "/batches/{batch_id}"),
    19: ("GET", "/batches/{batch_id}/events"),
    20: ("POST", "/batches/{batch_id}/cancel"),
    21: ("GET", "/batches/{batch_id}/findings"),
    22: ("GET", "/findings/{finding_id}"),
    23: ("POST", "/findings/{finding_id}/review"),
    35: ("GET", "/batches/{batch_id}/e2e-artifacts/{artifact_id}"),
}
BODY = {
    37: RuleAction,
    38: Exchange,
    14: Routing,
    32: Evaluation,
    2: Config,
    4: Config,
    5: Probe,
    7: Secret,
    9: Profile,
    10: dict,
    13: Check,
    17: Consent,
    25: SavePlan,
    26: Resume,
    20: Cancel,
    23: Review,
}
ID = re.compile(r"[A-Za-z0-9_-]{1,160}")
AUTH = ("LOCAL_AUTH_REQUIRED", 401, "请重新认证")
ORIGIN = ("ORIGIN_DENIED", 403, "来源未授权")
MISSING = {"code": "NOT_FOUND", "message": "资源不可见"}


def same(left, right):
    return bool(
        left and right and secrets.compare_digest(left.encode(), right.encode())
    )


class Gate:
    def __init__(self, port, token, code):
        self.hosts = {f"{name}:{port}" for name in ["127.0.0.1", "localhost", "[::1]"]}
        self.token = token
        self.code = code
        self.session = None
        self.lock = Lock()

    def authenticate(self, r):
        h = r.headers
        host = h.get("host", "").lower()
        require(host in self.hosts and len(h.getlist("host")) == 1, *ORIGIN)
        if r.method == "GET" and r.url.path == "/" and "code" in r.query_params:
            with self.lock:
                require(same(r.query_params["code"], self.code), *AUTH)
                self.code = None
                self.session = secrets.token_urlsafe(32)
                r.app.state.service.cleaner.remember(self.session)
                response = RedirectResponse("/", 303)
                response.set_cookie(
                    "devaudit_session", self.session, httponly=True, samesite="strict"
                )
                return response
        cookie = r.cookies.get("devaudit_session")
        if "x-devaudit-token" in h:
            require(
                not cookie
                and len(h.getlist("x-devaudit-token")) == 1
                and same(h["x-devaudit-token"], self.token),
                *AUTH,
            )
            require(
                "origin" not in h or h.getlist("origin") == ["http://" + host], *ORIGIN
            )
        else:
            require(same(cookie, self.session), *AUTH)
            if r.method != "GET":
                require(h.getlist("origin") == ["http://" + host], *ORIGIN)


def unique(pairs):
    require(len(dict(pairs)) == len(pairs))
    return dict(pairs)


def input_for(op, raw, request):
    if op not in BODY:
        require(not raw)
        return None
    if not raw and op == 5:
        return Probe()
    require(
        raw
        and request.headers.get("content-type", "").split(";")[0].lower()
        == "application/json"
    )
    value = json.loads(raw.decode(), object_pairs_hook=unique)
    require(isinstance(value, dict))
    inspect = value.copy()
    if op == 7:
        inspect.pop("value", None)
    if op == 38:
        inspect.pop("login_ref", None)
    if op not in (2, 4):
        require(request.app.state.service.cleaner.clean(inspect) == inspect)
    return value if op == 10 else BODY[op].model_validate(value)


def parse_query(op, r):
    params = unique(r.query_params.multi_items())
    if op == 31:
        if "only_broken" in params:
            require(params["only_broken"] in ("true", "false"))
            params["only_broken"] = params["only_broken"] == "true"
        return GraphQuery.model_validate(params)
    if op in (1, 8, 21, 16, 29, 30, 33, 34, 36):
        if op == 16:
            for flag in ("include_payload", "download"):
                if flag in params:
                    require(params[flag] in ("true", "false"))
                    params[flag] = params[flag] == "true"
        if op == 29:
            if "report_revision" in params:
                require(re.fullmatch("[0-9]{1,12}", params["report_revision"]))
                params["report_revision"] = int(params["report_revision"])
            return Download.model_validate(params)
        for key in (
            ("page", "page_size", "base_revision", "target_revision")
            if op == 30
            else ("page", "page_size")
        ):
            if key in params:
                require(re.fullmatch("[0-9]{1,12}", params[key]))
                params[key] = int(params[key])
        return (
            Filter
            if op == 1
            else Preview
            if op == 16
            else Compare
            if op == 30
            else History
            if op == 33
            else Page
        ).model_validate(params)
    require(not params)


def perform(s, op, rid, key, data, query, rule_id=None):
    if op == 36:
        return s.rules(rid, query)
    if op == 37:
        return s.manage(rid, rule_id, key, data)
    if op == 38:
        return s.login(rid, key, data)
    if op == 12:
        return s.transport.detect()
    if op == 14:
        return s.route(data)
    if op == 32:
        return s.evaluate_web(data, key)
    if op in {30, 31, 33, 34, 1, 3, 8, 16, 18, 21, 22, 24, 27, 28, 29}:
        return s.read(op, rid, query)
    if op in {2, 4}:
        return s.save(data.model_dump(), key, rid)
    if op in {5, 6}:
        return s.probe(rid, data.source if op == 5 else "runtime_service")
    if op == 7:
        return s.secret(data)
    if op in {9, 10}:
        return s.save_profile(
            data.model_dump(exclude_unset=True) if op == 9 else data, key, rid
        )
    if op == 11:
        return s.delete_profile(rid)
    if op == 13:
        return s.self_check(rid, data)
    if op in (17, 25, 26):
        return s.gate(rid, key, op, data)
    if op == 15:
        return s.start(rid, key)
    if op == 20:
        return s.cancel(rid, key, data)
    if op == 23:
        return s.review(rid, key, data)
    raise Problem()


async def stream(s, rid, last):
    require(last is None or re.fullmatch("[0-9]{1,20}", last))
    initial = await run_in_threadpool(s.events, rid, int(last) if last else None)

    async def generate():
        events, finished = initial
        cursor = None if last is None else int(last)
        ticks = 0
        while True:
            for cursor, kind, body in events:
                yield f"id: {cursor}\nevent: {kind}\ndata: {canonical(s.cleaner.clean(body))}\n\n"
            if finished:
                break
            ticks += 1
            if ticks % 40 == 0:
                yield ": heartbeat\n\n"
            await asyncio.sleep(0.25)
            events, finished = await run_in_threadpool(s.events, rid, cursor)

    return StreamingResponse(
        generate(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )


def endpoint(op):
    async def handle(request: Request):
        s = request.app.state.service
        for pv in request.path_params.values():
            require(bool(pv) and ID.fullmatch(pv))
        rid = next(iter(request.path_params.values()), None)
        key = request.headers.get("idempotency-key")
        if op >= 36 and "origin" in request.headers:
            require(
                request.headers.getlist("origin")
                == ["http://" + request.headers["host"].lower()],
                *ORIGIN,
            )
        if op in (2, 9, 15, 17, 20, 23, 25, 26, 32, 37, 38):
            require(
                len(request.headers.getlist("idempotency-key")) == 1
                and key
                and ID.fullmatch(key)
                and s.cleaner.clean(key) == key
            )
        query = parse_query(op, request)
        raw = bytearray()
        async for chunk in request.stream():
            require(len(raw) + len(chunk) <= 262144)
            raw.extend(chunk)
        data = input_for(op, raw, request)
        if op == 19:
            return await stream(s, rid, request.headers.get("last-event-id"))
        if op == 35:
            bid = request.path_params["batch_id"]
            aid = request.path_params["artifact_id"]
            png = await run_in_threadpool(s.read_e2e_artifact, bid, aid)
            return Response(
                content=png,
                media_type="image/png",
                headers={
                    "Content-Disposition": f'inline; filename="{aid}.png"',
                    "Content-Security-Policy": "default-src 'none'; sandbox",
                },
            )
        result = await run_in_threadpool(
            perform, s, op, rid, key, data, query, request.path_params.get("rule_id")
        )
        if op in (27, 29) or op == 16 and query.download:
            return attachment(op, rid, s.cleaner.clean(result), query, s.cleaner)
        return JSONResponse(
            result if op in (7, 38) else s.cleaner.clean(result),
            status_code={
                2: 201,
                9: 201,
                15: 202,
                17: 202,
                26: 202,
                20: 202,
                32: 202,
            }.get(op, 200),
        )

    return handle


def create_api(service, port, token, code, lifespan=None):
    service.management_port = port
    gate = Gate(port, token, code)
    service.cleaner.remember(token, code)
    app = FastAPI(
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
        redirect_slashes=False,
        lifespan=lifespan,
    )
    app.state.service = service

    @app.middleware("http")
    async def local(request: Request, call_next):
        try:
            with SafeErrors():
                response = gate.authenticate(request) or await call_next(request)
            if response.status_code in (404, 405):
                response = JSONResponse(MISSING, 404)
        except Problem as exc:
            response = JSONResponse(service.cleaner.clean(exc.body), exc.status)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    for op, (method, path) in ROUTES.items():
        app.add_api_route(
            PREFIX + path, endpoint(op), methods=[method], name=f"OP-{op:02}"
        )

    @app.get("/{path:path}")
    async def navigation(path: str, request: Request):
        if path.split("/")[0] == "api":
            return JSONResponse(MISSING, 404)
        if re.fullmatch(r"assets/[\w.-]+\.(?:css|js|woff2?|svg|png)", path):
            file = DIST / path
        elif (
            "text/html" in request.headers.get("accept", "")
            and path.split("/")[0] != "assets"
            and "\\" not in path
            and ".." not in path.split("/")
            and ("." not in path.split("/")[-1] or path == "index.html")
        ):
            file = DIST / "index.html"
        else:
            return JSONResponse(MISSING, 404)
        if not file.is_file() or not file.resolve().is_relative_to(DIST.resolve()):
            return JSONResponse(MISSING, 404)
        return FileResponse(file)

    return app
