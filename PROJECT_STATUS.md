# PROJECT_STATUS.md

## 项目
- Project ID：`PROJ-003`
- 名称：DevAudit｜AI 软件项目审查与验收平台
- 优先级：**P0（最高优先级，用户 2026-12-24 正式授权主攻）**
- 目标：打造可复用、可外发的本地软件项目审查与验收 Web 平台与 CLI 内核（全量选项 C 能力，按方案 1 里程碑 M1a[S1~S4] / M1b → M4 逐层点亮）
- 本地代码仓：`C:\Users\Windows\Desktop\项目\测试平台\DevAudit`（已同步至 `https://github.com/LiuYang-2024/DevAudit.git` `origin/main`；已注册至 Orca 仓库管理 `dda92eae-d346-4c66-a022-8e5594f1883b`）
- 当前阶段：**M1b 前后端并行开发中（`v0.3-M1b-frozen` 已冻结 · 6 条 AC：`AC-07/08/11/21/24/26`）**（保持 M1a 100% 向后兼容与选项 A 测试门禁）
- 当前有效设计基线：`docs/m1a/`（已冻结 `v0.3-M1a-frozen` 后端 4 文档 + 前端 2 文档 + 架构师预审与裁决单 + 正式测试验收报告）+ `docs/baseline_v0.3/`（`00`–`11` 只读基线）+ `docs/design/prototype_stitch/`（已锁定 Stitch 极简亮白原型）
- 模型额度调度备注：用户本地具备 Gemini 与 Codex 共 3 个账号；如单账号额度不足，在安全检查点保留进度并切换至有余量账号接续（不记录任何账号凭证/密钥）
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

## 进行中
- **M1b 前后端并行开发（基于 `v0.3-M1b-frozen`，严禁破坏 M1a 136+47 回归与 `ENG-01`）**：
  - `AI应用开发`（`feat/m1b-backend`）：落地 `002_m1b` 无损迁移、受管 Agent 白名单与 `OP-12/13/14`、手工 MD 比对 `CP-04`、`Schemathesis` 只读边界检测 `CP-09`、`OP-34/30` 回归对比、`OP-32/33` Web 评估中心与 `E1b` 靶场评测。
  - `前端开发`（`feat/m1b-frontend`）：落地 P2 手工 MD、P3 本机检测与项目级节点路由、P5 只读 Fuzzing 开关、P6 历史对比、P8 Web 评估中心与 D4 `Cmd/Ctrl+K` 全局搜索（零 CDN、沿用 Stitch Tokens）。

## 待办
- M1b 前后端双分支交付并零冲突合流至 `main`、通过单入口联调冒烟后，移交 `测试验收` Bot 开展 M1b 正式验收（覆盖 6 条 M1b AC + M1a 回归）。

## 阻塞事项
- 无。

## 待用户决策
- 无（M1b 双端正在独立 worktree 并行开发中）。

## 下一步
- 等待 `AI应用开发` 与 `前端开发` 完成 M1b 开发分支并附自检证据，核验合流后转正式测试验收。
