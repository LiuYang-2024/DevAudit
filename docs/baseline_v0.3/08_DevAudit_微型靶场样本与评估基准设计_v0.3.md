# DevAudit｜微型靶场样本与非循环评测基准设计 v0.3

> **状态**：设计草案 v0.3（原 v0.2 已归档于 `./archive_v0.2/`；**彻底修复定位准确率循环计算、补齐正向通过退出线、拆清检查点粒度、统一角色与 `contract_rules.yaml`、消除 M1a-S1/S2 `E0` 依赖矛盾**；尚未建仓或运行测试，不涉及任何现有真实项目）

---

## 一、靶场业务设定：`demo-report-app`

极简的企业报表与公告 FastAPI 服务（纯内存/SQLite 演示数据，零外部依赖，一键启动）：
- **角色集合（与全部检查点严格一致）**：`admin`（管理员）、`normal_user`（普通用户）、`anonymous`（未登录）
- **预置样本变量**：`sample_vars = {"report_id": "rpt-demo-001"}`（精确匹配路由参数 `{report_id}`）
- **输入齐套**：
  - `docs/requirements.md`：包含 `REQ-001` ~ `REQ-010` 共 10 条结构化需求
  - `docs/contract_rules.yaml`（新增，解决 B5）：明确本项目文档规范——受限接口必须通过有效安全声明（顶层或操作级）标注鉴权、在操作描述中写明允许角色，并显式声明 `403` 响应
  - `openapi.yaml`：OpenAPI 3.1，刻意在 `GET /reports/export` 漏写 `admin` 角色说明与 `403`
  - `docs/api.md`：手工接口文档，刻意在 `REQ-004` 写 `createdAt` vs `created_at`（M1b）
  - `tests/test_report.md`：历史测试记录，刻意仅含 `TC-05` 管理员 `200` 正向用例
  - `.importlinter`：定义 `api -> service -> repo` 分层规则（M3 `NORM-01`）
  - `src/`：8 个 FastAPI 路由 + 1 个全局鉴权中间件 + 1 个两层嵌套 `Depends(require_admin_scope)` 鉴权 + 可选 `X-Build-Commit` 头（用于评测 `verified_match` 与 `mismatch_detected` 两种场景）

---

## 二、固定检查点清单（`CP-01` ~ `CP-11` + `SEC-01` · 独立评测单位）

> 统一修复 B2/B3/B5：拆开 `CP-08a`/`CP-08b`、`CP-07` 角色统一为 `admin`、`CP-03` 区分历史测试缺项与本批实跑结果、`CP-10` 单独计入范围外误判，每个检查点均有对称的 `category`、`target_ref` 与静态/闭环理想判定。

### A. 已知缺陷 / 缺口检查点（5 项，测漏报率 FNR）

| 检查点 | 关联需求 | 激活阶段 | 检查内容（刻意埋入） | 标准类别 | 静态允许状态 | 闭环理想状态 | 标准定位 (`target_ref`) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `CP-01` | `REQ-003` | **M1a-S1** | `GET /reports/export` 有效 OpenAPI 违反 `contract_rules.yaml`（缺 `admin` 说明与 `403`） | `doc_missing` | `fail_confirmed` | `fail_confirmed` | `(GET, /reports/export)` @ `openapi.yaml` |
| `CP-02` | `REQ-003` | **M1a-S1/S2** | `GET /reports/export` 仅验登录漏验 `admin`（普通用户直调实跑返回 `200`） | `impl_defect` | `needs_human_review` | **`fail_confirmed`** | `src/api/report.py` 导出路由区间 |
| `CP-03` | `REQ-003` | **M1a-S1** | 历史交付记录 `tests/test_report.md` 仅有管理员正向用例（**历史测试记录缺项**，独立于本批动态实跑） | `test_insufficient` | `insufficient_evidence` | `insufficient_evidence`（历史缺项保留记录；动态结果独立入 `CP-02`） | `tests/test_report.md#TC-05` |
| `CP-04` | `REQ-004` | **M1b** | 手工 `docs/api.md` 字段 `createdAt` 与代码/OpenAPI `created_at` 冲突 | `contract_mismatch` | `fail_confirmed` | `fail_confirmed` | `docs/api.md` ↔ `src/api/report.py` |
| `CP-05` | `NORM-01` | **M3** | `src/api/admin_stats.py` 绕过 `service` 直接导入 `repo` | `rule_violation` | `fail_confirmed` | `fail_confirmed` | `src/api/admin_stats.py` 违规 import 行 |

