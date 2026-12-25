"""Isolated E4 teaching frontend routes outside src/ to preserve E0-E3 dataset_version."""

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

LOGIN_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <title>教学报表系统 · 登录</title>
  <style>
    body { font-family: sans-serif; margin: 40px; background: #f8fafc; color: #0f172a; }
    main { max-width: 360px; margin: 0 auto; padding: 24px; background: #fff; border: 1px solid #cbd5e1; border-radius: 8px; }
    label { display: block; margin-top: 12px; font-size: 14px; }
    input { width: 100%; padding: 8px; margin-top: 4px; box-sizing: border-box; }
    button { margin-top: 16px; width: 100%; padding: 10px; background: #2563eb; color: #fff; border: 0; border-radius: 6px; cursor: pointer; }
    #login-error { margin-top: 12px; color: #dc2626; font-size: 13px; min-height: 18px; }
  </style>
</head>
<body>
  <main>
    <h1>登录</h1>
    <form id="login-form" novalidate>
      <label for="login-user">账号</label>
      <input id="login-user" name="username" type="text" autocomplete="off" />
      <label for="login-pass">密码</label>
      <input id="login-pass" name="secret_input" type="password" data-sensitive="true" autocomplete="off" />
      <button id="login-submit" type="submit">登录</button>
    </form>
    <div id="login-error" role="alert"></div>
  </main>
  <script>
    document.getElementById("login-form").addEventListener("submit", async function (e) {
      e.preventDefault();
      const user = document.getElementById("login-user").value;
      const err = document.getElementById("login-error");
      err.textContent = "";
      try {
        const res = await fetch("/ui/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ account: user })
        });
        if (!res.ok) {
          console.error("Login failed with status " + res.status);
          err.textContent = "登录失败：会话服务不可用 (" + res.status + ")";
          return;
        }
        window.location.assign("/ui/reports");
      } catch (_ex) {
        console.error("Login request failed");
        err.textContent = "登录失败：网络异常";
      }
    });
  </script>
</body>
</html>
"""

REPORTS_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <title>教学报表系统 · 报表列表</title>
  <style>
    body { font-family: sans-serif; margin: 40px; background: #f8fafc; color: #0f172a; }
    table { border-collapse: collapse; width: 100%; max-width: 640px; background: #fff; }
    th, td { border: 1px solid #cbd5e1; padding: 8px 12px; text-align: left; }
  </style>
</head>
<body>
  <main>
    <h1>报表列表</h1>
    <table>
      <thead><tr><th>编号</th><th>标题</th></tr></thead>
      <tbody><tr><td>rpt-demo-001</td><td>合成示例报表</td></tr></tbody>
    </table>
  </main>
</body>
</html>
"""


def create_ui_app(roles_provider):
    ui = FastAPI()
    ui.state.requests = []

    @ui.middleware("http")
    async def loopback_only(request: Request, call_next):
        if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
            return JSONResponse({}, 403)
        ui.state.requests.append((request.method, request.url.path))
        return await call_next(request)

    @ui.get("/ui/login", response_class=HTMLResponse)
    async def login_page():
        return HTMLResponse(LOGIN_HTML, status_code=200)

    @ui.post("/ui/login")
    async def login_submit():
        return JSONResponse({"detail": "session backend unavailable"}, status_code=500)

    @ui.get("/ui/reports", response_class=HTMLResponse)
    async def reports_page(request: Request):
        roles = roles_provider() or {}
        if request.headers.get("authorization") not in roles:
            return HTMLResponse("<h1>401 未登录</h1>", status_code=401)
        return HTMLResponse(REPORTS_HTML, status_code=200)

    return ui
