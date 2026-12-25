# PROJ-003 DevAudit｜项目文档总导航与版本清单

> 遵循 `ADR-070`（接口先行与后端独立四文档交付）与 `ADR-071`（需求功能分层与业务场景追溯）维护。  
> **最后更新**：2026-12-25

## 一、项目状态与治理入口

| 文件 | 用途 | 版本/状态 |
| --- | --- | --- |
| [../PROJECT_STATUS.md](../PROJECT_STATUS.md) | `PROJ-003` 项目级当前阶段、进行中任务与门禁状态 | 2026-12-25 · 已正式验收结项收官（M1a～M4 + 收官交付包全通过） |

## 二、需求与总体架构基线（v0.3 收口）

目录：`./baseline_v0.3/`（同步自讨论收口基线 v0.3，作为 M1a 专业设计的权威输入）：
- [00_README_文档索引与讨论进度.md](./baseline_v0.3/00_README_文档索引与讨论进度.md)
- [01_DevAudit_需求与功能模块讨论稿_v0.3.md](./baseline_v0.3/01_DevAudit_需求与功能模块讨论稿_v0.3.md)
- [02_外部用户接入与输入字段规范_v0.3.md](./baseline_v0.3/02_外部用户接入与输入字段规范_v0.3.md)
- [03_模型与本地Agent接入设计_BYOM_BYOA_v0.3.md](./baseline_v0.3/03_模型与本地Agent接入设计_BYOM_BYOA_v0.3.md)
- [04_技术适用性评估与全量C架构蓝图_v0.3.md](./baseline_v0.3/04_技术适用性评估与全量C架构蓝图_v0.3.md)
- [05_DevAudit_前端原型交付PRD_v0.3.md](./baseline_v0.3/05_DevAudit_前端原型交付PRD_v0.3.md)
- [06_DevAudit_API契约与数据模型草案_v0.3.md](./baseline_v0.3/06_DevAudit_API契约与数据模型草案_v0.3.md)
- [07_DevAudit_M1后端概要与详细设计_含LangGraph_v0.3.md](./baseline_v0.3/07_DevAudit_M1后端概要与详细设计_含LangGraph_v0.3.md)
- [08_DevAudit_微型靶场样本与评估基准设计_v0.3.md](./baseline_v0.3/08_DevAudit_微型靶场样本与评估基准设计_v0.3.md)
- [09_DevAudit_前端视觉基线与原型审校_v0.3.md](./baseline_v0.3/09_DevAudit_前端视觉基线与原型审校_v0.3.md)
- [10_DevAudit_立项确认与M1准入清单_v0.3.md](./baseline_v0.3/10_DevAudit_立项确认与M1准入清单_v0.3.md)
- [11_DevAudit_AC验收标准清单_v0.3.md](./baseline_v0.3/11_DevAudit_AC验收标准清单_v0.3.md)

## 三、视觉基线参考（已锁定）

- `./design/prototype_stitch/`：Stitch 极简亮白原型参考（`p1/` 项目总览 + `v2_linear_split_pane/` 双栏工作台）

## 四、M1a 专业设计冻结基线（`v0.3-M1a-frozen` · 已正式冻结）

| 责任 Bot | 目标交付文件 | 规范要求 | 当前状态 |
| --- | --- | --- | --- |
| AI项目架构师 | [./m1a/M1a设计一致性预审与裁决单.md](./m1a/M1a设计一致性预审与裁决单.md) | 对照 15 条 M1a AC + `ENG-01` 预审、`R-01`~`R-06` 与冻结前闭环 `F-01`~`F-11` | 已冻结（`v0.3-M1a-frozen`） |
| AI应用开发 | [./m1a/后端概要设计.md](./m1a/后端概要设计.md) | ADR-070 独立交付（`v0.3-M1a-frozen`） | 已冻结（`v0.3-M1a-frozen`） |
| AI应用开发 | [./m1a/后端详细设计.md](./m1a/后端详细设计.md) | ADR-070 独立交付（`v0.3-M1a-frozen`） | 已冻结（`v0.3-M1a-frozen`） |
| AI应用开发 | [./m1a/API接口文档.md](./m1a/API接口文档.md) | ADR-070 唯一已冻结技术契约（`v0.3-M1a-frozen`） | 已冻结（`v0.3-M1a-frozen`） |
| AI应用开发 | [./m1a/数据库设计.md](./m1a/数据库设计.md) | ADR-070 独立交付（15 表 15 索引 DDL，`v0.3-M1a-frozen`） | 已冻结（`v0.3-M1a-frozen`） |
| 前端开发 | [./m1a/前端页面控件与API映射.md](./m1a/前端页面控件与API映射.md) | 页面/菜单/控件/API/五态映射（`v0.3-M1a-frozen`） | 已冻结（`v0.3-M1a-frozen`） |
| 前端开发 | [./m1a/P2_P3_P5低保真交互布局说明.md](./m1a/P2_P3_P5低保真交互布局说明.md) | 三张高交互页线框，沿用 Stitch Tokens（`v0.3-M1a-frozen`） | 已冻结（`v0.3-M1a-frozen`） |
| 测试验收 | [./m1a/M1a正式测试验收报告.md](./m1a/M1a正式测试验收报告.md) | S1~S4 全量开发集成完成后统一启动，独立覆盖 15 条 M1a AC + `ENG-01` | 16/16 全部通过，用户已正式验收通过（`item:102` 结项） |