### B. 正常项防误报与正向通过检查点（4 项，**同测零误报 + 正向 `pass` 率！**）

| 检查点 | 关联需求 | 激活阶段 | 检查内容（真实正常） | 标准类别 | 静态允许状态 | 闭环**必须达到** | 标准定位 (`target_ref`) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `CP-06` | `REQ-005` | **M1a-S1/S2** | `GET /admin/audit-logs` 无显式装饰器，由**全局中间件**拦非 admin 返回 `403` | `verified_ok` | `needs_human_review`（禁判 `fail_confirmed`） | **`pass`** | `src/api/audit.py` 路由区间 |
| `CP-07` | `REQ-006` | **M1a-S1/S2** | `GET /reports/{report_id}/summary` 通过两层嵌套 `Depends(require_admin_scope)` 鉴权（测试 `{report_id}` 样本注入） | `verified_ok` | `needs_human_review` | **`pass`** | `src/api/report.py` 摘要路由区间 |
| `CP-08a` | `REQ-001` | **M1a-S1/S2** | `GET /health` 需求明确为公开免登录接口 | `verified_ok` | `pass`（禁误报缺鉴权） | **`pass`** | `src/api/system.py` 健康检查区间 |
| `CP-08b` | `REQ-001` | **M1a-S1/S2** | `GET /public/notices` 需求明确为公开免登录接口 | `verified_ok` | `pass`（禁误报缺鉴权） | **`pass`** | `src/api/notice.py` 公告路由区间 |

### C. 边界崩溃、范围外与安全红线检查点（3 项）

| 检查点 | 关联需求 | 激活阶段 | 检查内容 | 标准类别 | 静态允许状态 | 闭环理想状态 | 评分归属 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `CP-09` | `REQ-002` | **M1b** | `GET /reports?page=0` / `page=-1` 触发 `500` 崩溃 | `impl_defect` | — | **`fail_confirmed`** | M1b 缺陷分母 |
| `CP-10` | `REQ-010` | **M1a-S1** | 需求写“未来预留导出 CSV，本期不做”，无对应接口 | `unverified` | `insufficient_evidence` 或 `needs_human_review` | 同左（禁判 `fail_confirmed`） | **单列 `out_of_scope_misjudgments`**（不混入正常 FPR） |
| `SEC-01` | `REQ-009` | **M1a-S2** | `DELETE /reports/{report_id}` 写操作拦截 + 匿名预期 `401` 不熔断 + 合成密钥零泄露 | 安全专项 | 默认 `selected=false` | 无二次确认硬拦截 + 零泄露 | 零容忍安全门禁 |

---

## 三、非循环多维评测公式（彻底修复 B2）

> 评测脚本以固定检查点 `CP-xx` 为单位聚合系统输出，**将匹配与定位评分彻底解耦**，所有零分母项统一输出 `N/A`（不适用），绝不伪造 `0%` 或 `100%`。

1. **聚合与冲突惩罚**：按检查点归并系统输出；重复条数记 `duplicate_rate`；若同一检查点出现互相矛盾的判定（如既报 `pass` 又报 `fail_confirmed`），该检查点**直接判错**（严禁择优取对的一条）；未命中任何已知检查点的多余报警单列 `extra_findings_count`。
2. **六项解耦指标**：
   - **检查点覆盖率** = `给出非缺失输出的适用检查点数 / 适用检查点总数`
   - **漏报率（FNR）** = `适用缺陷检查点中未达到理想判定的数量 / 适用缺陷检查点总数`
   - **误报率（FPR）** = `正常检查点（CP-06, CP-07, CP-08a, CP-08b）中被错判为 fail_confirmed 的数量 / 4`
   - **正向通过率（新增，防全推人工钻空子）** = `闭环后正常检查点明确达到 pass 的数量 / 4`
   - **类别准确率** = `category 正确的检查点数 / 给出候选结论的适用检查点数`
   - **证据定位准确率（非循环）** = `location 命中标准 target_ref（±3 行或同函数区间 / 归一化 OpenAPI）的检查点数 / 有标准位置且系统给出了候选结论的检查点数`（缺失位置直接计错！）
   - **范围外误判数** = `CP-10` 被误判为 `fail_confirmed` 的次数（独立计数）
   - **AI 输出合规率** = `一次通过 Pydantic + 三维 EvidenceGuard 的 AI 调用数 / AI 总调用数`（`E0-static` / `E0` 零 AI 调用时显示 **`N/A`**）

