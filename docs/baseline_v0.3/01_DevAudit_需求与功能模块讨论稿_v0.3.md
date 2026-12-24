# DevAudit｜需求与功能模块讨论稿 v0.3

> **状态**：讨论稿 v0.3（已吸收独立核查 18 项问题与四轮用户决策；v0.2 原稿保留于 `./archive_v0.2/`；**未立项、未建仓、未派工、未编码、未读写现有项目**）  
> **对齐规范**：`ADR-069` / `ADR-070` / `ADR-071` / `ADR-072`  
> **说明**：文中示例（如 `demo-report-app`、`REQ-003`、`src/api/report.py`）均为虚构案例，不代表现有项目事实。

---

## 一、产品简介（清晰区分首版 M1a 与全量 C 路线）

### 1.1 M1a 首版对外简介
> **DevAudit** 是面向开发者的本地软件项目审查与验收工作台。首版（M1a）聚焦核对需求文档、Python/FastAPI 源码或 OpenAPI 契约，经用户自带模型 API（或纯规则模式）生成可人工核准的接口用例，在安全边界内实跑取证，汇总已核验的代码/文档位置与脱敏执行记录，并给出四档单项结论与四档项目交付建议。没有源码时仅报告契约与运行证据；未执行或无法核验版本的一律明示范围限制。目标项目分层检查、Code RAG/GraphRAG、浏览器 E2E 与历史记忆安排在后续里程碑。

### 1.2 全量 C 业务目标与服务人群
1. **看清“凭什么通过”**：每条结论锚定版本与构建快照、需求编号、已核验证据位置或脱敏执行记录；
2. **区分问题性质与严重度**：明确区分 `doc_missing / impl_defect / test_insufficient / rule_violation / contract_mismatch / unverified`，附五级严重度与独立 `is_blocking` 属性；
3. **双层四档、严禁综合总分**：单项四档结论（`pass / fail_confirmed / insufficient_evidence / needs_human_review`）与项目级四档交付建议（`READY_TO_SHIP / CONDITIONAL / BLOCKED / UNDETERMINED`）分别计算，绝不使用综合健康分掩盖高危缺陷；
4. **安全可外发**：输入项与降级矩阵清晰、绝不绑定开发方模型 Key、支持单批隐私脱敏预览与严格离线模式。

**服务人群**：第一阶段为个人 AI 应用开发者/项目负责人（兼顾实战验收与 AI 工程体系学习）；后期扩展至独立开发者、小型研发/测试团队及使用 AI 编程助手的团队。

---

## 二、角色与权限

| 角色 | 说明 | 核心权限 |
| --- | --- | --- |
| **项目管理员 / 审查发起人**（本地单机默认唯一角色） | 管理项目、输入源、模型配置、发起审查、确认隐私外发与实跑计划、提交复核/豁免 | 全部读写权限（须持有本地一次性启动口令换取的会话 Cookie 或 `X-DevAudit-Token`） |
| **复核人**（后期团队模式，可选） | 查看报告、提交人工复核意见与豁免理由 | 只读结果 + 追加复核记录（不可改凭证、不可突破项目安全策略） |
| **只读访客**（后期报告分享，可选） | 浏览已脱敏导出的 HTML / Markdown 验收报告 | 仅查看报告摘要与脱敏证据 |

---

## 三、系统功能模块及功能范围（对齐 ADR-071 · 26 条二级功能精确映射）

> **AC 分期精确统计（共 26 条）**：**M1a 15 条**（`AC-01`~`AC-06`、`AC-09`、`AC-10`、`AC-15`~`AC-17`、`AC-19`、`AC-20`、`AC-23`、`AC-25`）、**M1b 6 条**（`AC-07`、`AC-08`、`AC-11`、`AC-21`、`AC-24`、`AC-26`）、**M2 2 条**（`AC-13`、`AC-14`）、**M3 2 条**（`AC-12`、`AC-22`）、**M3/M4 跨期 1 条**（`AC-18`）。  
> **工程质量门禁说明**：DevAudit 自身后端的 `.importlinter` 分层守护为 M1a-S1 工程门禁（`ENG-01`），不混入用户功能 `AC-12`。  
> 详细验收条款见 [11_DevAudit_AC验收标准清单_v0.3.md](./11_DevAudit_AC验收标准清单_v0.3.md)，操作定义见 [06_DevAudit_API契约与数据模型草案_v0.3.md](./06_DevAudit_API契约与数据模型草案_v0.3.md)。

