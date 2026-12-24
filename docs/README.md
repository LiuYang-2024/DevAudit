# PROJ-003 DevAudit｜项目文档总导航与版本清单

> 遵循 `ADR-070`（接口先行与后端独立四文档交付）与 `ADR-071`（需求功能分层与业务场景追溯）维护。  
> **最后更新**：2026-12-24

## 一、项目状态与治理入口

| 文件 | 用途 | 版本/状态 |
| --- | --- | --- |
| [../PROJECT_STATUS.md](../PROJECT_STATUS.md) | `PROJ-003` 项目级当前阶段、进行中任务与门禁状态 | 2026-12-24 · M1a 专业设计 |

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

## 四、M1a 专业设计交付清单（进行中 · 未冻结）

| 责任 Bot | 目标交付文件 | 规范要求 | 当前状态 |
| --- | --- | --- | --- |
| AI应用开发 | `./m1a/后端概要设计.md` | ADR-070 独立交付 | 设计中 |
| AI应用开发 | `./m1a/后端详细设计.md` | ADR-070 独立交付（含状态机/恢复/幂等/Verdict Engine） | 设计中 |
| AI应用开发 | `./m1a/API接口文档.md` | ADR-070 唯一技术契约（`OP-01`~`OP-33` 含字段/示例/错误码） | 设计中 |
| AI应用开发 | `./m1a/数据库设计.md` | ADR-070 独立交付（SQLite DDL/索引/迁移/脱敏） | 设计中 |
| 前端开发 | `./m1a/前端页面控件与API映射.md` | 页面/菜单/控件/`OP-xx`/五态/数据流映射 | 设计中 |
| 前端开发 | `./m1a/P2_P3_P5低保真交互布局说明.md` | 补齐未出图三页交互，沿用 Stitch Tokens，不重画大图 | 设计中 |
| 测试验收 | （延后至 M1a 全量开发集成后统一启动） | 用户 2026-12-24 确认选项 A：设计期先由架构师对照 `11_AC清单` 把关，暂不派测试 Bot | 待 M1a 集成完成 |
