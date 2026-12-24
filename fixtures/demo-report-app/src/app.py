"""In-memory teaching data. Run from the fixture root on 127.0.0.1 only."""
from fastapi import FastAPI,Request
from fastapi.responses import JSONResponse
from .api import audit,report,system,notice,admin_stats

app=FastAPI()

@app.middleware("http")
async def local_policy(request:Request,call_next):
    if request.url.path=="/admin/audit-logs" and request.headers.get("x-demo-role")!="admin":
        return JSONResponse({"detail":"admin only"},403)
    return await call_next(request)

app.include_router(system.router)
app.include_router(report.router,prefix="/reports")
app.include_router(audit.router,prefix="/admin")
app.include_router(admin_stats.router,prefix="/admin")
app.include_router(notice.router,prefix="/public")