| 功能编号 | 一级功能模块 | 二级功能（编号与名称） | 主要使用者 | 适用期 | 操作引用 | 验收引用 |
| --- | --- | --- | --- | --- | --- | --- |
| **R01** | **项目与输入源管理** | `R01.01` 项目与版本基线管理 | 管理员 | **M1a** | `OP-01`~`OP-03` | `AC-01` |
| | | `R01.02` 三模式输入源、严格离线开关与项目阻塞策略配置 | 管理员 | **M1a** | `OP-02`, `OP-04` | `AC-02` |
| | | `R01.03` 运行时 OpenAPI / 服务连通性被动探测 | 管理员 | **M1a** | `OP-05`, `OP-06` | `AC-03` |
| | | `R01.04` 多角色凭证、路径样本变量与脱敏排除配置（登录脚本放 M4） | 管理员 | **M1a** | `OP-04`, `OP-07` | `AC-04` |
| **R02** | **模型与本地 Agent 接入（BYOM / BYOA）** | `R02.01` 模型 API 配置（OpenAI 兼容含 Gemini API / 纯本地 Ollama） | 管理员 | **M1a** | `OP-08`~`OP-11` | `AC-05` |
| | | `R02.02` 一键连通性与结构化 JSON 自检 + 纯规则模式 | 管理员 | **M1a** | `OP-13` | `AC-06` |
| | | `R02.03` 本地 CLI / HTTP·MCP Agent 接入（白名单防 RCE） | 管理员 | **M1b** | `OP-09`, `OP-12`, `OP-13` | `AC-07` |
| | | `R02.04` 按节点模型路由配置 | 管理员 | **M1b** / M2 | `OP-14` | `AC-08` |
| **R03** | **静态审查与规则核对** | `R03.01` FastAPI AST 路由、参数与显式依赖盘点 | 系统自动 | **M1a** | `OP-15` | `AC-09` |
| | | `R03.02` 有效 OpenAPI 契约与需求/文档规范对账 | 系统自动 | **M1a** | `OP-15`, `OP-21` | `AC-10` |
| | | `R03.03` 手工 Markdown 接口文档 vs OpenAPI/源码差异比对 | 系统自动 | **M1b** | `OP-15`, `OP-21` | `AC-11` |
| | | `R03.04` 目标项目后端分层与依赖规范检查（`import-linter`） | 系统自动 | **M3** | `OP-15`, `OP-21` | `AC-12` |
| **R04** | **知识索引与关系图谱** | `R04.01` 代码分块与需求↔代码语义检索（Code RAG） | 系统自动 | **M2** | `OP-15` | `AC-13` |
| | | `R04.02` 跨层关系图谱构建与断链定位（轻量 GraphRAG） | 管理员/复核人 | **M2** | `OP-31` | `AC-14` |
| **R05** | **工作流编排与人工复核** | `R05.01` 审查批次发起、输入/实验快照、单批隐私预览确认（D2）与取消 | 管理员 | **M1a** | `OP-15`~`OP-20` | `AC-15` |
| | | `R05.02` `WAITING_HUMAN` 人工卡点：计划修订绑定、先预检后单事务恢复 | 管理员 | **M1a** | `OP-24`~`OP-26` | `AC-16` |
| | | `R05.03` 证据详情（D1）与人工复核/豁免（不改原事实，豁免≠通过） | 管理员/复核人 | **M1a** | `OP-22`, `OP-23` | `AC-17` |
| | | `R05.04` 多 Agent 交叉验证（M3）与项目豁免记忆（M4） | 系统自动/管理员 | **M3 / M4** | `OP-15`, `OP-23` | `AC-18` |
| **R06** | **动态测试生成与执行** | `R06.01` AI/规则生成可编辑 YAML 用例集（含响应体断言与覆盖追溯） | 系统自动/管理员 | **M1a** | `OP-24`, `OP-25` | `AC-19` |
| | | `R06.02` 异步 `httpx` 安全执行器（崩溃 `UNKNOWN_OUTCOME` + 401 分类熔断）+ 导出只读 `pytest` 套件 | 系统自动/管理员 | **M1a** | `OP-26`, `OP-27` | `AC-20` |
| | | `R06.03` `Schemathesis` OpenAPI 只读边界/Fuzzing 崩溃检测 | 系统自动 | **M1b** | `OP-26` | `AC-21` |
| | | `R06.04` `Playwright` 登录与核心页面流程 E2E 验收 | 系统自动 | **M3** | `OP-26` | `AC-22` |
| **R07** | **验收报告与回归对比** | `R07.01` 独立计数报告、四档交付建议与脱敏 HTML/Markdown 导出 | 管理员/访客 | **M1a** | `OP-28`, `OP-29` | `AC-23` |
| | | `R07.02` 历史批次回归对比（区分已修复与本次未测） | 管理员/复核人 | **M1b** | `OP-30` | `AC-24` |
| **R08** | **平台评估与靶场基准** | `R08.01` 微型靶场 `demo-report-app` 与非循环多维 CLI 评分（S1 `E0-static` / S2 `E0+E1`） | 管理员/学习者 | **M1a** | `OP-32`, `OP-33` | `AC-25` |
| | | `R08.02` Web 评估中心 UI 与 `E0→E4` 消融对比视图 | 管理员/学习者 | **M1b** | `OP-32`, `OP-33` | `AC-26` |

