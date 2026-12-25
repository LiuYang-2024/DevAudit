# DevAudit M3｜前端页面控件与 API 映射

> **状态**：`v0.3-M3-frozen · 已冻结`  
> PROJ-003 DevAudit · 2026-12-25 · `main@f34b53f` · 承接 [M1b 前端映射](../m1b/前端页面控件与API映射.md)、[M2 前端映射](../m2/前端页面控件与API映射.md)、[M3设计一致性预审与裁决单](M3设计一致性预审与裁决单.md) 与 [M3 API 接口文档](API接口文档.md)，配套 [M3 页面低保真交互布局说明](M3页面低保真交互布局说明.md)。

---

## 一、全站显示、安全与工程红线

沿用 Stitch 极简亮白 Tokens（白底 `#FFFFFF`、辅助底 `#FAFAFA`、边线 `#E4E4E7`、正文 `#0F172A`）与 56px 左侧图标窄栏，**100% 本地打包零 CDN**，零新增一级侧边栏页面。路径省略 `/api/v1`。严禁展示绝对根路径、明文凭证/Cookie/Token 或综合健康分。

- **防 `MD-01` React `useEffect` 铁律**：严禁在 `useEffect` 中使用箭头函数隐式返回 DOM 方法或 Promise（如 `useEffect(() => dialog.showModal(), ...)`）；所有 `useEffect` 必须使用块级函数体，仅返回 `undefined` 或同步清理函数（预览 `OP-35` 截图生成的 `ObjectURL` 必须在 `useEffect` 清理函数中调用 `URL.revokeObjectURL` 防内存泄露）。
- **草稿防丢失铁律（继承 `M2QA-01`）**：P2 页面执行快捷路由修正或 `409` 刷新时，保留用户尚未保存的非敏感表单草稿，不静默冲刷用户输入。
- **`OP-35` 截图预览安全**：前端使用同源 `fetch('/api/v1/batches/{bid}/e2e-artifacts/{aid}', { credentials: 'same-origin', cache: 'no-store' })` 校验状态并转本地 `Blob` 展示（或受认证同源 `<img>` 配合 `onError` 降级处理），绝不拼写明文令牌到 URL 查询串。

---

## 二、操作控件与 API 映射表（R03.04 / R06.04 / R05.04 / R08.02 · AC-12 / AC-18 / AC-22）

