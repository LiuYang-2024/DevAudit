# PROJ-003 DevAudit｜M1a 专业设计跨端一致性预审与裁决单

- **评审人**：AI项目架构师
- **评审日期**：2026-12-24
- **统筹事项**：`item:89`
- **当前状态**：**`v0.3-M1a-frozen`（已正式冻结，准备进入开发准入与 M1a-S1 实施）**
- **冻结基线清单**：
  - 后端 4 份（`v0.3-M1a-frozen`）：[后端概要设计.md](后端概要设计.md)、[后端详细设计.md](后端详细设计.md)、[API接口文档.md](API接口文档.md)、[数据库设计.md](数据库设计.md)
  - 前端 2 份（`v0.3-M1a-frozen`）：[前端页面控件与API映射.md](前端页面控件与API映射.md)、[P2_P3_P5低保真交互布局说明.md](P2_P3_P5低保真交互布局说明.md)
- **对照基线**：`docs/baseline_v0.3/`（全部 15 条 M1a AC + `ENG-01`；其中 `baseline_v0.3/02` 降级表第 7 行旧措辞明确以本裁决单 `R-01` 为准，历史原稿保持只读不改）

---

## 一、总体预审结论（d1→d2 初审）

1. **完整度达标**：后端严格按 `ADR-070` 交付 4 份独立文档（15 张 SQLite DDL + 索引 + Alembic 迁移与回退 + PostgreSQL 预留）；前端交付页面/控件/API/五态映射与 P2/P3/P5 低保真线框，严格沿用 Stitch Tokens 且无重画大图。
2. **编号覆盖与契约核验分离说明**：
   - **编号覆盖**：15 条 M1a 业务 AC（`AC-01`~`06`, `09`, `10`, `15`~`17`, `19`, `20`, `23`, `25`）、`OP-01`~`OP-33` 与工程门禁 `ENG-01` 全部有明确章节与操作对应；
   - **跨端契约核验**：首轮识别出 `R-01`~`R-06` 并同步至 `d2`；经独立冻结前审查又发现 5 项跨端/状态机实质隐患与 6 项口径缺口（`F-01`~`F-11`），均已于本轮按最小修改原则全部修正闭环，详见第三章。

---

## 二、架构师统一裁决（`R-01` ~ `R-06`）

### `R-01`：`strict_offline = true + ai_mode = disabled` 动态执行边界
- **裁决**：以用户已批准的 `02` §2.3 组合矩阵为准——仅 `mode == static_only` 为零动态；`whitebox / blackbox + strict_offline=true + disabled` **允许对严格解析为本机回环（`127.0.0.1` / `::1` / `localhost`）的待测服务执行经人工核准的动态实跑**（外部出站 = 0，仅跳过 AI 语义与 AI 生成，使用确定性规则用例）。
- **同步方**：后端（概要/详细/API）+ 前端（P2 能力预览条第 7 行）。

### `R-02`：`OP-27` 在 `WAITING_HUMAN` 下的只读导出资格与回显
- **裁决**：
  1. 采纳后端提案：`OP-25`（`PUT /test-cases`）支持可选字段 `confirm_readonly_export?: bool = false`，仅当为 `true` 时写入 `approval_records(action='readonly_export')` 绑定新 `plan_revision + plan_digest`（**不触发动态执行**）；
  2. `OP-24`（`GET /test-cases`）与 `OP-18`（`GET /batches/{id}`）增加只读回显字段 `readonly_export_eligible: bool` 与 `export_ineligible_reason?: string | null`，前端据此决定 P5 导出按钮状态与提示；
  3. `OP-24` 在 `REPORT_READY` 态开放只读回看历史计划。
- **同步方**：后端（API/详细/DB 确认一致）+ 前端（页面映射/P5 线框）。

### `R-03`：四处跨端字段与前置条件对齐（必改）
1. **`OP-01` 项目列表补齐 P1 必需摘要字段**：列表项统一返回 `{ project_id, name, mode, version_ref, environment, strict_offline, latest_batch: { batch_id, status, version, report_revision, counts, delivery_recommendation } | null }`，并支持查询参数 `mode?`, `status?`, `q?`（及分页 `page`, `page_size`），支撑 P1 筛选与直接跳转 `WAITING_PRIVACY` / `WAITING_HUMAN` 待办。
2. **`OP-13` 模型自检解除 `project_id` 强必填**：改为 `project_id?: ID` 与 `strict_offline?: bool = false` 均可选，使首次打开、尚未建项目的用户在 P3 空状态下即可完成模型自检；传入 `project_id` 时继承该项目离线约束。
3. **`OP-20` 取消与 `OP-23` 复核的乐观锁及阶段统一**：
   - `OP-20` 必带 `Idempotency-Key` + `expected_version`，允许在全部非终态活动阶段取消（`STATIC_SCANNING / WAITING_PRIVACY / AI_ANALYZING / WAITING_HUMAN / DYNAMIC_TESTING / REPORT_GENERATING`）；
   - `OP-23` 必带 `Idempotency-Key` + `expected_report_revision`，**仅限 `REPORT_READY` 态开放**（非 `REPORT_READY` 态前端置灰复核提交并提示原因）。