---

## 四、核心业务流程与统一状态机

### 4.1 统一批次状态机（全文档唯一口径）
`DRAFT` → `READY` → `STATIC_SCANNING` →（外部 AI 且未取消：`WAITING_PRIVACY`）→ `AI_ANALYZING`（`disabled` 时跳过）→ `WAITING_HUMAN`（`static_only` 时跳过）→ `DYNAMIC_TESTING` → `REPORT_GENERATING` → `REPORT_READY`；任意活动态可转 `CANCELLED` 或 `FAILED`。

> **注**：新增瞬态 `REPORT_GENERATING` 确保报告完全落盘可读后才置 `REPORT_READY`（解决 A1）。纯静态完成同样终态为 `REPORT_READY`（`execution_scope="static_only"`）。

```mermaid
flowchart TD
    A["R01 项目/离线/阻塞配置 + R02 模型/纯规则"] --> B["OP-15 创建批次并冻结输入/构建/实验快照 → STATIC_SCANNING"]
    B --> C{"启用外部 AI?"}
    C -->|是| P["WAITING_PRIVACY：D2 查看脱敏待发内容与接收方（单批 payload_digest 绑定）"]
    P -->|OP-17 退回纯规则| RULE["纯规则候选计划"]
    P -->|OP-17 单批同意| AI["AI_ANALYZING：AI 候选建议 + EvidenceGuard(三维度) + 用例生成"]
    C -->|否: disabled 或已确认纯本地回环模型| AI
    AI --> M{"mode == static_only?"}
    M -->|是| GEN["REPORT_GENERATING → REPORT_READY"]
    M -->|否| H["WAITING_HUMAN（纯 interrupt 节点，无副作用）"]
    H -->|OP-26 static_only_report（跳过动态预检）| GEN
    H -->|OP-26 run_dynamic（先预检→单事务切换）| DYN["DYNAMIC_TESTING：逐用例 DISPATCHING→终态 + 401分类熔断"]
    DYN --> GEN
    GEN --> REV["D1 人工复核/豁免（递增 report_revision，不改原事实）& 脱敏导出"]
```

---

## 五、Verdict Engine 裁决体系与四档项目交付建议

### 5.1 单项四档验收结论 + 严重程度 + 阻塞属性
- **单项四档结论（`Verdict`）**：`pass`（通过）｜ `fail_confirmed`（确认不通过）｜ `insufficient_evidence`（证据不足）｜ `needs_human_review`（待人工复核）。
- **AI 权限封顶铁律**：AI/本地 Agent 仅可产出**候选建议**（候选问题、候选分类、候选严重度、证据引用、分析依据与修复建议），**严禁 AI 单独直接裁决为 `pass` 或 `fail_confirmed`**；最终结论仅由 `Verdict Engine` 依据确定性规则、有效运行态证据或人工裁决生成。
- **证据证明范围原则（禁止跨层扩大）**：
  - AST 发现显式依赖 → 仅证明静态代码存在声明，不证明运行态权限逻辑一定正确；
  - UI 隐藏按钮 → 仅证明前端视觉隐藏，不证明后端鉴权；
  - OpenAPI 声明 `403` → 仅证明契约文档已写，不证明实现正确；
  - 动态实跑 `403` → 仅证明该角色在该样本下被拒，不证明文档齐全或其他路径安全。
- **五级严重程度与独立 `is_blocking`**：
  - `Severity`：`Critical | High | Medium | Low | Info`；
  - 默认规则：`Critical / High` 默认 `is_blocking = true`；`Medium / Low / Info` 默认 `is_blocking = false`；
  - 项目级极简自定义覆盖（不建复杂规则引擎）：仅允许配置 `blocking_min_severity`（默认 `High`）与 `blocking_category_overrides`（按类别开关阻塞）；
  - 人工豁免（`approve_exception`）保留原始 `verdict / severity / is_blocking`，仅在项目交付建议计算中解除 P1 红灯阻塞，**绝不洗白为 `pass`**。
