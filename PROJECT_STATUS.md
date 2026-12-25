# PROJECT_STATUS.md

## 项目
- Project ID：`PROJ-003`
- 名称：DevAudit｜AI 软件项目审查与验收平台
- 优先级：**P0（最高优先级，用户 2026-12-24 正式授权主攻）**
- 目标：打造可复用、可外发的本地软件项目审查与验收 Web 平台与 CLI 内核（全量选项 C 能力，按方案 1 里程碑 M1a[S1~S4] / M1b → M4 逐层点亮）
- 本地代码仓：`C:\Users\Windows\Desktop\项目\测试平台\DevAudit`（已同步至 `https://github.com/LiuYang-2024/DevAudit.git` `origin/main`；已注册至 Orca 仓库管理 `dda92eae-d346-4c66-a022-8e5594f1883b`）
- 当前阶段：**M2 统一正式测试与验收阶段（`AC-13` / `AC-14` + `E2`/`E3` + M1a/M1b 全量回归 · Gemini Neon High 独立验收，零 Codex 消耗）**（M2 双端开发已零冲突合流至 `main` 且全量集成自检通过，按选项 A 统一启动独立只读 QA 验收）
- 模型额度调度备注：用户 2026-12-25 指令后续开发与验收优先切用 **Antigravity (`gemini-4-neon`, `effort=high`)** 顶替，避免消耗 Codex 5 小时额度（不记录任何账号凭证/密钥）
- 最近更新：2026-12-25

## 已完成
- 完成多轮需求澄清、独立核查 18 项复核、4 项核心决策拍板，收口产出 v0.3 基线文档集（`00`–`11`）并只读保留 v0.2 归档。
- 接收并锁定 Stitch 极简亮白视觉基线（P1 项目总览 + V2 双栏 P4/D1 Tokens）。
- 获用户 C 级正式批准立项为 `PROJ-003`（最高优先级），初始化本地隔离项目目录与远程 Git 关联。
- 完成 M1a 双端 6 份专业设计（后端 4 份独立文档 + 前端 2 份文档）、架构师一致性预审（`R-01`~`R-06`）、独立冻结前审查核实与最小修订闭环（`F-01`~`F-11` + `AC-16`/`AC-20` 验收口径）、跨文档自动化自检（SQLite 3.50.4 内存建表 15 表/15 索引及约束实测通过、JSON/链接/编号零错），**正式冻结为 `v0.3-M1a-frozen`**（`item:89` 结项）。

- 完成 M1a-S1 后端核心（`feat/m1a-s1-backend@e0961be`：`ENG-01` `lint-imports` 3 kept / 0 broken、Alembic 15 表/15 索引、`pytest` 68 passed、`devaudit eval E0-static` 7/7 达标且零误报/零泄露）与前端首波（`feat/m1a-fe-base@ddffbcb`：`tsc`/Vite `build`/零外部 CDN/26 单测全通过），零冲突合流至 `main` 并结项 `item:94`。
- 完成 M1a-S2 后端动态闭环（`feat/m1a-s2-backend@f389e75`：`ENG-01` 零违规、`pytest` 98 passed、`E0-static/E0/E1` 全部退出 0 且零误报/零泄露/正向 4/4/SEC-01 全过）与 M1a-S3 前端完整工作台（`feat/m1a-fe-workbench@4aa9722`：P4+D1/D2/P5/P6 全部完成、零 CDN、47 单测全通过），零冲突合流至 `main` 并结项 `item:97`。
- 完成 M1a-S4 单入口联调、CLI `scan/purge` 与安全演练收口（`feat/m1a-s4-integration@19ba1ee`：`ENG-01` 3 kept/0 broken、`pytest` 117 passed、前端零 CDN + 47 单测、`E0-static/E0/E1` 退出 0 且准确率 1.0/泄露 0、`devaudit serve` 真实托管 `frontend/dist` 与真实进程崩溃/未知写核对/`purge` 演练全过），零冲突合流至 `main` 并结项 `item:100`。

- 完成首轮正式验收三项缺陷定向修复并零冲突合流至 `main`：后端 `feat/m1a-qa-fix-be@33e6caf`（修复 D-01 与 D-02，`ENG-01` 3 kept/0 broken、`pytest` 136 passed、`E0-static/E0/E1` 退出 0 且 1.0 达标/0 泄露）、前端 `feat/m1a-qa-fix-fe@59d0eff`（修复 D-03 严格离线 URL 型 `openapi_ref` 一致性，`tsc`/Vite `build`/0 外链/47 单测全过）。
- 完成 **M1a 统一正式测试第二轮复测（`main@8b97310`）**：16 项全部通过（15 条 M1a AC + `ENG-01`）、0 不通过、0 缺证，D-01/D-02/D-03 均关闭，QA 正式建议放行 M1a 本地验收范围（详见 `docs/m1a/M1a正式测试验收报告.md`）。
- **用户于 2026-12-25 在 `item:102` 正式确认验收通过 M1a 首版**，本地体验无问题并指令继续推进 M1b。
- 完成 M1b 双端 6 份增量专业设计及架构师预审与 `MB-01`~`MB-07` 跨端统一裁决（批准 `OP-34`、项目级 `OP-14`、白名单受管目录防 RCE/SSRF、Schemathesis 靶场+local 回环硬上限 `<=20`、`OP-32` 异步复用门禁、D4 内存检索与 `002_m1b` 无损迁移），冻结为 `v0.3-M1b-frozen` 并结项 `item:107`。

