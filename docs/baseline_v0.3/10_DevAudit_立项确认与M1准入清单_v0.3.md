# DevAudit｜立项确认与 M1 准入清单 v0.3

> **状态**：**立项前最终确认基线 v0.3**（已吸收独立核查 18 项问题与全部四轮用户决策；v0.2 原稿保留于 `./archive_v0.2/`；**尚未立项、尚未创建代码仓库、尚未派工、尚未编码**）  
> **日期**：2026-12-24

---

## 一、已全部锁定的项目基线（00–11 文档汇总）

| 维度 | 锁定基线（v0.3） |
| --- | --- |
| **定位与范围** | **DevAudit**（独立本地软件项目审查与验收 Web 平台 + CLI 内核）；100% 保留全量选项 C 能力，按 **方案 1（M1a[S1~S4] / M1b → M2 → M3 → M4）** 推进 |
| **技术栈（保持不变）** | 后端 `Python + FastAPI + LangGraph（留 ADR-072 退出路径）+ SQLite/Alembic + 异步 httpx / pytest 导出`；前端 `React + Vite + TypeScript + Tailwind CSS`（本地打包，FastAPI 单入口托管） |
| **视觉基线（保持不变）** | 已锁定 **Stitch 极简亮白原型**（P1 + V2 双栏 P4/D1 Design Tokens），P2/P3/P5 编码前补低保真布局与五态映射评审 |
| **裁决与交付建议** | **AI 权限封顶**（仅提候选建议，绝不直出 `pass`/`fail_confirmed`）；独立 `Verdict Engine` + 三维确定性 `EvidenceGuard`（`path_valid / symbol_aligned / evidence_support`，零 LLM 裁判）+ 证据证明范围不跨层原则；五级 `Severity` + 独立 `is_blocking`；单项四档结论 + **项目级四档交付建议（`BLOCKED / UNDETERMINED / CONDITIONAL / READY_TO_SHIP`，P4 显式正向白名单，未归类兜底 `UNDETERMINED`，无综合分）**；自定义预期完整追溯且不洗白/不降级原需求 |
| **隐私、离线与版本** | BYOM/BYOA 零内置开发方 Key；M1a 仅做**单批隐私授权**（`payload_digest` 绑定 + D2 可查看脱敏待发内容）；拆分 `static_only` 与 `strict_offline`（明确 5 类通信规则与组合矩阵）；版本快照拆为 **`build_consistency` 与 `contract_consistency`**（非侵入采集，`git_dirty` 不单独判不一致，非 `verified_match` 禁直接归因代码行号）；新增轻量 `experiment_snapshot_json`（不引入 MLflow） |
| **动态执行与恢复** | 批次冻结输入快照、`OP-25` 递增 `plan_revision/plan_digest`、`OP-26` **先预检后单事务切换**（`static_only_report` 跳过动态预检，报告落盘可读后置 `REPORT_READY`）；逐用例 `execution_attempts` 崩溃转 `UNKNOWN_OUTCOME` 且写操作禁自动重发；**预期 401 与凭证异常 401 彻底分离**；`OP-27` 默认仅导出已批准只读 `pytest` 套件；CLI 非交互退出码 `0/1/2/3` |
| **验收与靶场体系** | 完整定义 `AC-01`~`AC-26`（**M1a 15 条完整规格** + M1b–M4 骨架 + `ENG-01` 自身分层门禁）；`demo-report-app` 非循环多维评分（`CP-01`~`CP-10` + `SEC-01` + 正向 `4/4 pass` 退出线），M1a-S1 跑 `E0-static`、M1a-S2 跑完整 `E0`+`E1`；7 种输入组合能力降级矩阵 |

---

## 二、M1a 内部四阶段开发自检路线（严格遵守正式测试时点）

> **门禁声明**：S1→S4 为开发内部阶段自检与用户验看点；**测试验收 Bot 的正式测试严格延至 M1a 全部前后端功能完成并集成后再统一启动**。

1. **M1a-S1（底座 + 确定性引擎 + `E0-static`）**：四层架构 + `ENG-01` 自身 `.importlinter` + 本地认证/离线守卫 + SQLite/Alembic + FastAPI AST/有效 OpenAPI/契约规范 + `Verdict Engine` + 三维 `EvidenceGuard` + 快照 → 跑通 `E0-static` CLI 评分。
2. **M1a-S2（BYOM API + 双暂停 + 动态执行 + `E0/E1`）**：`OpenAICompatAdapter`（Gemini API/纯本地 Ollama）+ LangGraph 双纯 `interrupt` 节点 + `OP-17/25/26/27` 完整状态机 + 异步 `httpx` 执行器（崩溃 `UNKNOWN_OUTCOME` + 401 分类熔断）+ 导出只读 `pytest` → 跑通完整 `E0` 与 `E1` 对照评测。
3. **M1a-S3（Stitch 前端工作台 + 单入口联调）**：按锁定 Tokens 实现 P1、P2、P3、P4+D1、P5、P6 基础、D2（含脱敏内容预览）、D3（凭证补填），FastAPI 统一托管静态资源并完成 `devaudit serve` 联调冒烟。
4. **M1a-S4（报告 + 安全演练 + 正式测试移交）**：脱敏 HTML/MD 报告、四档交付建议与独立计数、`devaudit scan/purge`、崩溃/401/防越权/合成密钥零泄露自检演练 → 全部收口后移交统一正式测试验收（覆盖全部 15 条 M1a AC）。

---

## 三、规范合规与待验证清单（KISS / YAGNI）

- **ADR-069**：拟分配 `PROJ-003`、独立仓库 `C:\Users\Windows\Desktop\项目\测试平台\devaudit\`（独立 Git、独立 SQLite、独立端口），跨项目优先级须由用户确认。
- **ADR-070**：正式进入 M1a 专业设计阶段时，将 `06`、`07` 拆分为 4 份独立文档（《后端概要设计.md》《后端详细设计.md》《API接口文档.md》《数据库设计.md》）并评审冻结。
- **ADR-071 / ADR-072**：已完成 `R01.01`~`R08.02` → `OP-01`~`OP-33` → `AC-01`~`AC-26` 全链路追溯及 LangGraph 状态分离/退出路径设计。
- **留待编码/实验阶段验证的技术细节**（不提前过度设计）：
  - 本机加密凭证库选型（`keyring` vs 本地加密文件）；
  - 默认超时、取消宽限期与 401 熔断窗口数值微调；
  - M1b 本机安装 `gemini` CLI 后的具体调用参数；
  - M2 轻量向量库二选一（Chroma vs `sqlite-vec`）。

---

## 四、后续正式立项时仅需用户确认的 3 项 C 级决策

1. 确认正式立项为 **`PROJ-003`** 及其相对现有项目（`PROJ-001`、`PROJ-002`）的**跨项目优先级**；
2. 确认独立代码仓路径（拟：`C:\Users\Windows\Desktop\项目\测试平台\devaudit\`）；
3. 授权启动 **M1a 专业设计阶段**（拆分 ADR-070 四份后端独立文档 + 补 P2/P3/P5 前端交互与五态映射 + 编码前测试用例，评审冻结后再进入编码）。
