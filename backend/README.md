# DevAudit M1a S2 本地开发

此目录按 `v0.3-M1a-frozen` 提供 OP-01 至 OP-11、OP-13、OP-15 至 OP-29 和 OP-32 CLI 回归。请在仓库的 `backend` 目录以可编辑模式安装，迁移脚本和教学数据随工作树读取。验证环境为 Windows、Python 3.13。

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
devaudit eval --suite demo-report-app --experiment E0
devaudit eval --suite demo-report-app --experiment E1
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

用新键提交无体的 `POST /api/v1/projects/{project_id}/batches`。查询 `GET /api/v1/batches/{batch_id}` 及其 `/events`、`/findings` 子资源。复核保留原始发现，按修订生成新快照。静态模式不访问目标。动态目标仅支持回环地址，须显式探测或人工批准后才会访问。

静态规则读取教学样本所示的六列需求、五列历史记录及布尔型契约规则。需求中的 `access`、`contract`、`history`、`write` 选择核对范围，`future` 单列。缺少结构化基准时保留阻塞缺证。仅评估器在预测后加载 `golden.json`。E0-static 对 AI 合规率、动态正向率和完整安全专项返回 `null`。退出码 0 表示达到静态退出线，1 表示未达线，2 表示配置或参数错误。回归结果只覆盖内置样本。

## S1 历史验证记录

| 命令 | 完整脱敏输出 |
| --- | --- |
| lint-imports | [分层规则](evidence/01-eng01.txt) |
| alembic upgrade head 与核验脚本 | [空库迁移、约束及逐连接外键](evidence/02-alembic.txt) |
| pytest -v | [用例结果与依赖警告](evidence/03-pytest.txt) |
| devaudit eval | [静态评估 JSONL 与退出码](evidence/04-eval.txt) |

## S2 运行与恢复

业务库仍用 Alembic 001_frozen，无新增业务迁移。对指定数据库重复执行 alembic upgrade head 是幂等的。LangGraph 首次运行时在同目录创建独立的 <数据库文件名>.checkpoints.sqlite，保存批次游标。每个业务库使用一个服务进程。重启会先收敛取消和已登记的在途尝试，再依据已批准集合恢复未派发用例。S1 等待中的计划在首次恢复时重算完整摘要并提升修订，旧隐私门仅在输入哈希一致时恢复预览。

默认连续两次非预期 401 熔断该认证角色，启动参数 --unauthorized-threshold 可调整。请求仅使用冻结角色的会话引用。丢失时，按 OP-07 在原批次或模型绑定补填。尚未核准的请求使用原键原体重试，已核准的待发请求由恢复器续跑。未知写必须按 attempt_id 单独核对。

### 接口调用示例

路径均相对于 /api/v1。请求须使用本机认证，写入 OP-15、17、20、23、25、26 使用独立 Idempotency-Key。以下版本和引用均为示例，实际提交应从相应 GET 响应读取。

| 步骤 | 请求 | 体或结果 |
| --- | --- | --- |
| 模型探针 | POST /ai-profiles/{id}/self-check | {"strict_offline":true}。可另传 project_id 加严离线限制 |
| D2 预览 | GET /batches/{id}/privacy-preview?include_payload=true&page=1 | 加 download=true 获得完整 JSON。payload_digest 绑定按顺序排列的请求信封，body 按排序键的 UTF-8 紧凑 JSON 发送 |
| D2 决定 | POST /batches/{id}/privacy-consent | {"expected_version":2,"decision":"allow_once","payload_digest":"<预览摘要>"} 或将 decision 改为 fallback_deterministic |
| P5 计划 | GET /batches/{id}/test-cases | 返回批次版本、计划修订、摘要、只读导出资格和 cases |
| P5 保存 | PUT /batches/{id}/test-cases | {"expected_plan_revision":1,"confirm_readonly_export":true,"cases":[{"case_id":"c1","selected":true,"path_params":{},"custom_expected":null,"override_reason":null}]}。示例假设只有一条，实际须提交全量 |
| P5 导出 | GET /batches/{id}/test-cases/export | ZIP 内 manifest.json 列出所需环境变量。独立环境安装 pytest 和 httpx，按清单设置变量后运行 pytest |
| 核准 | POST /batches/{id}/resume | {"expected_version":4,"action":"run_dynamic","expected_plan_revision":2,"plan_digest":"<当期摘要>"}。选写还需 confirm_mutating=true |
| 静态分流 | POST /batches/{id}/resume | 在另一批次提交 {"expected_version":2,"action":"static_only_report"} |
| 报告 | GET /batches/{id}/report | 读取最新快照，按原始发现计数，按复核后有效结论给建议 |
| 历史导出 | GET /batches/{id}/report/export?format=md&report_revision=1 | 也可用 html，响应头 X-Report-Revision 对应实际修订 |

真实 BYOM 在模型配置中选择 openai_compatible、gemini 或 ollama。OpenAI 兼容根地址可含 /v1，Gemini 根地址可含 /v1beta，Ollama 使用本机 /api/chat。云端仅支持 HTTPS，必须绑定独立会话引用。严格离线须为显式声明不转发的回环模型。声明由操作者保证，服务端验证实际连接地址，无法独立证明回环进程的内部行为。AI 只提供候选，规则决定可执行集合。当前规则产生路径样本和空请求模板，响应体仅保留类型、长度和摘要。

### S2 脱敏验证记录

- [依赖一致性与分层](evidence/s2-01-eng01.txt)
- [空库迁移、重复升级、外键与完整性](evidence/s2-02-migration.txt)
- [全量 pytest](evidence/s2-03-pytest.txt)
- [E0-static](evidence/s2-04-E0-static.txt)、[E0](evidence/s2-04-E0.txt)、[E1](evidence/s2-04-E1.txt)

动态回归各跑三轮，每轮 11 个只读请求，使用随机回环端口和临时合成角色。E1 由本机 OpenAI 兼容 Mock 根据实际请求中的符号生成一条非阻塞待核候选，按额外发现单列。独立测试注入不存在的文件、偏离符号区间的行号及与契约冲突的断言。靶场故意让普通用户导出返回 200，因此每轮一个原始断言失败代表命中 CP-02。未验证真实供应商、真实凭证、第三方服务或前端集成。