4. **`OP-07` 补填定位、免 Key Ollama 与 `disabled` 空值**：
   - `OP-07`（`scope="ai"`）补填既有配置 Key 时传 `ai_profile_id: ID`，新建前传 `scope="ai"` 不带 `ai_profile_id`；`scope="target"` 必带 `project_id + role`（补填时带原 `secret_ref`）；
   - `preset_type == "ollama"`（或本机免鉴权端点）允许 `secret_ref = null`；`ai_provider_mode == "disabled"` 时 `ai_profile_id` 必为 `null`。
- **同步方**：后端（API/详细）+ 前端（页面映射/P2/P3/P5 线框）。

### `R-04`：CLI `devaudit scan` 退出码对齐基线 v0.3
- **裁决**：严格对齐基线 `04` v0.3——`devaudit scan` 退出码固定为：`0`（`READY_TO_SHIP` 或 `CONDITIONAL` 无阻塞放行）、`1`（`BLOCKED` 存在阻塞缺陷）、`2`（`UNDETERMINED` 或无交互遇隐私/人工卡点停止）、`3`（配置冲突如严格离线违规或运行时错误）。`devaudit eval` 保持 `0` 达标、`1` 退出线未达标、`2` 参数/配置错误。
- **同步方**：后端（概要设计/API 文档）。

### `R-05`：`OP-29` 修订一致性、只读 YAML 与执行明细归属（KISS，不新增接口）
- **裁决**：
  1. `OP-29`（报告下载）支持可选 `?report_revision=<I>`（未传默认最新修订，传入则按 `report_snapshots` 精确导出对应修订并在响应头返 `X-Report-Revision`）；
  2. P5 的 `yaml_raw` 为只读脱敏展示，所有编辑通过 `OP-25` 结构化字段提交，原预期/关联版本/修改时间/操作者由服务端权威回填；
  3. 逐用例执行尝试明细摘要随 `OP-22`（`exchange` + `attempts_summary`）与 `OP-28`（`by_status` + `case_attempts_summary`）返回，不额外新增接口；
  4. 缺角色分流规则双端统一：从未配置该角色凭证 → 默认未选并记 `SKIPPED_MISSING_CRED`（不阻断其他角色）；已配置会话凭证但重启丢失且该用例已勾选 → `OP-26` 返回 `409 SECRET_REAUTH_REQUIRED` 唤起 D3 补填。
- **同步方**：后端（API）+ 前端（映射/P5 线框）。

### `R-06`：强构建开关、远程契约预探测缓存与 `devaudit purge` 温和默认（提交用户冻结评审一并确认）
- **提案确认**：
  1. `strong_build_check` 默认 `false` 作为项目级高级开关保留；
  2. 远程 HTTP(S) `openapi_ref` 须由用户显式调用 `OP-05` 探测缓存脱敏契约快照，静态扫描节点本身不联网；
  3. `devaudit purge` 默认仅清理终态批次（跳过活动与含未核对 `UNKNOWN_OUTCOME` 写结果的批次）的预览、脱敏报文、临时索引、事件与独立检查点，保留批准记录、结论、复核历史与报告摘要（不可逆物理删除留作后续另行批准）。
- **准入后待验证项保留**：凭证库选型（`keyring` vs 加密文件）、超时/重试/401 窗口/取消宽限具体数值、SQLite 写锁与 LangGraph 重启恢复耗时，均归入开发准入与 S2 靶场实测。

---

## 三、d2 独立复核与冻结前最小修订闭环（`F-01` ~ `F-11`）

2026-12-24 依据独立审查报告《DevAudit M1a d2 冻结前审查》逐项回查，确认 5 项核心问题、6 项顺手对齐项及 2 处验收口径全部成立，已在不扩展功能、不增接口、不改架构与视觉基线的前提下直接落地到全部 6 份设计文档（升至 `v0.3-M1a-frozen`），同时确认 `R-06` 三项默认策略正式生效：

