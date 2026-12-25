# PROJ-003 DevAudit｜M1b 增量设计跨端一致性预审与裁决单

- **评审人**：AI项目架构师
- **评审日期**：2026-12-25
- **统筹事项**：`item:107`
- **当前状态**：**`v0.3-M1b-frozen`（已正式冻结，准备启动 M1b 前后端并行开发）**
- **冻结基线清单（相对 `v0.3-M1a-frozen` 100% 向后兼容增量）**：
  - 后端 4 份（`v0.3-M1b-frozen`）：[后端概要设计.md](后端概要设计.md)、[后端详细设计.md](后端详细设计.md)、[API接口文档.md](API接口文档.md)、[数据库设计.md](数据库设计.md)
  - 前端 2 份（`v0.3-M1b-frozen`）：[前端页面控件与API映射.md](前端页面控件与API映射.md)、[M1b页面低保真交互布局说明.md](M1b页面低保真交互布局说明.md)
- **对照基线**：`docs/baseline_v0.3/11_DevAudit_AC验收标准清单_v0.3.md`（6 条 M1b AC：`AC-07`、`AC-08`、`AC-11`、`AC-21`、`AC-24`、`AC-26` + M1a 既有 15 条 AC 与 `ENG-01` 零回退）

---

## 一、总体预审结论

1. **完整度与兼容度达标**：后端按 `ADR-070` 交付 4 份 M1b 增量设计文档，明确 `001_frozen → 002_m1b` 无损迁移（新增 `ai_routing` 1 表、`ai_profiles` 互斥 CHECK 扩展、`eval_runs.batch_id` 可空外键与 `ix_batch_history`）；前端交付增量控件映射与低保真交互，严格沿用 Stitch Tokens 与零 CDN。
2. **AC 覆盖核验**：6 条 M1b 业务 AC（`AC-07/08/11/21/24/26`）+ D4 全局快速搜索 + 既有 `ENG-01` 与 M1a 15 条 AC 零回退约束全部闭环。
3. **跨端差异收口**：共识别并统一裁决 **7 项跨端契约点（`MB-01` ~ `MB-07`）**，均已最小修改同步至全部 6 份 `docs/m1b/` 文档并正式冻结。

---

## 二、架构师统一裁决（`MB-01` ~ `MB-07`）

| 编号 | 跨端分歧 / 提案 | 统一裁决（冻结生效） | 影响范围 |
| --- | --- | --- | --- |
| **MB-01** | `OP-01` 仅返回 `latest_batch`，P6 `OP-30` 缺历史 `REPORT_READY` 批次选择器数据源 | **批准新增 `OP-34`（`GET /api/v1/projects/{project_id}/batches`）**：分页倒序仅列可见 `REPORT_READY` 批次，配套索引 `ix_batch_history(project_id, status, started_at, id)` | API、DB、前端 P6 映射与线框 |
| **MB-02** | `OP-14` 为项目级路由（经 `OP-03` 读回 `routing`），前端线框画在 P3 设置页缺项目上下文 | **采纳项目级路由 + 零新增读接口**：P3「按节点模型路由」区域顶部增加「所属项目」选择器（经 `OP-01` 列项目、`OP-03` 读回 `routing` 与 `revision`、`OP-14 PUT /ai-routing` 保存）；P2 第 3 步提供直达入口；项目 `disabled` 为总开关，路由内显式 `disabled` 配置可关单节点 | API、后端详细、前端 P3/P2 映射与线框 |
| **MB-03** | `http_mcp_agent` 是否允许前端自由输入 `base_url` | **统一采用白名单受管目录（防 SSRF + 防 RCE 双闭环）**：`local_cli_agent` 与 `http_mcp_agent` 均从 `OP-12` 受管目录选择 `allowlist_id`（`preset_type` 固定 `custom`、`base_url` 由服务端按目录解析，禁前端自填 URL 或命令）；CLI 禁 `secret_ref`，HTTP/MCP 仅按目录要求经 `OP-07` 绑定 `secret_ref`；严格离线一律拒收两类 Agent | 后端详细、API、DB、前端 P3 映射与线框 |
| **MB-04** | `AC-21` `Schemathesis` 只读边界校验是否仅限内置 `demo-report-app` | **安全受控放开至「内置隔离靶场 + `environment=='local'` 回环目标」**：硬禁止 `dev/staging/prod` 及非回环目标；仅纳入经 `WAITING_HUMAN` 批准且 `GET/HEAD/OPTIONS` 非写交集（写操作 100% 过滤）；默认硬上限 `max_requests <= 20`（单批总预算保护）；`OP-25` 增 `fuzz_enabled?:B=false` 并入摘要、`OP-26` 增 `confirm_fuzz?:B=false` 匹配确认，不改变 `OP-27` 导出与 M1a 既有行为 | 后端概要/详细、API、前端 P5 映射与线框 |
| **MB-05** | `OP-32` / `OP-33` Web 评估中心同步/异步与隐私门禁 | **采纳异步复用门禁 + 保留 CLI 同步**：`OP-32 POST /eval/runs` 返回 `202 {run_id, batch_id, status}`，复用工作区隔离评估项目（不混入 `OP-01`）、单活动锁与 `OP-18/19/20/D2/P5` 门禁（绝不绕过隐私授权）；`OP-33` 返回分页历史、`comparable`、`metrics`（未完为 `null`）、`common_metrics` 与 `breakdown` 分子分母 | 后端详细、API、DB、前端 P8 映射与线框 |
| **MB-06** | `D4` 全局快速搜索范围（已加载 4 类 vs 05 所列需求/接口/文件） | **采纳 KISS 内存检索（零新增 API）**：D4 仅检索当前工作区已加载可见的项目、批次、发现与设置菜单，并在已加载发现中同时匹配 `req_id`、接口路径与文件定位（切工作区/401/403 立即清空索引） | 前端映射与线框 |
| **MB-07** | 旧前端 `OP-04` 省略 `manual_api_doc_path` 与 `002_m1b` 迁移安全 | M1b 前后端同步发布，P2 编辑页 `OP-03→04` 原样回传 `manual_api_doc_path` 相对别名（显式清空才传 `null`）；`execution_attempts.runner` 在 `001_frozen` 无枚举 CHECK，应用层直接扩展 `httpx`/`schemathesis` 不重建该表；`002_m1b` 仅通过 Alembic batch 重建 `ai_profiles`（并加 `ai_routing` 与 `eval_runs.batch_id`）保障存量数据零丢失 | 后端详细、DB、前端 P2 映射 |

