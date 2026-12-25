# DevAudit｜AI 软件项目审查与验收平台

> **Project ID**：`PROJ-003`  
> **当前阶段**：M1a（16/16）与 M1b（8/8）均已正式验收通过，当前进入 **M2 阶段**（Code RAG + 轻量 GraphRAG · `AC-13` / `AC-14`）。

## 简介

**DevAudit** 是面向开发者的本地软件项目审查与验收工作台（Web 平台 + CLI 内核）。  
首版（**M1a**）聚焦核对需求文档、Python/FastAPI 源码或 OpenAPI 契约，经用户自带模型 API（或纯确定性规则模式）生成可人工核准的接口用例，在安全边界内实跑取证，输出已核验的代码/文档位置、脱敏执行记录、四档单项结论与四档项目交付建议。

## 在 Windows PowerShell 中启动

在仓库根目录运行下方整段命令。需要 Python 3.11+、Node.js 与 npm，本次自检使用 Python 3.13.11、Node.js 26.15.0。首次安装需要软件包源。前端产物位于 `frontend/dist`，服务从当前工作树读取，无需单独启动前端进程或访问 CDN。

```powershell
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
Set-Location backend
python -m venv .venv
if ($LASTEXITCODE) { throw 'venv' }
$env:PATH = "$PWD\.venv\Scripts;$env:PATH"
python -m pip install -e .
if ($LASTEXITCODE) { throw 'pip' }
New-Item -ItemType Directory -Force data | Out-Null
$env:DEVAUDIT_DB_URL = 'sqlite:///data/devaudit.db'
alembic upgrade head
if ($LASTEXITCODE) { throw 'migration' }
python tools/verify_schema.py data/devaudit.db
if ($LASTEXITCODE) { throw 'schema' }
Push-Location ../frontend
try {
  npm.cmd ci
  if ($LASTEXITCODE) { throw 'npm ci' }
  npm.cmd run build
  if ($LASTEXITCODE) { throw 'build' }
  npm.cmd run scan
  if ($LASTEXITCODE) { throw 'assets' }
} finally { Pop-Location }
$root = (Resolve-Path ../fixtures/demo-report-app).Path
devaudit serve --root $root --database data/devaudit.db --port 8765
```

仅在本机浏览器打开终端显示的一次性链接。成功兑换后服务以 303 跳回 `/`，写入 HttpOnly、SameSite=Strict Cookie。请勿记录或分享启动链接。服务只绑定 `127.0.0.1`，同库只允许一个写进程。下文命令均在上面的 `backend` 终端执行，**先按 Ctrl+C 停止服务**。重新打开终端时需恢复虚拟环境 PATH、PYTHONUTF8 及授权根变量。

## 非交互扫描

已有项目可用 `devaudit scan --root $root --project-id <项目ID> --non-interactive`。也可使用 YAML 每次新建一个项目，默认取当前目录的 `devaudit.project.yaml`，授权根默认为该文件所在目录。下例复制教学样本到独立目录，避免修改原样本。

```powershell
$demo = Join-Path "$PWD\data" ("demo-" + [guid]::NewGuid().ToString('N'))
Copy-Item -LiteralPath $root -Destination $demo -Recurse
@'
project:
  name: demo-report-app
  mode: whitebox
  version_ref: v1
  environment: local
  strict_offline: true
inputs:
  source_dir: ./src
  requirements_path: ./docs/requirements.md
  openapi_ref: ./openapi.yaml
  contract_rules_path: ./docs/contract_rules.yaml
  test_records_path: ./tests/test_report.md
runtime:
  base_url: http://127.0.0.1:8000
  sample_vars: {report_id: rpt-demo-001}
ai_provider: {mode: disabled}
'@ | Set-Content -Encoding utf8 "$demo\devaudit.project.yaml"
$result = devaudit scan --project "$demo\devaudit.project.yaml" --non-interactive --on-gate static-only
$exit = $LASTEXITCODE
$result
$exit
$batch = ($result | ConvertFrom-Json).batch_id
```

