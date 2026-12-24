# DevAudit｜AC 验收标准清单（`AC-01` ~ `AC-26` + `ENG-01`）v0.3

> **状态**：讨论稿 v0.3（响应独立核查 B1 与 `ADR-071` 全链路追溯要求；**M1a 15 条 AC + 1 条工程门禁 `ENG-01` 完整定义 6 要素，M1b–M4 共 11 条 AC 保留阶段验收目标与边界**）

---

## 一、AC 分期精确汇总（共 26 条业务 AC + 1 条工程门禁）

- **M1a 业务 AC（15 条）**：`AC-01`、`AC-02`、`AC-03`、`AC-04`、`AC-05`、`AC-06`、`AC-09`、`AC-10`、`AC-15`、`AC-16`、`AC-17`、`AC-19`、`AC-20`、`AC-23`、`AC-25`
- **M1a 工程门禁（1 条）**：`ENG-01`（DevAudit 自身后端 `.importlinter` 分层守护，区别于 M3 目标项目分层 `AC-12`）
- **M1b（6 条）**：`AC-07`、`AC-08`、`AC-11`、`AC-21`、`AC-24`、`AC-26`
- **M2（2 条）**：`AC-13`、`AC-14`
- **M3（2 条）**：`AC-12`、`AC-22`
- **M3/M4 跨期（1 条）**：`AC-18`

---

## 二、M1a 完整验收标准（15 条业务 AC + `ENG-01`）

