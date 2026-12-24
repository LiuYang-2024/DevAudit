# PROJECT_STATUS.md

## 项目
- Project ID：`PROJ-003`
- 名称：DevAudit｜AI 软件项目审查与验收平台
- 优先级：**P0（最高优先级，用户 2026-12-24 正式授权主攻）**
- 目标：打造可复用、可外发的本地软件项目审查与验收 Web 平台与 CLI 内核（全量选项 C 能力，按方案 1 里程碑 M1a[S1~S4] / M1b → M4 逐层点亮）
- 本地代码仓：`C:\Users\Windows\Desktop\项目\测试平台\DevAudit`（已初始化 `main` 并推送至 `https://github.com/LiuYang-2024/DevAudit.git` `main@b2f6e2a`；已注册至 Orca 仓库管理 `dda92eae-d346-4c66-a022-8e5594f1883b`）
- 当前阶段：**M1a-S2 后端动态闭环与 M1a-S3 前端完整工作台并行实施中（`item:97`）**（M1a-S1 后端与前端首波已零冲突合流至 `main`；按用户选项 A，正式测试延至 M1a 全部前后端开发集成完成后统一启动）
- 当前有效设计基线：`docs/m1a/`（已冻结 `v0.3-M1a-frozen` 后端 4 文档 + 前端 2 文档 + 架构师预审与裁决单）+ `docs/baseline_v0.3/`（`00`–`11` 只读基线）+ `docs/design/prototype_stitch/`（已锁定 Stitch 极简亮白原型）
- 模型额度调度备注：用户本地具备 Gemini 与 Codex 共 3 个账号；如单账号额度不足，在安全检查点保留进度并切换至有余量账号接续（不记录任何账号凭证/密钥）
- 最近更新：2026-12-24

## 已完成
- 完成多轮需求澄清、独立核查 18 项复核、4 项核心决策拍板，收口产出 v0.3 基线文档集（`00`–`11`）并只读保留 v0.2 归档。
- 接收并锁定 Stitch 极简亮白视觉基线（P1 项目总览 + V2 双栏 P4/D1 Tokens）。
- 获用户 C 级正式批准立项为 `PROJ-003`（最高优先级），初始化本地隔离项目目录与远程 Git 关联。
- 完成 M1a 双端 6 份专业设计（后端 4 份独立文档 + 前端 2 份文档）、架构师一致性预审（`R-01`~`R-06`）、独立冻结前审查核实与最小修订闭环（`F-01`~`F-11` + `AC-16`/`AC-20` 验收口径）、跨文档自动化自检（SQLite 3.50.4 内存建表 15 表/15 索引及约束实测通过、JSON/链接/编号零错），**正式冻结为 `v0.3-M1a-frozen`**（`item:89` 结项）。

- 完成 M1a-S1 后端核心（`feat/m1a-s1-backend@e0961be`：`ENG-01` `lint-imports` 3 kept / 0 broken、Alembic 15 表/15 索引、`pytest` 68 passed、`devaudit eval E0-static` 7/7 达标且零误报/零泄露）与前端首波（`feat/m1a-fe-base@ddffbcb`：`tsc`/Vite `build`/零外部 CDN/26 单测全通过），零冲突合流至 `main` 并结项 `item:94`。

## 进行中
- **M1a-S2 后端动态闭环与 M1a-S3 前端完整工作台并行开发（`item:97`）**：
  - `AI应用开发`（`feat/m1a-s2-backend`）：补齐兼容可选字段 `Batch.ai_profile_id` 与 `Attempt.attempt_id`，实现 BYOM API 与 `OP-13` 自检、LangGraph 双纯暂停编排（`OP-16/17/24/25/26/27`）、异步 `httpx` 动态执行器（崩溃 `UNKNOWN_OUTCOME` 防重发 + 401 分类熔断）、`OP-28/29` 报告与完整 `E0/E1` 靶场评测。
  - `前端开发`（`feat/m1a-fe-workbench`）：在首波 P1/P2/P3/D3 基础上完整实现 P4+D1 双栏审查与复核、D2 单批隐私授权、P5 人工确认卡点与只读导出、P6 验收报告与修订下载。

## 待办
- 验收 M1a-S2 与 M1a-S3 交付并合流后，完成 **M1a-S4 单入口联调冒烟、非交互 CLI `scan/purge` 与安全演练**。
- M1a 全部计划前后端功能开发并集成完成后，再统一移交测试验收 Bot 启动正式测试（覆盖 15 条 M1a AC + `ENG-01`）。

## 阻塞事项
- 无。

## 待用户决策
- 无（当前双端正在独立 worktree 并行开发，完成后向用户汇报并继续推进）。

## 下一步
- 等待 `AI应用开发` 与 `前端开发` 交付 M1a-S1 与前端底座分支并核验自检证据。