| 入口与使用者 | 控件与前置条件 | 调用 API | 输入载荷 / 参数 | 输出、状态与页面联动 | 追溯 |
|---|---|---|---|---|---|
| **P2 步骤 2「材料与运行」**（项目配置者） | ①「目标项目分层配置（`.importlinter`）」路径输入框 + `[清空]`；②「前端 E2E 根地址（可选）」输入框（非纯静态模式可见，留空复用 `base_url`） | `OP-03` 回填；`OP-02` 创建 / `OP-04` 保存全量 `Config` | `linter_config_path?: S~`、`frontend_url?: S~` | 失焦即时校验相对路径 / 回环地址格式；`mode=="blackbox"` 隐藏或禁用 `.importlinter` 输入；`mode=="static_only"` 隐藏 `frontend_url` | `R03.04` `R06.04` `AC-12` `AC-22` |
| **P2 步骤 3「策略与核对」· M3 增量开关组**（项目配置者） | ① `linter_enabled` 开关（默认关）；② `e2e_config` 开关 + 核心路由清单增删表 + 可选登录表单选择器组（`login_path` / `account_label` / `role` / `username_selector` / `pass_field_selector` / `submit_selector` / `success_path_prefix`）+ 截图开关 + 超时秒；③ `cross_verify_config` 开关（默认关）+ 独立视角开关 + 候选上限 | `OP-03` 回填；`OP-02` / `OP-04` 保存全量 `Config`；冲突时可选调 `OP-14 PUT /ai-routing` 解除 `cross_verify` 外部路由 | `linter_enabled`、`e2e_config`、`cross_verify_config` | `blackbox`/无源码禁开 `linter_enabled`；`static_only` 禁开 `e2e_config.enabled`；`prod` 环境禁用 `login_flow` 并行内提示；`ai_provider_mode=="disabled"` 禁开 `cross_verify`；右侧能力预览同步显示启用项，仅影响新批次 | `R03.04` `R06.04` `R05.04` `AC-12/18/22` |
| **P3 模型与节点路由页**（项目配置者） | `OP-14` 表格中 `cross_verify` 行点亮「M3 生效」状态徽章，支持绑定独立模型/Agent、继承主模型或选 `disabled` 跳过 | `OP-14 PUT /ai-routing` | `project_id`、`expected_revision`、`routes`（含 `cross_verify`） | 保存后刷新 `OP-03`；若项目 `strict_offline=true` 过滤禁用非 `declared_strict_local` 候选；`409` 重读路由并保留提示 | `R05.04` `AC-18` |
| **P4/D2 隐私确认弹窗**（批次授权人） | 批次 `WAITING_PRIVACY` 展示待发清单、接收方与节点标签 | `OP-16` → `OP-17`（`K`） | 同 M2；识别 `receivers[*].nodes` 中的 `"cross_verify"` 与 `categories` 中的 `"linter_summary"` | 明确披露发往 `cross_verify` 节点的接收主机、模型与脱敏分片数，标注「已预冻结，执行中不改包体」；选 `[改用确定性检查]` 跳过 `alignment` 与 `cross_verify`（外发 `0`），保留分层检查与已核准 E2E | `R05.04` `AC-18` |
| **P5 动态计划与人工核准页**（复核人） | 新增「Playwright 前端 E2E 探测」折叠/独立卡片：展示 `e2e.available` 状态、目标地址、探针勾选表（明确区分「只读页面渲染」与「受控登录主流程」，无写探针）与 `[确认包含 E2E 探测]` 复选框 | `OP-24` 读取；`OP-25 PUT /batches/{bid}/test-cases`（`K`）保存；`OP-26 POST /batches/{bid}/resume`（`K`）恢复执行 | `OP-25`: `e2e_enabled`、`e2e_probe_ids`；`OP-26`: `confirm_e2e`（须与已保存计划一致） | Playwright 缺失时显示清晰灰态降级提示与安装指引，不阻断 API 用例保存与执行；修改 E2E 勾选后刷新 `plan_revision` / `plan_digest` 并清除旧确认；`409 SECRET_REAUTH_REQUIRED` 弹 D3 补填对应角色凭证；`409 PLAN_MODIFIED` 刷新对照草稿不自动覆盖 | `R06.04` `AC-22` |
| **P4/D1 证据详情抽屉**（复核人） | 查看发现详情时按来源条件渲染三个新区块：①「目标分层违规链（`deterministic_linter`）」；②「Playwright E2E 证据与脱敏截图（`dynamic_playwright`）」+ `[查看大图]`；③「多 Agent 交叉复核意见（`cross_verify`）」 | `OP-22 GET /findings/{finding_id}`；点击或加载未清理截图调 `OP-35 GET /batches/{bid}/e2e-artifacts/{aid}` | `finding_id`；`batch_id` + `artifact_id` | ① 展示契约名、类型、`source → target` 导入链、精确相对路径:行号、语句与 `ignored_imports_count`；② 展示缺陷标签、脱敏控制台/页面/接口错误摘要与经 `OP-35` 加载的脱敏 PNG 缩略图/灯箱（`purged=true` 显示已清理占位）；③ 展示共识/质疑/补充/冲突徽章、各代理脱敏依据与常驻「交叉复核仅作参考，不作终裁」提示 | `R03.04` `R06.04` `R05.04` `AC-12/18/22` |
| **P8 评估中心 · `E4` 启动与全量消融矩阵**（管理员/学习者） | ① 实验档位下拉与历史筛选新增 `E4`；② 共同集矩阵扩展至 `E0→E4`；③ 新增「M3 全量专项与 Token 性价比对照表」 | `OP-32 POST /eval/runs`（`K`）、`OP-33 GET /eval/runs`（`L`） | `experiment: E0-static \| E0 \| E1 \| E1b \| E2 \| E3 \| E4`、`ai_profile_id?`、`strict_offline?` | 主矩阵继续锁定 7 项共同集同口径直比 `E0→E4`；M3 专项表独立展示 `m3_metrics`（含分子/分母）与 `cost_comparison`（AI 总调用、交叉复核调用、Prompt/Completion/Total Tokens、`tokens_per_extra_finding`、分阶段耗时 `linter_ms`/`cross_verify_ms`/`e2e_ms`）；零分母或缺失 Token 统一标「不适用」，绝无综合健康分 | `R08.02` `AC-12/18/22` |

