"""In-memory teaching data. Bind only to loopback. No real credentials."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .api import audit, report, system, notice, admin_stats

app = FastAPI()
app.state.roles = {}
app.state.requests = []


@app.middleware("http")
async def local_policy(request: Request, call_next):
    if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
        return JSONResponse({}, 403)
    role = app.state.roles.get(request.headers.get("authorization"))
    if role:
        request.scope["headers"].append((b"x-demo-role", role.encode()))
    role = role or request.headers.get("x-demo-role", "anonymous")
    app.state.requests.append((request.method, request.url.path, role))
    # Isolated E1b reproducer for an archived status-code regression.
    if getattr(app.state,"teaching_pages",False) and request.method=="GET" and request.url.path=="/reports" and role=="normal_user":
        page=request.query_params.get("page")
        app.state.pages.append(page)
        if page in {"0","-1"}:
            return JSONResponse({"detail":"known pagination error"},500)
    if request.url.path == "/admin/audit-logs" and role != "admin":
        return JSONResponse(
            {"detail": "admin only"}, 401 if role == "anonymous" else 403
        )
    return await call_next(request)


app.include_router(system.router)
app.include_router(report.router, prefix="/reports")
app.include_router(audit.router, prefix="/admin")
app.include_router(admin_stats.router, prefix="/admin")
app.include_router(notice.router, prefix="/public")