---

## 三、M1b 6 条业务 AC 完整验收口径（补齐基线 11 骨架）

1. **`AC-07`（本地 CLI / HTTP·MCP Agent 防 RCE）**：`OP-12` 只读检测本机预设（`gemini` 等）与 `~/.devaudit/cli_allowlist.yaml`（不执行任意命令、不联网）；Web 提交命令串/参数模板/非白名单 URL 返回 `400 INVALID_INPUT`；`strict_offline=true` 对两类 Agent 返 `400 STRICT_OFFLINE_CONFLICT`；CLI 在独立空临时目录以 `shell=False` 执行且输出经 Pydantic + 三维 `EvidenceGuard` 封顶。
2. **`AC-08`（按节点模型路由）**：`OP-14` 支持 4 标准节点独立绑定/继承与乐观锁 `expected_revision`（冲突 `409 STATE_CONFLICT`），`OP-03` 准确读回，`OP-15` 冻结路由快照；D2 `OP-16` 一次性列全本批所有外部接收方及对应 `nodes`/`ai_profile_id`，任一变化致旧摘要 `409 PAYLOAD_DIGEST_MISMATCH`。
3. **`AC-11`（手工 MD 文档比对 `CP-04`）**：配置 `manual_api_doc_path`（含路径防逃逸与别名回传），静态扫描确定性捕获 `CP-04`（`docs/api.md` 的 `createdAt` vs OpenAPI/源码 `created_at`），`OP-22` 展开 `locations[]` 指向双向精确锚点/行号与字段；无对比源或仅单侧不武断判错。
4. **`AC-21`（`Schemathesis` 只读边界检测 `CP-09`）**：仅 `WAITING_HUMAN` 勾选 `fuzz_enabled=true` 且 `OP-26` `confirm_fuzz=true` 方可执行；写操作接口 100% 过滤零触发（单测与请求账双证）；捕获 `demo-report-app` 分页边界 `page=0/-1` 触发 500 崩溃的 `CP-09`；非 `local`/非回环或超预算硬拒（`400 PROJECT_POLICY_VIOLATION`）。
5. **`AC-24`（历史批次回归对比 `OP-30` / `OP-34`）**：`OP-34` 仅枚举同项目已发布批次；`OP-30` 准确分类 5 类变更，严格区分 `fixed_verified`（新批次同范围原预期实跑 `PASSED`）与 `untested_in_target`（静态替代动态、跳过、熔断、仅 `PASSED_CUSTOM` 或未执行绝不判已修复），续页修订变化返 `409 BATCH_VERSION_CONFLICT`。
6. **`AC-26`（Web 评估中心 `OP-32/33` + P8 + D4）**：`OP-32` 受控启动 `E0-static/E0/E1/E1b`（遵守单活动锁、离线与 D2/P5 门禁），`OP-33` 展示分页历史、`common_metrics` 共同集消融对照与分子分母（零分母 `null` / 不适用，无综合健康分）；D4 `Cmd/Ctrl+K` 瞬时过滤已加载数据且失权/切区清空。

---

## 四、M1b 设计正式冻结声明

- **冻结版本**：`v0.3-M1b-frozen`（2026-12-25，基于 M1a 终验版本 `main@b54eaf4` 增量构建）
- **门禁**：按用户已确认的选项 A，先启动 M1b 前后端并行开发与自检，全部 M1b 功能合流集成并通过 M1a 136+47 回归后，统一移交 `测试验收` Bot 开展 M1b 正式验收测试。