| 编号 | 核实问题摘要 | 最小修改方案与闭环位置 | 复查场景与预期结果 |
| --- | --- | --- | --- |
| **F-01** | 批次详情缺少冻结目标/环境，`OP-24` 缺 `batch_id/version`，D3 补填依赖当前 `project_inputs` 会错绑 | `Batch` 与 `OP-18` 增 `project_id/version_ref/mode/environment/target_base_url/execution_scope/cancel_requested`；`OP-24` 顶层增 `batch_id/version`；`OP-07(scope=target)` 在 D3 传 `batch_id+role`，服务端仅从冻结 `audit_batches.input_snapshot_json` 解析原绑定（不可用返 `409 STATE_CONFLICT` 提示重建） | 建批后用 `OP-04` 将目标从 A 改 B、改角色引用，刷新旧批次 P5 仍显示 A；D3 仅按旧绑定补填，绝不读 B 或新引用 |
| **F-02** | `OP-20` 受理取消后，`OP-17/25/26` 仍有竞态空隙 | `OP-18` 回显 `cancel_requested:B`；`OP-17/25/26` 事务内强制复查 `cancel_requested==0`，已申请取消一律返 `409 STATE_CONFLICT`（已成功旧幂等键仍可回放）；前端置灰 D2/P5 新提交 | 处于 `WAITING_HUMAN` 时先调 `OP-20`，在转 `CANCELLED` 前提交 `OP-25`/`OP-26` 必被 `409 STATE_CONFLICT` 拒绝，零外发、不落新批准 |
| **F-03** | `CANCELLED/FAILED` 态存在 `UNKNOWN_OUTCOME` 写尝试时缺少合法核对通道，导致 `devaudit purge` 永久卡死 | 写尝试转 `UNKNOWN_OUTCOME` 必同事务建/联阻塞 `findings`（含 `attempt_id`）；`human_reviews` 增 `attempt_id`、允许 `decision='resolve_unknown_outcome'` 与 `report_revision=NULL`；`OP-23` 在 `CANCELLED/FAILED` 仅开放 `resolve_unknown_outcome` + `attempt_id` + `expected_version` + `reason`，不改批次状态、不重发 | `DYNAMIC_TESTING` 崩溃/取消留下一条写 `UNKNOWN_OUTCOME`：经 `OP-21/22` 定位发现 → `OP-23(resolve_unknown_outcome)` 留痕（批次仍为 `CANCELLED/FAILED`）→ `devaudit purge` 核验全核对后放行 |
| **F-04** | `OP-23` 复核后缺少有效结论到 P1~P4 的合成规则，`Review` 缺 `finding_id` 与生效修订，旧版报告口径不明确 | 详细设计 §5.2 补全“原 `findings.verdict` + `report_revision <= R` 末条复核”有效结论合成规则（`confirm_defect→fail_confirmed`、`mark_false_positive` 排除不造 `pass`、`approve_exception` 仅解除 P1 阻塞落 P3）；`counts` 固定为原始发现口径；`Review` 补 `finding_id/report_revision/attempt_id`；`OP-29` 历史修订严读 `report_snapshots(batch_id, R)` | 阻塞级 `needs_human_review` 经 `confirm_defect` 后升级 P1 `BLOCKED`；导出旧版 `r1` 不含 `r2` 的新豁免或确认 |
| **F-05** | `OP-05` 未区分声明契约与运行契约，单源缓存易自证 `contract_consistency=verified_match` | `OP-05` 增可选体 `source=auto/declared_openapi/runtime_openapi`；`probe_json` 分 `declared_openapi_probe` / `runtime_openapi_probe` / `runtime_service_probe` 三槽；改 `base_url`/`openapi_ref` 清失效槽；单源、两槽同源或解析不全强制 `unverifiable` | 黑盒仅配 `base_url` 探测 `/openapi.json`，或 `openapi_ref` 与运行地址同源，均只能为 `unverifiable`，绝不自证 `verified_match` |
| **F-06** | `OP-01` 多活动批次可能遮挡待办，且缺批次冻结 `version_ref` | DB 新增部分唯一索引 `ux_one_active_batch_per_project` 限制单项目单活动批次（`OP-15` 冲突返 `409 STATE_CONFLICT`）；`OP-01` 的 `Latest` 增 `version_ref` 与项目当前 `version_ref` 分栏 | 修改项目 `version_ref` 为 `v2` 后，P1 同行清晰区分为项目 `v2` / 批次 `v1`；旧批次未终态前禁建新批 |
| **F-07** | `OP-03` 路径别名与 `OP-04` 全量替换未衔接，改项目名可能丢路径 | 明确 `OP-03` 返回授权根相对路径别名，`OP-04` 原样接受，仅显式 `null` 或省略可选路径才清空 | 编辑项目仅改 `name` 提交 `OP-04`，原 `source_dir`/`requirements_path` 保持不变 |
| **F-08** | 无路径参数路由被误标 `verified_precondition`；仅配状态码断言可能误放过业务错误页 | `param_state` 增 `not_applicable` 并修正 `OP-24` 示例 `/reports/export`；仅配 `expected_statuses` 时在 `evidence_scope` 注明“仅验证 HTTP 状态码” | 无参路由不计入前置核验样本；未配响应体断言的通过项明确声明证明范围 |
| **F-09** | 前端文档残留复核人/访客角色说明与后端单管理员不一致 | 统一声明 M1a 仅本机管理员，复核人/访客为后期扩展场景、本期不生成多角色入口 | 前后端权限范围完全一致 |
| **F-10** | 预审单未区分编号覆盖与跨端契约核验，缺复查定位表 | 本节同步补录 `F-01`~`F-11` 闭环清单、复查场景表与正式冻结声明 | 审计与开发可直接按表定位复查 |
| **F-11** | `baseline_v0.3/02` 降级表旧措辞、`devaudit purge` 参数名及 `--on-gate static-only` 行为需统一 | 明确 `R-01` 优先于历史 `baseline_v0.3/02` 第 7 行；`devaudit purge` 统一 `--batch` / `--older-than-days`；`--non-interactive --on-gate static-only` 仅在 D2 走 `fallback_deterministic`、在 P5 走 `static_only_report` | CLI 与后端概要/详细/API/DB 参数及退出码零歧义 |

