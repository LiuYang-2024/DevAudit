# PROJECT_STATUS.md

## 项目
- Project ID：`PROJ-003`
- 名称：DevAudit｜AI 软件项目审查与验收平台
- 优先级：**P0（最高优先级，用户 2026-12-24 正式授权主攻）**
- 目标：打造可复用、可外发的本地软件项目审查与验收 Web 平台与 CLI 内核（全量选项 C 能力，按方案 1 里程碑 M1a[S1~S4] / M1b → M4 逐层点亮）
- 本地代码仓：`C:\Users\Windows\Desktop\项目\测试平台\DevAudit`（已初始化 `main` 并推送至 `https://github.com/LiuYang-2024/DevAudit.git` `main@b2f6e2a`；已注册至 Orca 仓库管理 `dda92eae-d346-4c66-a022-8e5594f1883b`）
- 当前阶段：**M1a 正式验收缺陷修复中（`item:102` · 暂缓放行，定向修复 D-01/D-02/D-03 后安排回归复测）**（首轮正式验收 `main@7abe737` 11/16 通过、3 项缺陷、2 项待补证，详见 `docs/m1a/M1a正式测试验收报告.md`）
- 当前有效设计基线：`docs/m1a/`（已冻结 `v0.3-M1a-frozen` 后端 4 文档 + 前端 2 文档 + 架构师预审与裁决单）+ `docs/baseline_v0.3/`（`00`–`11` 只读基线）+ `docs/design/prototype_stitch/`（已锁定 Stitch 极简亮白原型）
- 模型额度调度备注：用户本地具备 Gemini 与 Codex 共 3 个账号；如单账号额度不足，在安全检查点保留进度并切换至有余量账号接续（不记录任何账号凭证/密钥）
- 最近更新：2026-12-24

## 已完成
- 完成多轮需求澄清、独立核查 18 项复核、4 项核心决策拍板，收口产出 v0.3 基线文档集（`00`–`11`）并只读保留 v0.2 归档。
- 接收并锁定 Stitch 极简亮白视觉基线（P1 项目总览 + V2 双栏 P4/D1 Tokens）。
- 获用户 C 级正式批准立项为 `PROJ-003`（最高优先级），初始化本地隔离项目目录与远程 Git 关联。
- 完成 M1a 双端 6 份专业设计（后端 4 份独立文档 + 前端 2 份文档）、架构师一致性预审（`R-01`~`R-06`）、独立冻结前审查核实与最小修订闭环（`F-01`~`F-11` + `AC-16`/`AC-20` 验收口径）、跨文档自动化自检（SQLite 3.50.4 内存建表 15 表/15 索引及约束实测通过、JSON/链接/编号零错），**正式冻结为 `v0.3-M1a-frozen`**（`item:89` 结项）。

- 完成 M1a-S1 后端核心（`feat/m1a-s1-backend@e0961be`：`ENG-01` `lint-imports` 3 kept / 0 broken、Alembic 15 表/15 索引、`pytest` 68 passed、`devaudit eval E0-static` 7/7 达标且零误报/零泄露）与前端首波（`feat/m1a-fe-base@ddffbcb`：`tsc`/Vite `build`/零外部 CDN/26 单测全通过），零冲突合流至 `main` 并结项 `item:94`。
- 完成 M1a-S2 后端动态闭环（`feat/m1a-s2-backend@f389e75`：`ENG-01` 零违规、`pytest` 98 passed、`E0-static/E0/E1` 全部退出 0 且零误报/零泄露/正向 4/4/SEC-01 全过）与 M1a-S3 前端完整工作台（`feat/m1a-fe-workbench@4aa9722`：P4+D1/D2/P5/P6 全部完成、零 CDN、47 单测全通过），零冲突合流至 `main` 并结项 `item:97`。
- 完成 M1a-S4 单入口联调、CLI `scan/purge` 与安全演练收口（`feat/m1a-s4-integration@19ba1ee`：`ENG-01` 3 kept/0 broken、`pytest` 117 passed、前端零 CDN + 47 单测、`E0-static/E0/E1` 退出 0 且准确率 1.0/泄露 0、`devaudit serve` 真实托管 `frontend/dist` 与真实进程崩溃/未知写核对/`purge` 演练全过），零冲突合流至 `main` 并结项 `item:100`。

## 进行中
- **M1a 正式验收缺陷定向修复（`item:102`，基于 `docs/m1a/M1a正式测试验收报告.md`）**：
  - 架构师已就 `D-03` 出具 B 级统一裁决（严格离线时 `openapi_ref` 仅允许本地文件，禁止含回环在内的 HTTP(S) URL；非静态回环运行契约仍经 `OP-05` 独立探测）。
  - `AI应用开发`（`feat/m1a-qa-fix-be`）：修复 `D-01`（`OP-22` 证据角色错配，绑定并按确定性优先级选支撑发现的违规尝试）与 `D-02`（非 `verified_match` 构建下动态实跑发现严禁归因源码行号）。
  - `前端开发`（`feat/m1a-qa-fix-fe`）：修复 `D-03`（收紧 `domain.ts` 严格离线 URL 型 `openapi_ref` 校验与后端一致，兼容 `code_location=null`）。

## 待办
- 双端修复合流推送后，交回 **测试验收 Bot** 开展定向复测（验证 D-01/D-02/D-03 修复，补齐 AC-15 接收方真实变更与 AC-16 双标签页并发交互实证，回归门禁全部通过后呈报用户终验）。

## 阻塞事项
- 无。

## 待用户决策
- 无（当前双端正在独立 worktree 并行开发，完成后向用户汇报并继续推进）。

## 下一步
- 等待 `AI应用开发` 与 `前端开发` 交付 M1a-S1 与前端底座分支并核验自检证据。