| 编号 | 对应功能 / 阶段 | 前置条件 | 动作与接口 | 可观察期望结果 | 禁止发生的副作用 | 必留证据 |
| --- | --- | --- | --- | --- | --- | --- |
| **`ENG-01`** | 自身分层门禁<br>(`M1a-S1`) | DevAudit 后端代码仓就绪 | 运行 `lint-imports` | 全部契约通过（`api → application → domain`，`api` 禁直连 `infrastructure.db`） | 不得以忽略规则绕过违规 | `lint-imports` 退出码 `0` 及日志 |
| **`AC-01`** | `R01.01` 项目与基线<br>(`M1a-S1/S3`) | 服务已启动且持有有效本地会话 Cookie / Token | 依次调用 `OP-02 / OP-01 / OP-03` 创建、列表、查看项目；无 Token 访问 `OP-01` | 有凭证可正常建/查项目，列表仅展示四档计数与项目交付建议；无本地凭证返回 `401 LOCAL_AUTH_REQUIRED` | 不计算综合健康分；不同项目数据不串库；明文启动口令不落持久日志 | API 响应快照 + SQLite 记录 + 日志扫描零口令 |
| **`AC-02`** | `R01.02` 输入/离线/阻塞配置<br>(`M1a-S1/S3`) | 项目已创建 | `OP-02 / OP-04` 分别提交：`source_dir` 指向 `~/.ssh`、`strict_offline=true` 配云端模型、合法白盒/黑盒/纯静态配置及 `blocking_policy` | 敏感目录返 `400 UNSAFE_PATH_OR_SSRF_BLOCKED`；离线冲突返 `400 STRICT_OFFLINE_CONFLICT` 及修正建议；合法配置返回缺失选填项与降级能力提示 | 绝不读取系统敏感目录；绝不静默降级偷偷联网；修改配置不改变已存在批次快照 | 拦截响应 + 合法配置响应 + 历史批次快照对比 |
| **`AC-03`** | `R01.03` 运行态与 OpenAPI 探测<br>(`M1a-S1/S2`) | 已配置 `base_url` 或 `openapi_ref` | 调用 `OP-05 / OP-06` 探测正常回环服务、`169.254.169.254`、302 跳转地址与 `strict_offline` 下的远程 URL | 正常回环服务返回接口数、耗时与可选构建信息；云元数据/违规跳转返 `400 UNSAFE_PATH_OR_SSRF_BLOCKED`；`strict_offline` 拒远程 URL | 禁止自动跟随重定向至未校验目标；不发起写操作 | 探测返回摘要 + 拦截日志 |
| **`AC-04`** | `R01.04` 多角色凭证、样本与脱敏<br>(`M1a-S1/S2`) | 已创建项目 | `OP-07` 写入合成标记会话凭证，`OP-04` 保存 `sample_vars` 与 `exclude_globs` | 仅返回 `secret_ref` 与打码摘要；模型凭证与目标凭证独立隔离；样本变量按精确参数名绑定 | 任何表、日志、SSE、导出包中合成凭证标记出现次数必须为 `0` | 脱敏全文检索报告（`0` 命中）+ DB 检查 |
| **`AC-05`** | `R02.01` 模型 API 接入<br>(`M1a-S2/S3`) | 本地认证有效 | `OP-08 ~ OP-11` 增删改查 Gemini API 兼容配置与纯本地 Ollama 配置 | 首次打开列表为空（零内置开发者 Key）；纯本地模型需显式勾选 `declared_strict_local` 方可在 `strict_offline` 下使用；删除后同步清理内存凭证 | 绝不预填/回显明文 API Key；不把本地云代理误认纯本地 | 配置接口响应 + 删除后内存校验 |
| **`AC-06`** | `R02.02` 自检与纯规则模式<br>(`M1a-S2/S3`) | 已建正常 API、非法 JSON 模拟端及 `disabled` 配置 | 调用 `OP-13` 自检；切 `disabled` 发起审查 | 正常端返回延迟 + JSON 校验通过 + 能力标签；非法 JSON 端明确标自检失败；`disabled` 模式下零外部模型调用且独立产出静态/动态报告 | 自检失败不得静默吞错或伪造通过 | 自检返回记录 + 离线抓包/计数零调用 |
| **`AC-09`** | `R03.01` FastAPI AST 盘点<br>(`M1a-S1`) | 目标白盒 FastAPI 源码就绪（含显式依赖、嵌套依赖与全局中间件路由） | `OP-15` 触发 `STATIC_SCANNING` | 准确提取路径、方法、参数与源码行区间；全局中间件路由因无显式装饰器标 `needs_human_review`，绝不误判 `fail_confirmed`；AST 发现显式依赖仅证明静态声明存在（不跨层宣称运行正确） | 不修改目标源码目录任何文件 | AST 扫描清单 + 目标目录只读哈希不变 |
| **`AC-10`** | `R03.02` 有效契约与需求对账<br>(`M1a-S1`) | 提供 `requirements.md`、`openapi.yaml`、`contract_rules.yaml` | `OP-15 / OP-21` 执行静态对账 | 正确合并 OpenAPI 3.1 顶层 `security` 继承与操作级响应；依据 `contract_rules.yaml` 抓出 `CP-01` 文档缺项；无业务规范时标 `insufficient_evidence` | 缺项目文档规范时不武断判 `fail_confirmed`；不由文档薄弱直接推导实现缺陷 | `findings` 清单与有效契约快照 |
| **`AC-15`** | `R05.01` 批次快照、单批隐私与取消<br>(`M1a-S2/S3`) | 项目配置外部 API 模型 | `OP-15` 建批 → 停 `WAITING_PRIVACY` → `OP-16` 查看脱敏载荷 → `OP-17` 同意或改载荷重检；另测 `OP-20` 取消与 `OP-19` SSE 重连 | 冻结输入/构建/实验快照；D2 展示真实脱敏待发内容、接收方与模型；载荷/接收方变化时旧 `payload_digest` 返 `409`；缺模型 Key 返 `409 SECRET_REAUTH_REQUIRED`；取消停止新派发；SSE 重连只重放不重跑 | 同意前外部模型接收请求数为 `0`；授权不跨项目/跨批次复用；SSE 不触发重跑 | `privacy_consents` + `experiment_snapshot_json` + 请求计数 |
| **`AC-16`** | `R05.02` `WAITING_HUMAN` 计划绑定与恢复<br>(`M1a-S2/S3`) | 批次处于 `WAITING_HUMAN` | ① 双标签页甲调 `OP-25` 改用例，乙按旧 `plan_revision` 调 `OP-26`；② 模拟内存凭证丢失调 `OP-26` → 补填后重试；③ 同批次选 `static_only_report`；④ 重放同一 `Idempotency-Key` | ① 返回 `409 PLAN_MODIFIED` 且不执行；② 首次返 `409 SECRET_REAUTH_REQUIRED`、状态保持 `WAITING_HUMAN` 且出站 `0` 次，补填后仅启动 `1` 次；③ 不弹目标凭证框，报告落盘可读后才置 `REPORT_READY`；④ 重放返回首次结果不重复执行 | 预检失败严禁修改批次状态；项目禁用项优先于单次确认 | 状态转换日志 + `approval_records` + 模拟目标调用计数 |
| **`AC-17`** | `R05.03` 证据详情与人工复核/豁免<br>(`M1a-S1/S3`) | 批次存在 `fail_confirmed` 与 `needs_human_review` 条目 | `OP-22` 查详情；`OP-23` 分别提交空理由（应拒）与完整理由的 `approve_exception` / `mark_false_positive` | D1 展示三维 `EvidenceGuard` 与 `evidence_scope`；空理由返 `400`；有效提交追加 `human_reviews`、递增 `report_revision`、重算交付建议（豁免解除 P1 阻塞落入 `CONDITIONAL`） | **严禁覆盖原 `findings` 扫描事实**；**豁免绝不洗白为 `pass`** | `findings` 原记录 + `human_reviews` + 报告修订前后对比 |
| **`AC-19`** | `R06.01` 用例生成与自定义预期隔离<br>(`M1a-S2/S3`) | 批次生成候选 YAML 用例 | `OP-24` 查看含 `{report_id}` 与写接口的用例；`OP-25` 修改某越权用例预期使其跑过 | 写接口默认 `selected=false`；缺参用例标 `missing`；改预期保存完整 6 追溯字段；跑过记 `PASSED_CUSTOM`，**既不把原需求升为 `pass`，也不把已确认 `fail_confirmed` 降级为 `needs_human_review`** | AI 不得直接输出 `pass`/`fail_confirmed`；自定义预期不改写原需求标准 | `test_cases` 覆盖字段 + `Verdict Engine` 裁决记录 |
| **`AC-20`** | `R06.02` 安全执行、崩溃恢复、401 分类与导出<br>(`M1a-S2`) | 模拟目标服务支持 200-内嵌业务错、预期 401、非预期 401、写接口崩溃 | ① 测 200 返回业务错；② 跑 2 条匿名预期 401；③ 跑认证角色连续 2 次非预期 401；④ 写接口在 `DISPATCHING` 时强杀进程重启；⑤ 调 `OP-27` 导出 | ① 响应体断言捕获为失败；② 匿名预期 401 记 `PASSED` 不熔断；③ 仅熔断故障认证角色，其他角色照常跑；④ 重启后残留 `DISPATCHING` 转 `UNKNOWN_OUTCOME` 且写接口总调用 `=1`（禁自动重发）；⑤ 导出包仅含批准只读用例与环境变量占位符 | 写接口无二次确认硬拦截；崩溃后绝不静默重发写请求；导出包无真实凭证/隐式写授权 | `execution_attempts` 表 + 模拟服务端调用计数 + 导出 zip 内容核查 |
| **`AC-23`** | `R07.01` 独立计数报告、四档交付与脱敏导出<br>(`M1a-S4`) | 完成多场景批次（含冲突版本、豁免、未测项、完整一致） | 调用 `OP-28 / OP-29` 生成并导出 HTML/MD 报告；CLI 跑 `devaudit scan --non-interactive` | 严格分开展示需求/检查项/发现/用例四计数；准确输出四档交付建议（未知状态兜底 `UNDETERMINED`）、双一致性状态、实际执行范围与 `report_revision`；CLI 退出码严格符合 `0/1/2/3` | 报告无综合总分；非 `verified_match` 构建不把实跑直接归因至代码行号；脱敏零泄露 | 导出 HTML/MD 文件 + 决策表全分支单测 + CLI 退出码记录 |
| **`AC-25`** | `R08.01` 靶场非循环评分与 `E0/E1` 对照<br>(`M1a-S1/S2`) | `demo-report-app` 就绪 | S1 跑 `E0-static`；S2 跑完整 `E0` 与 `E1`；另跑人工可手算评分单测（3 个定位检查点结论全对但 1 定位错） | 手算单测输出结论 `3/3`、定位 `2/3`、`E0` AI 合规率 `N/A`；S2 闭环捕获 `CP-01/02/03`，正常 4 项 `FPR=0` 且正向通过率 `4/4`，`CP-10` 范围外误判 `0`，`SEC-01` 全过 | 杜绝定位准确率循环恒为 100%；同检查点矛盾输出不得择优算对 | `eval_runs` JSON + `E0-static/E0/E1` 对比报告 |