## 五、M1b 增量设计冻结基线（`v0.3-M1b-frozen` · 已验收通过）

| 责任 Bot | 目标交付文件 | 规范要求 | 当前状态 |
| --- | --- | --- | --- |
| AI项目架构师 | [./m1b/M1b设计一致性预审与裁决单.md](./m1b/M1b设计一致性预审与裁决单.md) | 对照 6 条 M1b AC（`AC-07/08/11/21/24/26`）预审与 `MB-01`~`MB-07` 裁决 | 已冻结（`v0.3-M1b-frozen`） |
| AI应用开发 | [./m1b/后端概要设计.md](./m1b/后端概要设计.md) | ADR-070 M1b 增量概要（100% 兼容 M1a） | 已冻结（`v0.3-M1b-frozen`） |
| AI应用开发 | [./m1b/后端详细设计.md](./m1b/后端详细设计.md) | ADR-070 M1b 增量详细设计 | 已冻结（`v0.3-M1b-frozen`） |
| AI应用开发 | [./m1b/API接口文档.md](./m1b/API接口文档.md) | ADR-070 M1b 增量契约（开放 `OP-12/14/30/32/33` + `OP-34`） | 已冻结（`v0.3-M1b-frozen`） |
| AI应用开发 | [./m1b/数据库设计.md](./m1b/数据库设计.md) | ADR-070 M1b `002_m1b` 无损迁移设计（新增 `ai_routing`） | 已冻结（`v0.3-M1b-frozen`） |
| 前端开发 | [./m1b/前端页面控件与API映射.md](./m1b/前端页面控件与API映射.md) | M1b 增量控件/API/五态映射（含 P8 与 D4） | 已冻结（`v0.3-M1b-frozen`） |
| 前端开发 | [./m1b/M1b页面低保真交互布局说明.md](./m1b/M1b页面低保真交互布局说明.md) | M1b 增量线框（沿用 Stitch Tokens） | 已冻结（`v0.3-M1b-frozen`） |
| 测试验收（Gemini Neon High 独立验收 Worker） | [./m1b/M1b正式测试验收报告.md](./m1b/M1b正式测试验收报告.md) | M1b 全量合流后统一启动，独立覆盖 6 条 M1b AC + D4 + M1a 回归 | 8/8 全部通过，用户已正式验收通过（`item:113` 结项） |

## 六、M2 增量设计冻结基线（`v0.3-M2-frozen` · 已验收通过）

