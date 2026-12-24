# DevAudit｜AI 软件项目审查与验收平台

> **Project ID**：`PROJ-003`  
> **当前阶段**：M1a 专业设计阶段（契约评审与设计冻结前，尚未进入业务编码）

## 简介

**DevAudit** 是面向开发者的本地软件项目审查与验收工作台（Web 平台 + CLI 内核）。  
首版（**M1a**）聚焦核对需求文档、Python/FastAPI 源码或 OpenAPI 契约，经用户自带模型 API（或纯确定性规则模式）生成可人工核准的接口用例，在安全边界内实跑取证，输出已核验的代码/文档位置、脱敏执行记录、四档单项结论与四档项目交付建议。

## 文档导航

- 项目当前状态：[PROJECT_STATUS.md](./PROJECT_STATUS.md)
- 文档总索引与版本清单：[docs/README.md](./docs/README.md)
- 需求与架构冻结前基线（v0.3）：[docs/baseline_v0.3/00_README_文档索引与讨论进度.md](./docs/baseline_v0.3/00_README_文档索引与讨论进度.md)
- 已锁定 Stitch 视觉基线参考：[docs/design/prototype_stitch/](./docs/design/prototype_stitch/)

## 安全声明

本仓库为公开仓库，**严禁提交任何真实 API Key、测试账号 Token、`.env`、本地 SQLite 数据库或私密项目资料**。