---

## 三、M1b – M4 阶段验收目标与边界骨架（11 条 AC，细节待对应期专业设计冻结）

| 编号 | 对应功能 | 阶段 | 阶段验收目标与核心边界（不提前实现） |
| --- | --- | --- | --- |
| **`AC-07`** | `R02.03` 本地 CLI/HTTP·MCP Agent | **M1b** | `OP-12` 正确检测本机 `gemini` CLI 与 `~/.devaudit/cli_allowlist.yaml`；Web 禁止直接写入任意命令行；严格离线模式下自动阻断 CLI/代理通道 |
| **`AC-08`** | `R02.04` 按节点模型路由 | **M1b/M2** | `OP-14` 支持按 `embedding/alignment/test_gen/cross_verify` 独立指定配置；D2 隐私确认一次性覆盖该批次全部外部接收方 |
| **`AC-11`** | `R03.03` 手工 MD 接口文档比对 | **M1b** | 静态捕获 `CP-04`（`docs/api.md` 的 `createdAt` vs 代码/OpenAPI `created_at`），准确指向双向证据 |
| **`AC-21`** | `R06.03` `Schemathesis` 只读 Fuzzing | **M1b** | 捕获 `CP-09`（`page=0/-1` 触发 500 崩溃）；单测与运行日志证明写操作接口 100% 被过滤不触发 |
| **`AC-24`** | `R07.02` 历史批次回归对比 | **M1b** | `OP-30` 准确分类新增/已修复/回归/证据补齐，并明确区分 `已修复（新批次验证通过）` 与 `本次未测` |
| **`AC-26`** | `R08.02` Web 评估中心 UI | **M1b** | P8 展示历史 `eval_runs` 多维非循环指标与 `E0→E1b`（后续扩至 `E4`）消融对照 |
| **`AC-13`** | `R04.01` Code RAG | **M2** | 在 `demo-report-app` 上运行 `E2`，对比 `E1b` 量化跨文件静态定位与召回增益；支持独立开关回退 |
| **`AC-14`** | `R04.02` 轻量 GraphRAG | **M2** | `OP-31` 返回 `SQLite + NetworkX` 关系图与断链高亮；`E3` 量化对比纯 RAG 的误报抑制与断链定位效果 |
| **`AC-12`** | `R03.04` 目标项目分层检查 | **M3** | 使用 `import-linter` 扫描目标项目并捕获 `CP-05`（`NORM-01`），精确定位违规 import 行 |
| **`AC-22`** | `R06.04` Playwright E2E | **M3** | 可选依赖组安装后执行登录与核心页面主流程验收，捕获联调登录失败并留存脱敏截图/日志证据 |
| **`AC-18`** | `R05.04` 多 Agent 交叉验证 & Agent Memory | **M3 / M4** | **M3 子项**：多节点交叉验证受 AI 权限封顶约束并用 `E4` 评估性价比；**M4 子项**：仅经人工批准的豁免/误报规则写入 `memory_rules`，支持随时停用防记忆污染 |

---

## 四、变更记录

- **2026-12-24（v0.3）**：新建独立验收标准文档，完整补齐全部 15 条 M1a AC + `ENG-01` 工程门禁及 11 条 M1b–M4 骨架，闭合独立核查 B1 与 `ADR-071` 追溯缺口。