此示例不会请求 8000 端口。教学项目有已知阻塞缺陷，预期返回 1。输出包括项目与批次 ID、门禁决定、实际执行范围、报告修订、双一致性和四种独立计数。要在工作台查看此示例，使用 `devaudit serve --root $demo`。

| scan 退出码 | 含义 |
|---|---|
| 0 | READY_TO_SHIP 或 CONDITIONAL |
| 1 | BLOCKED |
| 2 | UNDETERMINED，或默认 `--on-gate fail` 遇 WAITING_PRIVACY / WAITING_HUMAN 时保留待办 |
| 3 | 配置冲突、违反严格离线、同库占用或运行错误 |

`--non-interactive --on-gate static-only` 仅在 D2 选择 `fallback_deterministic`，在 P5 选择 `static_only_report`，最终按报告返回。CLI 不代为同意外发或核准实跑。每个项目只允许一个活动批次。需要继续处理待办时，用相同的授权根与数据库启动服务。严格离线时可禁用模型并在人工批准后实跑回环目标，`static_only` 项目始终不访问目标。

YAML 也支持 [Config 字段](docs/m1a/API接口文档.md) 平铺。分组模式的 `ai_provider.profile_ref` 填同一工作区的模型配置 ID。目标凭证用 `secret_ref: env:变量名` 引用，运行时逐个传入 `--allow-env 变量名` 授权。密件只在当前进程内有效。远程契约须先在工作台显式探测，再按项目 ID 扫描。当前目标和契约探测仅支持回环地址。

## 清理本地批次

先用 `--dry-run` 查看范围。下方首条检查上例批次，第二条实际执行温和清理，第三条按时间预览。默认数据库均为 `data/devaudit.db`，可传 `--database` 覆盖。

```powershell
devaudit purge --root $demo --batch $batch --dry-run
devaudit purge --root $demo --batch $batch
devaudit purge --root $demo --older-than-days 30 --dry-run
```

`--batch` 和 `--older-than-days` 必选其一。按完成时间选取早于指定天数的终态批次。活动批次和仍有未知写结果的批次跳过。每次未知写都须线下核实，再在发现详情按对应 attempt_id 提交 `resolve_unknown_outcome`，普通豁免无效。清理移除详细证据、预览、事件、报文、临时索引、批次回执及独立检查点，保留审批、结论、复核、各修订摘要和已独立导出的文件。若中断，按相同条件重跑可从 pending 继续。此操作不保证物理擦除。

## 回归与自检

```powershell
devaudit eval --suite demo-report-app --experiment E0-static
devaudit eval --suite demo-report-app --experiment E0
devaudit eval --suite demo-report-app --experiment E1
lint-imports --no-cache
pytest -v
Push-Location ../frontend
try {
  npx.cmd tsc --noEmit
  npm.cmd run build
  npm.cmd run scan
  npm.cmd test
} finally { Pop-Location }
```

后端联调测试需要先构建前端。评估使用隔离的教学样本与合成角色，E0-static 只做静态核对，E0 和 E1 会启动临时回环靶场，E1 另启本机模型模拟端点。评估退出码 0、1、2 分别表示达标、未达线、配置或参数错误。动态评估预期命中普通用户导出权限缺陷。实际服务联调使用打包前端、真实 HTTP 与教学应用，[脱敏日志](backend/evidence/) 以 `s4-` 开头。

## 文档导航

- 项目当前状态：[PROJECT_STATUS.md](./PROJECT_STATUS.md)
- 文档总索引与版本清单：[docs/README.md](./docs/README.md)
- 需求与架构冻结前基线（v0.3）：[docs/baseline_v0.3/00_README_文档索引与讨论进度.md](./docs/baseline_v0.3/00_README_文档索引与讨论进度.md)
- 已锁定 Stitch 视觉基线参考：[docs/design/prototype_stitch/](./docs/design/prototype_stitch/)

## 安全声明

本仓库为公开仓库，**严禁提交任何真实 API Key、测试账号 Token、`.env`、本地 SQLite 数据库或私密项目资料**。