- 完成 M1b 双端并行开发与零冲突合流（`feat/m1b-backend@7a45101` + `feat/m1b-frontend@64c2b4c`）：合流后全量实测通过——`ENG-01` `lint-imports` 93 文件/239 依赖 3 kept/0 broken、存量 M1a 数据库无损升级 `002_m1b`（16 表/18 索引）、`pytest` 154 passed（136 M1a + 18 M1b）、前端 `tsc`/Vite `build`/0 外链/64 单测全通过、`devaudit eval` `E0-static`/`E0`/`E1`（7/7）与 `E1b`（9/9，Schemathesis 4.36.5 实跑 `CP-09` 零写）均退出 0，`item:110` 结项。

- 完成 M1b 首轮 QA 全部 4 项缺陷修复并零冲突合流至 `main`（`a051f13`：修复 `MD-01` D4 白屏、`MD-02` P8 共同集消融对照、`MD-03` `OP-12` 鉴权标志/受管端点与脱敏误伤布尔值、`MD-04` 预算截断/OpenAPI 边界探针与 `OP-33` 耗时/安全明细；前端 67/67、后端 `ENG-01` 3/3 + 157 pytest + 4 组 eval 全过）。
- 完成 **M1b 正式测试第二轮复测（`main@eb9dbea` · Gemini Neon High）**：**8/8 全部通过、0 不通过、0 缺证**，`MD-01`/`MD-02`/`MD-03`/`MD-04b` 均核验关闭，`MD-04a` 已修复预算截断与 `query_bounds` 探针（留 1 项非阻塞 P2 后续优化记录），QA 正式建议 **GO 放行 M1b**（详见 `docs/m1b/M1b正式测试验收报告.md`）。
- **用户于 2026-12-25 在 `item:113` 正式确认验收通过 M1b**，并指令直接启动 **M2 里程碑（代码语义检索 Code RAG 与轻量关系图谱 GraphRAG）**（`item:113` 结项）。
- 完成 M2 双端 6 份增量专业设计（`design-m2@fd4068e`）及架构师跨端预审与 `M2-D1`～`M2-D5` 裁决（外部 `embedding` D2 单独派发、`003_m2` `findings` DB+应用双重封顶 CHECK、单表 `batch_graphs` 脱敏快照、独立 `golden-m2.json` + `src/service.py` 增量隔离、`OP-31` 未就绪 `200` 语义），冻结为 `v0.3-M2-frozen` 并结项 `item:114`。
- 完成 M2 前后端并行开发与零冲突合流集成（`feat-m2-be@879ebdf` + `feat-m2-fe@d25b7da` → `main@17ee803`）：合流后全量实测通过——前端 `tsc`/Vite `build`/0 外链/76 单测（含防 MD-01 `useEffect` 全局扫描）、后端 `ENG-01` `lint-imports` 98 文件/259 依赖 3 kept/0 broken、空库与存量 `002_m1b→003_m2` 无损迁移（18 表/21 索引、DB 封顶 CHECK 硬拦截）、`pytest` 167 项全过（含两项偶发夹具/随机 ID 复跑全绿）、全部 6 组 `devaudit eval`（`E0-static`/`E0`/`E1`/`E1b`/`E2`/`E3`）退出 0 且 `E3` `m2_metrics` 达 1.0/1.0/1.0/1.0（`write_requests=0`、`synthetic_leaks=0`），`item:115` 结项。

## 进行中
- **M2 统一正式测试与验收（Gemini Neon High 独立只读 QA Worker，零 Codex 消耗）**：
  - 针对固定合流版本独立执行真实浏览器（Playwright Chromium）+ API + 存量迁移 + 6 组 `eval` + `purge` 联动 + M1a/M1b 回归验收，交付 `docs/m2/M2正式测试验收报告.md`。

## 待办
- 收到 M2 正式测试验收报告后：若检出缺陷则定向修复并复测；若全部通过则呈报用户终验并决定是否推进 M3（Playwright 前端 UI/路由动态探测）。

## 阻塞事项
- 无。

## 待用户决策
- 无（M2 统一正式测试验收正在独立只读 QA 工作区运行中）。

## 下一步
- 等待独立 QA Worker 交付 `docs/m2/M2正式测试验收报告.md` 后统一决策放行或定向修复。