- **自定义预期隔离**：在 P5 修改用例期望偏离原需求标准时，记录 `original_expected / custom_expected / override_reason / overridden_at / overridden_by / linked_req_version`；该用例通过记 `PASSED_CUSTOM`，**既不能把原需求升为 `pass`，也不能把已有充分证据确认的 `fail_confirmed` 降级为 `needs_human_review`**。

### 5.2 项目级四档交付建议（互斥优先级决策表 + 异常默认兜底）
> 按 **P1 → P2 → P3 → P4** 顺序严格短路匹配；**P4 必须显式满足全部正向条件，任何未归类/异常状态一律兜底落入 `UNDETERMINED`（暂无法判断）**，绝不自动落入 `可交付`。

| 优先级 | 交付建议 (`DeliveryRecommendation`) | 显式触发条件 |
| --- | --- | --- |
| **P1** | **`暂不建议交付` (`BLOCKED`)** | 存在 **≥ 1 条** `verdict == fail_confirmed` **且** `is_blocking == true` **且** 未被人工 `approve_exception` 或 `mark_false_positive` 的发现项。 |
| **P2** | **`暂无法判断` (`UNDETERMINED`)** | 不满足 P1，且满足任一条件：<br>① `build_consistency == mismatch_detected` 或 `contract_consistency == mismatch_detected`；<br>② 存在 **≥ 1 条** `is_blocking == true` 条目仍处于 `insufficient_evidence` 或 `needs_human_review`（含崩溃 `UNKNOWN_OUTCOME`、缺需求基准、关键角色未测或关键人工复核未完成）；<br>③ 批次核心阶段失败或未产出完整结论集；<br>④ 项目显式开启“强构建核验”且 `build_consistency != verified_match`。 |
| **P3** | **`有条件交付` (`CONDITIONAL`)** | 不满足 P1、P2，且满足任一条件：<br>① 存在 ≥ 1 条已被人工 `approve_exception` 豁免的阻塞级 `fail_confirmed`；<br>② 存在 ≥ 1 条非阻塞（`is_blocking == false`）的 `fail_confirmed / needs_human_review / insufficient_evidence`；<br>③ 存在非阻塞范围未测项（默认跳过写接口、`static_only` 未跑动态）；<br>④ 任意审查模式下 `build_consistency` 为 `user_declared_only / unverifiable`（或 `contract_consistency == unverifiable` 无冲突）。 |
| **P4** | **`可交付` (`READY_TO_SHIP`)** | **必须显式同时满足全部正向条件**：① 不满足 P1/P2/P3；② 0 条未豁免 `fail_confirmed`、0 条豁免保留项、0 条未决 `needs_human_review / insufficient_evidence`；③ 全部计划检查点均已执行且为 `pass`（非 `PASSED_CUSTOM` 替代）；④ `build_consistency == verified_match` 且 `contract_consistency == verified_match`（且为含动态验证的非 `static_only` 批次）。 |
| **兜底** | **`暂无法判断` (`UNDETERMINED`)** | 上述条件均未明确命中或出现未知状态枚举时，强制兜底 `UNDETERMINED` 并附异常原因。 |

### 5.3 报告独立计数单位（C4）
报告必须严格分开展示四个独立计数，避免混算：`需求数`（如 1 条 `REQ-003`）、`检查项数`（契约/历史测试/运行行为等）、`发现数`（1 需求可产生多条发现）、`用例数`（按执行状态分类统计）。

---

## 六、变更记录

- **2026-12-24（v0.3）**：合并独立核查 18 项问题与四轮用户决策——① 补 M1a 首版对外简介与全量路线分界（C1）；② 锁定 26 条 AC 精确分期（M1a 15 条，剥离自身分层至 `ENG-01`）；③ 状态机增 `REPORT_GENERATING`（A1）；④ 建立 AI 权限封顶、证据证明范围原则、五级严重度 + 独立 `is_blocking`、自定义预期防降级与四档项目交付建议（显式 P4 白名单 + 兜底 `UNDETERMINED`）；⑤ 统一登录换 Token 归属 M4，新增独立计数规范。
- **2026-12-24（v0.2）**：历史版归档于 `./archive_v0.2/`。
