# DevAudit｜前端视觉基线与 Stitch 原型审校 v0.3

> **来源**：用户交付的 `stitch_minimal_white_ui_variations.zip`（已解压至 `./prototype_stitch/`）  
> **状态**：**✅ 已确认锁定为 M1 视觉基线（v0.3，原 v0.2 已归档于 `./archive_v0.2/`）**

---

## 一、压缩包内容盘点与 M1a / M1b 落地范围

| 目录 | 对应 PRD 页面 | 文件 | 评估与分期 |
| --- | --- | --- | --- |
| `p1/` | **P1 项目总览首页** | `code.html` + `screen.png` | ✅ **M1a-S3** 视觉定稿基线（极简亮白、无综合总分） |
| `v2_linear_split_pane/` | **P4+D1 双栏审查工作台** | `code.html` + `screen.png` | ✅ **M1a-S3** 视觉定稿基线（双栏分屏 + `J/K` 键盘流） |

### 其余页面落地约定（沿用同套 Design Tokens，不重画原型图）
- **M1a-S3 编码前先过低保真布局 + 五态映射评审的高交互页**：`P2`（输入向导 + `strict_offline` + 阻塞策略）、`P3`（模型 API 接入 + 纯本地声明 + 一键自检）、`P5`（计划修订保护 + 自定义预期对比 + 写操作警示 + 导出只读 `pytest`）；
- **M1a-S3 同步落地**：`P6`（报告头四档交付建议 + 双一致性 + 独立四计数 + 脱敏导出）、`D2`（单批隐私确认 + 可查看脱敏待发内容）、`D3`（重启后会话凭证补填）；
- **M1b 延展**：P3 白名单 CLI / 节点路由区、P6 历史对比、`P8` 评估中心 UI、`D4` `⌘K` 搜索。

---

## 二、已锁定的精确 Design Tokens（React + Tailwind 本地打包）

- **色彩**：画布 `#FFFFFF` ｜ 辅助底 `#FAFAFA` ｜ 标签底 `#F4F4F5` ｜ 描边 `#E4E4E7` ｜ 主墨 `#0F172A` ｜ 次墨 `#475569` / `#52525B` / `#71717A`；
- **四档单项语义色**：`pass` `#15803D/#F0FDF4` ｜ `fail_confirmed` `#BA1A1A/#FEF2F2` ｜ `insufficient_evidence` `#B45309/#FFFBEB` ｜ `needs_human_review` `#3730A3/#EEF2FF`；
- **项目级四档交付建议色**（沿用同色系、独立徽章区呈现）：`READY_TO_SHIP` 翠绿 ｜ `CONDITIONAL` 靛蓝 ｜ `UNDETERMINED` 琥珀 ｜ `BLOCKED` 绯红；
- **字体与图标**：`Afacad Flux` / `Instrument Sans` / `Source Code Pro` + 系统中文无衬线回退 + `tabular-nums`；图标与样式 **100% 本地打包**（严禁依赖 Google Fonts / Tailwind Play 外网 CDN，确保 `strict_offline` 模式可用）。

---

## 三、原型审校修正清单（v0.3 补齐 C6 同步项）

正式用 React + Tailwind 还原时，按以下 6 项统一校准（不改回模板味、不重画原型）：
1. **统一导航壳层**：全站统一使用 V2 左侧 `56px` 图标窄栏 + 顶部单行面包屑；
2. **状态枚举对齐**：`p1` 中 `STATIC_DONE` 改为 `REPORT_READY`（副文案注明“纯静态完成”）；P1 顶部待处理提示条同时支持 **`WAITING_PRIVACY`** 与 **`WAITING_HUMAN`**；
3. **口径防误导**：`v2` 中未检出显式鉴权的条目副标签由 `规范违规` 改为 **`待核实 · 证据不足`**，且 AI 候选条目明确标示 `AI 建议` + 三维 `EvidenceGuard` 校验态；
4. **执行引擎文案对齐（C6）**：原型按钮/提示中的 `执行 pytest` 统一改为 **`执行接口验证`**（并在 P5 单独提供 `导出已批准只读 pytest 套件` 按钮）；
5. **演示数据对齐（C6）**：工程内置演示项目 `demo-report-app` 数据严格对齐文档 08（10 条需求 `REQ-001`~`REQ-010`，`REQ-003` 为报表导出权限，`REQ-001` 为健康检查与公开公告），避免原型旧文案与靶场打架；
6. **细节补全**：代码块保留横向滚动防裁切；右侧人工复核区补齐必填理由输入框与 `report_revision` 提示；列表项增加 `Severity` 与独立 `阻塞` 微标签。

---

## 四、变更记录

- **2026-12-24（v0.3）**：补齐 C6 三处原型同步修正项（`pytest` 文案、演示数据对齐文档 08、P1 `WAITING_PRIVACY` 提示）与四档项目交付建议/五级严重度徽章口径。
- **2026-12-24（v0.2）**：历史版归档于 `./archive_v0.2/`。
