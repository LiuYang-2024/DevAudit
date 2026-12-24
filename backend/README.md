# DevAudit M1a S1 本地开发

此目录按 `v0.3-M1a-frozen` 提供 OP-01 至 OP-11、OP-15、OP-18 至 OP-23 和 E0-static。请在仓库的 `backend` 目录以可编辑模式安装，迁移脚本和教学数据随工作树读取。验证环境为 Windows、Python 3.13。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
$env:PATH = "$PWD\.venv\Scripts;$env:PATH"
$env:PYTHONUTF8 = "1"
lint-imports --no-cache
alembic upgrade head
python tools/verify_schema.py devaudit.db
pytest -v
devaudit eval --suite demo-report-app --experiment E0-static
devaudit serve --root ../fixtures/demo-report-app --database data/devaudit.db --port 8765
```

服务打印一次性兑换链接。仅在本机打开，勿复制到日志。CLI 客户端可在启动前通过环境变量 `DEVAUDIT_TOKEN` 配置随机密件，发请求时使用同值的 `X-DevAudit-Token` 头，不能同时使用会话 Cookie。服务及评估各自初始化数据库。独立执行 Alembic 时默认检查 `devaudit.db`，可用 `DEVAUDIT_DB_URL` 指定另一 SQLite URL。选择当前账户独占的目录保存数据库。

在上面的授权根下，用 `POST /api/v1/projects` 创建静态项目，附带唯一 `Idempotency-Key` 和以下 JSON。

```json
{
  "name": "教学报表",
  "mode": "static_only",
  "version_ref": "v1",
  "source_dir": "./src",
  "requirements_path": "./docs/requirements.md",
  "contract_rules_path": "./docs/contract_rules.yaml",
  "openapi_ref": "./openapi.yaml",
  "test_records_path": "./tests/test_report.md"
}
```

用新键提交无体的 `POST /api/v1/projects/{project_id}/batches`。查询 `GET /api/v1/batches/{batch_id}` 及其 `/events`、`/findings` 子资源。复核保留原始发现，按修订生成新快照。只有显式探测会请求授权回环目标。S1 的人工与隐私等待态可以查看及取消，不会派发请求。未知写恢复与核对测试使用已登记的本地模拟尝试。

静态规则读取教学样本所示的六列需求、五列历史记录及布尔型契约规则。需求中的 `access`、`contract`、`history`、`write` 选择核对范围，`future` 单列。缺少结构化基准时保留阻塞缺证。仅评估器在预测后加载 `golden.json`。E0-static 对 AI 合规率、动态正向率和完整安全专项返回 `null`。退出码 0 表示达到静态退出线，1 表示未达线，2 表示配置或参数错误。回归结果只覆盖内置样本。

## 开发验证记录

| 命令 | 完整脱敏输出 |
| --- | --- |
| lint-imports | [分层规则](evidence/01-eng01.txt) |
| alembic upgrade head 与核验脚本 | [空库迁移、约束及逐连接外键](evidence/02-alembic.txt) |
| pytest -v | [用例结果与依赖警告](evidence/03-pytest.txt) |
| devaudit eval | [静态评估 JSONL 与退出码](evidence/04-eval.txt) |

保留 FastAPI 遥测模块和 Starlette 测试客户端的两条弃用告警。S2 外部模型、动态执行和后续前端集成未在本次验证范围内。