| 责任角色 | 目标交付文件 | 规范要求 | 当前状态 |
| --- | --- | --- | --- |
| AI项目架构师 | [./m2/M2设计一致性预审与裁决单.md](./m2/M2设计一致性预审与裁决单.md) | 对照 `AC-13`/`AC-14` 预审与 `M2-D1`～`M2-D5` 裁决 | 已冻结（`v0.3-M2-frozen`） |
| 后端设计（Gemini Neon High） | [./m2/后端概要设计.md](./m2/后端概要设计.md) | ADR-070 M2 增量概要（100% 兼容 M1a+M1b，零重型组件） | 已冻结（`v0.3-M2-frozen`） |
| 后端设计（Gemini Neon High） | [./m2/后端详细设计.md](./m2/后端详细设计.md) | ADR-070 M2 增量详细设计（AST 分块/BM25/NetworkX/E2/E3） | 已冻结（`v0.3-M2-frozen`） |
| 后端设计（Gemini Neon High） | [./m2/API接口文档.md](./m2/API接口文档.md) | ADR-070 M2 增量契约（开放 `OP-31`，扩展 `OP-02～04/14～18/22/32～33`） | 已冻结（`v0.3-M2-frozen`） |
| 后端设计（Gemini Neon High） | [./m2/数据库设计.md](./m2/数据库设计.md) | ADR-070 M2 `003_m2` 无损迁移（18 表 / 21 索引 + `findings` 双重封顶 CHECK） | 已冻结（`v0.3-M2-frozen`） |
| 前端设计（Gemini Neon High） | [./m2/前端页面控件与API映射.md](./m2/前端页面控件与API映射.md) | M2 增量控件/API/五态映射（P7/P2/D1/D2/P8/D4，纯本地 SVG 零 CDN） | 已冻结（`v0.3-M2-frozen`） |
| 前端设计（Gemini Neon High） | [./m2/M2页面低保真交互布局说明.md](./m2/M2页面低保真交互布局说明.md) | M2 增量线框（沿用 Stitch Tokens） | 已冻结（`v0.3-M2-frozen`） |
| 正式测试验收（Gemini Neon High） | [./m2/M2正式测试验收报告.md](./m2/M2正式测试验收报告.md) | 按选项 A 于 M2 全量合流集成后统一启动，覆盖 `AC-13`/`AC-14`、`E2`/`E3` 与 M1a+M1b 回归 | Round 2 5/5 全部通过，用户已正式验收通过（`item:116` 结项） |

## 七、M3 增量设计冻结基线（`v0.3-M3-frozen` · 已验收通过）

| 责任角色 | 目标交付文件 | 规范要求 | 当前状态 |
| --- | --- | --- | --- |
| AI项目架构师 | [./m3/M3设计一致性预审与裁决单.md](./m3/M3设计一致性预审与裁决单.md) | 对照 `AC-12`/`AC-22`/`AC-18(M3)` 与 `E4` 预审及 `M3-D1`～`M3-D5` 裁决 | 已冻结（`v0.3-M3-frozen`） |
| 后端设计（Gemini Neon High） | [./m3/后端概要设计.md](./m3/后端概要设计.md) | ADR-070 M3 增量概要（100% 兼容 M1a+M1b+M2，遵循 ADR-072 薄壳） | 已冻结（`v0.3-M3-frozen`） |
| 后端设计（Gemini Neon High） | [./m3/后端详细设计.md](./m3/后端详细设计.md) | ADR-070 M3 增量详细设计（AST 分层/Playwright E2E/多 Agent 盲审/`E4`） | 已冻结（`v0.3-M3-frozen`） |
| 后端设计（Gemini Neon High） | [./m3/API接口文档.md](./m3/API接口文档.md) | ADR-070 M3 增量契约（新增只读 `OP-35`，扩展 `OP-02～04/14～18/21～22/24～26/32～33`） | 已冻结（`v0.3-M3-frozen`） |
| 后端设计（Gemini Neon High） | [./m3/数据库设计.md](./m3/数据库设计.md) | ADR-070 M3 `004_m3` 无损迁移（19 表 / 23 索引 + `findings` 四源封顶 CHECK） | 已冻结（`v0.3-M3-frozen`） |
| 前端设计（Gemini Neon High） | [./m3/前端页面控件与API映射.md](./m3/前端页面控件与API映射.md) | M3 增量控件/API/五态映射（P2/P3/D2/P5/D1/P8，零 CDN & 零综合分） | 已冻结（`v0.3-M3-frozen`） |
| 前端设计（Gemini Neon High） | [./m3/M3页面低保真交互布局说明.md](./m3/M3页面低保真交互布局说明.md) | M3 增量线框（沿用 Stitch Tokens） | 已冻结（`v0.3-M3-frozen`） |
| 正式测试验收（独立只读 QA · R2 Codex `gpt-6.3-astra`） | [./m3/M3正式测试验收报告.md](./m3/M3正式测试验收报告.md) | 按选项 A 于 M3 全量合流集成后统一启动，覆盖 `AC-12`/`AC-22`/`AC-18(M3)`、`E4` 与 M1a+M1b+M2 回归 | Round 2 6/6 全部通过，用户已正式验收通过（`item:119` 结项） |

## 八、M4 收官增量设计冻结基线（`v0.3-M4-frozen` · 已验收通过）