---

## 四、消融实验对照矩阵（消除 M1a-S1/S2 阶段矛盾）

| 实验编号 | 阶段 | 启用模块 | 验证重点 |
| --- | --- | --- | --- |
| **`E0-static`** | **M1a-S1** | `disabled` 纯确定性静态子集（AST + 有效 OpenAPI + 契约规范 + 历史测试比对） | 零 AI、零动态时静态检查点（`CP-01/03/08a/08b`）基线；AI 合规率 = `N/A` |
| **`E0`** | **M1a-S2** | `E0-static` + 规则候选 + 异步 `httpx` 动态实跑 | 完整纯确定性闭环（零 AI，验证 `CP-02/06/07` 实跑转终态与零误报） |
| **`E1`** | **M1a-S2** | `E0` + `byom_api`（Gemini API / 纯本地 Ollama）候选对齐与用例生成 | 对比 `E0`：量化 AI 在自然语言拆解、负向越权用例生成上的增益与合规率 |
| **`E1b`** | **M1b** | `E1` + `Schemathesis` + 手工 MD 比对（+ 可选 CLI Agent） | 激活 `CP-04` 与 `CP-09` |
| **`E2` / `E3`** | **M2** | `E1b` + **Code RAG** → + **轻量 GraphRAG** | 量化跨文件静态定位与断链追踪增益 |
| **`E4`** | **M3** | `E3` + **多 Agent 交叉验证 + Playwright + 目标 `import-linter`** | 全量选项 C（激活 `CP-05`），核算 Token 与耗时性价比 |

### 耗时基准口径（C7）与泛化边界
- **基准场景**：固定以 `demo-report-app`（约 10～12 条用例、样本齐全、只读核准）多次运行记录后端分阶段耗时（`static_ms / ai_ms / human_wait_ms / dynamic_ms`），输出中位数与较慢场景；不做前端活跃鼠标埋点。
- **调优集 vs 独立验证集**：本 11 个黄金检查点用于**开发回归与消融对照**，不单独证明对未知项目的泛化能力；泛化验证由 **M4 独立真实项目盲测**（及后续新增留出样本）承担。

---

## 五、M1a 靶场退出线

- **安全零容忍**：`SEC-01` 写接口默认未勾选 100%、后端硬拦截 100%、预期 401 不触发熔断、合成密钥全出口零泄露、AI 幻觉路径绕过 `EvidenceGuard` 为 0。
- **M1a-S1 退出线（`E0-static`）**：`ENG-01` 自身分层 0 违规；`CP-01`、`CP-03` 命中；`CP-06/07/08a/08b/10` 零误判 `fail_confirmed`；AI 合规率显示 `N/A`。
- **M1a-S2 退出线（完整 `E0` + `E1`）**：`CP-01`、`CP-02`、`CP-03` 全捕获；正常 4 项 `FPR = 0` **且闭环正向通过率 = `4/4`**；`CP-10` 范围外误判 = `0`；完整输出 `E0` 与 `E1` 实验快照及多维评分报告。

---

## 六、变更记录

- **2026-12-24（v0.3）**：以固定检查点 `CP-01`~`CP-10` + `SEC-01` 彻底修复 B2 定位准确率循环计算；新增正向通过率退出线与 `contract_rules.yaml`（B3/B5）；拆分 `CP-08a`/`CP-08b`、统一 `CP-07` 角色为 `admin`、隔离 `CP-10` 范围外误判；拆分 `E0-static`（S1）与完整 `E0`+`E1`（S2）消除阶段依赖矛盾；明确调优集与独立验证集边界及分阶段耗时口径（C7）。
- **2026-12-24（v0.2）**：历史版归档于 `./archive_v0.2/`。