### 关键验收口径补充（供后续测试设计对齐）

- **`AC-16`（人工确认卡点分流验收）**：必须拆为**两条独立批次用例**——用例 A 走 `WAITING_HUMAN → OP-26(run_dynamic)` 验动态执行，用例 B 新建独立批次走 `WAITING_HUMAN → OP-26(static_only_report)` 验纯静态直出；严禁在同一批次动态执行后再复用测试静态分流。
- **`AC-20`（写请求崩溃防重发验收）**：因 `DISPATCHING` 在真实发出 HTTP 请求前落库，崩溃时目标服务可能收到 **0 次**（已登记未发出）或 **1 次**（已发出/已收到但结果未落库），测试须分别覆盖两个中断点，并验证共同硬不变量：**恢复后绝不自动重发写请求，原尝试转 `UNKNOWN_OUTCOME` 并生成关联阻塞发现**。

---

## 四、M1a 设计正式冻结声明

- **冻结版本**：`v0.3-M1a-frozen`（2026-12-24）
- **冻结依据**：用户已授权在核实独立审查意见并完成最小修订及跨文档一致性检查、无实质阻塞后直接完成 M1a 设计冻结。
- **变更门禁**：自冻结起，仅允许向后兼容地增补可选字段；涉及必填字段、枚举语义、权限边界、状态机或数据库约束的变更，必须经架构师评审并同步更新全部相关设计文档。
- **下一步**：保持当前技术栈、全量 C 架构、Stitch 视觉基线与选项 A 测试门禁（正式测试延至 M1a 全部前后端开发集成后统一启动），准备进入 M1a 开发准入与 S1 阶段实施。

---

## 五、正式测试复核裁决增补（2026-12-25 · 针对 `M1a正式测试验收报告.md`）

- **`D-03` 裁决（严格离线下 URL 型 `openapi_ref` 统一口径，B 级架构裁决）**：
  - **裁决**：`strict_offline=true` 时，项目配置字段 `openapi_ref`（声明契约）**统一仅允许本地文件路径，一律拒绝 HTTP(S) URL（包括回环 URL）并返回 `400 STRICT_OFFLINE_CONFLICT`**；非纯静态模式（`whitebox`/`blackbox`）仍允许经 `OP-05`（`runtime_openapi`）探测本机回环 `{base_url}/openapi.json` 写入独立运行契约槽 `runtime_openapi_probe`（纯静态始终禁网络探测）。
  - **理由**：与 `F-05` 双源契约防自证原则完全一致，避免用户把运行地址直接填作声明契约造成同源自证或口径歧义。后端现有校验保持不变，前端 `domain.ts` 与线框文档同步收紧对齐。