| 责任角色 | 目标交付文件 | 规范要求 | 当前状态 |
| --- | --- | --- | --- |
| AI项目架构师 | [./m4/M4设计一致性预审与裁决单.md](./m4/M4设计一致性预审与裁决单.md) | 对照 M4 四大场景预审与 `M4-D1`～`M4-D5` 裁决 | 已冻结（`v0.3-M4-frozen`） |
| 后端设计（Codex `gpt-6.3-astra`） | [./m4/后端概要设计.md](./m4/后端概要设计.md) | ADR-070 M4 收官增量概要（100% 兼容 M1a～M3） | 已冻结（`v0.3-M4-frozen`） |
| 后端设计（Codex `gpt-6.3-astra`） | [./m4/后端详细设计.md](./m4/后端详细设计.md) | ADR-070 M4 详细设计（精确签名/声明式换取/黑盒加固/`devaudit blind`） | 已冻结（`v0.3-M4-frozen`） |
| 后端设计（Codex `gpt-6.3-astra`） | [./m4/API接口文档.md](./m4/API接口文档.md) | ADR-070 M4 增量契约（新增 `OP-36/37/38`，扩展 `OP-02～04/07/15/18/21～23/28～29`） | 已冻结（`v0.3-M4-frozen`） |
| 后端设计（Codex `gpt-6.3-astra`） | [./m4/数据库设计.md](./m4/数据库设计.md) | ADR-070 M4 `005_m4` 无损迁移（20 表 / 25 索引 + `memory_rules` + `human_reviews` 重建） | 已冻结（`v0.3-M4-frozen`） |
| 前端设计（Codex `gpt-6.3-astra`） | [./m4/前端页面控件与API映射.md](./m4/前端页面控件与API映射.md) | M4 增量控件/API/五态映射（P2/P5/D1/记忆抽屉/P6/P7/P8，零 CDN & 零综合分） | 已冻结（`v0.3-M4-frozen`） |
| 前端设计（Codex `gpt-6.3-astra`） | [./m4/M4页面低保真交互布局说明.md](./m4/M4页面低保真交互布局说明.md) | M4 增量线框（沿用 Stitch Tokens） | 已冻结（`v0.3-M4-frozen`） |
| 正式测试验收（独立只读 QA · Codex `gpt-6.3-astra`） | [./m4/M4正式测试验收报告.md](./m4/M4正式测试验收报告.md) | 按选项 A 于 M4 全量合流集成完成后统一启动，覆盖 6 大收官验收项与真机 Chromium 校验 | Round 1 6/6 全部通过（0 缺陷），用户已正式验收通过（`item:122` 结项） |

## 九、最终项目交付包与成果汇报（`docs/delivery/` · 已正式验收结项收官）

| 交付类别 | 交付文件 | 说明 | 当前状态 |
| --- | --- | --- | --- |
| 最终交付检查清单 | [./delivery/PROJ-003_DevAudit_最终交付检查清单.md](./delivery/PROJ-003_DevAudit_最终交付检查清单.md) | 对照团队模板与 `ADR-070`/`ADR-071` 逐项核对，含不适用项与已知限制 | 用户已正式确认验收通过，结项收官（`item:123`） |
| 管理层成果汇报 PPT | [./delivery/DevAudit_管理层成果汇报.pptx](./delivery/DevAudit_管理层成果汇报.pptx) | 11 页 16:9 原生可编辑，含真实界面截图与实测质量闭环图 | 已校验推送（PowerPoint 逐页检查通过） |
| 技术团队成果汇报 PPT | [./delivery/DevAudit_技术团队架构与质量汇报.pptx](./delivery/DevAudit_技术团队架构与质量汇报.pptx) | 13 页 16:9 原生可编辑，含架构图、迁移、安全、测试增长与 7 档消融图 | 已校验推送（PowerPoint 逐页检查通过） |
| 用户使用说明 | [./delivery/用户使用说明.md](./delivery/用户使用说明.md) | 原生安装、Web/CLI 实操、故障恢复、离线盲测与无密钥环境变量模板 | 已校验推送 |
| 图表数据与口径说明 | [./delivery/图表数据与素材口径说明.md](./delivery/图表数据与素材口径说明.md) | 全部图表/截图来源、版本、测试条件、统计口径与复现脚本说明 | 已校验推送 |
| 源文件与可视化资产 | `./delivery/assets/` | 5 张 1440×900 真实截图、4 张 300 DPI 图表、`chart_data.json` 与 `generate_deliverables.py` | 已校验推送（密钥扫描 0 命中） |