---

## 三、全部新增 / 扩展区域五态与错误恢复矩阵

通用规则：加载中锁同组写按钮并用 `AbortController` 丢弃过期响应；`400` 聚焦首个错误控件并保留非敏草稿；`401` 中止请求、清敏感视图与 D4 索引并切重认证；`403` 清空受限内容并锁按钮；`404` 移除过期缓存并诚实提示；`409` 重读权威状态后由人工重新确认，严禁自动重提；`504`/网络异常先刷新核对，不盲目重发。

| 新增 / 扩展区域 | 加载（Loading） | 空态（Empty） | 成功（Success） | 失败（Error） | 无权（401 / 403） |
|---|---|---|---|---|---|
| **P2 M3 开关与前端/分层配置区** | 随 `OP-03` 加载禁编辑，保留骨架 | 历史项目无 `m3_config` 回填默认全关；空路由列表提示「点击添加核心只读路由」 | 保存成功回显标准化相对路径、回环地址与右侧能力预览，保留未变草稿 | `400 UNSAFE_PATH_OR_SSRF_BLOCKED` / `PROJECT_POLICY_VIOLATION` / `STRICT_OFFLINE_CONFLICT` 聚焦对应字段并给出一键建议；`409` 重读不冲刷未保存草稿 | 隐藏全部配置草稿并锁保存按钮 |
| **P5 Playwright E2E 核准卡片** | 随 `OP-24` 加载禁用勾选与提交 | ① `e2e.available=false`：灰态展示缺失原因与 `pip install 'devaudit[e2e]' && playwright install chromium` 指引，不锁 API 计划；② 未启 E2E 或 0 探针：折叠提示「本批未配置前端 E2E 探测」 | 展示只读/登录探针清单、勾选联动更新 `plan_digest` 提示，须显式勾选 `confirm_e2e` 方可启动 | `409 PLAN_MODIFIED` 刷新对照草稿差异并清旧确认；`409 SECRET_REAUTH_REQUIRED` 唤起 D3 补凭证；`400` 行内定位不合规探针 | 清空目标地址与探针清单，禁用核准按钮 |
| **D1 分层 / E2E 截图 / 交叉验证区块** | `OP-22` 加载骨架；截图预览单独显示 `1280×720` 灰底加载占位 | 未涉及对应证据源时折叠隐藏该区块；`purged=true` 截图位显示「脱敏截图已随 `purge` 清理，结论与摘要已保留」 | 分别渲染分层导入链、脱敏错误摘要 + 经 `OP-35` 拉取的脱敏 PNG（可开灯箱预览，退出自动 `revokeObjectURL`）、交叉复核冲突标识与「不作终裁」徽章 | `OP-22` 失败保留列表并提供 `[重试]`；单张 `OP-35` 返回 `404` 时仅该图显示「截图不可见或已清理」并保留文字证据 | 清空代码摘录、截图 Blob 与复核正文 |
| **D2 `cross_verify` 外发披露区** | 随 `OP-16` 加载骨架 | 未启用 `cross_verify` 或已走本地模型时不渲染额外节点标签 | 接收方表清晰标出 `cross_verify` 节点、主机、模型与总分片数，展示 `payload_digest` 前缀与下载入口 | `409 PAYLOAD_DIGEST_MISMATCH` 清除决定并提示从第 1 页重新核对 | 关闭预览并清空脱敏分片 |
| **P8 `E4` 与 M3 性价比矩阵** | 锁 `[启动实验]`，历史表与三张矩阵展示骨架 | 未勾选 `E4` 记录时 M3 专项表提示「勾选 `E4` 可比记录查看分层、E2E、交叉验证与 Token 性价比对照」；缺失 Token 或零分母单元格标「不适用」 | 启动展示 `run_id`/`batch_id` 与门禁入口；同屏展示 `E0→E4` 共同集矩阵、M2 专项表与 M3 专项/Token 耗时对比表 | `400` 聚焦模型/档位选择器；`409` 或超时锁定并刷新 `OP-33` 核对，不自动重发 | 锁启动并清历史、指标与成本表 |
