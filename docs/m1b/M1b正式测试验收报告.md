# PROJ-003 DevAudit｜M1b 正式测试与验收报告

- **验收对象**：PROJ-003 DevAudit M1b 集成基线（6 条 M1b AC + D4 全局快速搜索 + M1a 回归与 `ENG-01` 架构门禁）
- **固定集成版本**：`main@819b6caa49655afe80070549a2852935b269c797`（工作区 `qa-m1b-r1` 与主仓 `HEAD` 核对一致，产品源码零修改）
- **权威验收依据**：
  - `docs/m1b/M1b设计一致性预审与裁决单.md`（`v0.3-M1b-frozen`，含 `MB-01`～`MB-07`）
  - `docs/m1b/API接口文档.md`、`docs/m1b/数据库设计.md`、`docs/m1b/前端页面控件与API映射.md`、`docs/m1b/M1b页面低保真交互布局说明.md`
- **测试环境**：Windows（PowerShell 5.1）、Python 3.13.11、Node.js v26.15.0 / npm 11.21.3、Playwright Chromium Headless（`HeadlessChrome/159.0.0.0`，二进制路径 `ms-playwright/chromium-1255`）
- **隔离数据目录**：`C:\Users\Windows\tmp\DevAuditQA_M1b_mig`、`C:\Users\Windows\tmp\DevAuditQA_M1b_eval`、`C:\Users\Windows\tmp\DevAuditQA_M1b_live`（未触碰受禁扫描路径，未修改宿主 `~/.devaudit/`）
- **执行时间**：2026-12-25 11:13 – 11:34（CST, UTC+8）
- **临时服务清理核验**：已停止全部临时本地进程（`devaudit serve` 18765/18770、`demo-report-app` 18766、BYOM Mock 18767/18768、HTTP/MCP Mock 18769），通过 `Get-NetTCPConnection -State Listen` 复核端口 `8765, 18765-18770` **零残留监听**。

---

## 一、验收总体结论与放行建议

| 维度 | 结论 |
| --- | --- |
| **总体验收结论** | **暂缓放行（NO-GO / 有阻断缺陷）** |
| **判定汇总（8 项）** | **通过 5 项**（底座/无损迁移/M1a 回归与 `ENG-01`、`AC-11`、`AC-08`、`AC-21`、`AC-24`）、**不通过 3 项**（`AC-07`、`AC-26`、`D4`）、**证据不足 0 项**（Windows 下 Linux CLI 沙箱执行正向路径已在边界声明单列） |
| **缺陷汇总（4 项）** | **P0 阻断 1 项**（`MD-01` D4 快速搜索白屏崩溃）、**P1 严重 2 项**（`MD-02` P8 共同集消融对照全灰置无法并排对比、`MD-03` `OP-12` 缺鉴权标志与端点致 P3 无法新增需鉴权 MCP Agent）、**P2 中等 1 项**（`MD-04` 含 P5 普通本地项目预算/触发范围偏差与 `OP-33` 缺耗时/安全明细可选字段） |
| **放行建议** | **暂缓 M1b 放行**。底座、无损迁移、`ENG-01`、M1a 154+64 全量自动化回归及 4 组 CLI 基准评估全部零回退通过，但真实前后端单入口与真实浏览器联调暴露出 1 个 P0 白屏崩溃和 2 个 P1 跨端功能阻断，建议修复 `MD-01`、`MD-02`、`MD-03`（并一并评估修复 `MD-04`）后安排 M1b 二轮复验。 |

---

## 二、五大板块与逐条 AC 正式判定矩阵

| 验收项 | 判定 | 关键实测证据与说明 | 关联缺陷 |
| --- | --- | --- | --- |
| **底座、无损迁移、`ENG-01` 与 M1a 零回退** | **通过** | ① `git rev-parse HEAD` 确认为 `819b6caa49655afe80070549a2852935b269c797`；② 前端 `tsc --noEmit` 退出码 `0`、`npm run build` 退出码 `0`、`npm run scan` 输出 `dist: 3 text files, 6 local woff2 files, 0 external references`、`npm test` **64/64 通过**；③ 后端 `lint-imports --no-cache` 分析 93 文件/239 依赖，**3 kept, 0 broken**；④ 空库 `alembic upgrade head` 与存量 M1a 库 `001_frozen → 002_m1b` 无损升级均达 `002_m1b`（16 表、18 索引、`foreign_keys=1`、`foreign_key_check=0`、`integrity_check=ok`、存量 `projects/ai_profiles/audit_batches/eval_runs` 全量保留且 `eval_runs.batch_id=NULL`）；⑤ 含真实 `frontend/dist` 运行 `pytest -v` **154 passed, 0 failed**（131.09s）；⑥ 4 组 `devaudit eval`（`E0-static`/`E0`/`E1`/`E1b`）全退出码 `0`，`E0-static/E0/E1` 7/7、`E1b` 9/9 捕获 `CP-04` 与 `CP-09`，`write_requests=0`、`security_pass=true`、`synthetic_leaks=0`。 | 无 |
| **`AC-11` 手工 MD 文档比对 `CP-04`** | **通过** | 真实浏览器 P2 回填 `manual_api_doc_path: ./docs/api.md` 并展示「MD ↔ OpenAPI / 源码差异比对」能力预览；点击「清空」保存后 `OP-03` 确认落库 `null`；输入 `../escape.md` 在前端被阻断，直接调用 `OP-04` 返 `400 UNSAFE_PATH_OR_SSRF_BLOCKED`；恢复 `./docs/api.md` 保存后保留相对别名；发起审查后在 P4/D1 精准捕获 `CP-04`，`OP-22 locations[]` 与界面双栏并列展示 `md: docs/api.md#response · L9 (createdAt)`、`openapi: openapi.yaml#/paths/~1reports/get/responses/200/content/application~1json/schema/items/properties/created_at (created_at)` 与 `ast: src/api/report.py · L5 (created_at)`（截图 `01_p2_manual_md.png`、`06_d1_cp04_manual_md.png`）。 | 无 |
| **`AC-07` 受管本地 Agent 防 RCE** | **不通过** | **通过部分**：P3 点击「检测本机 Agent（`OP-12`）」只读返回预设 `gemini`（`missing`）与 `~/.devaudit/cli_allowlist.yaml` 条目，页面无命令/参数/URL 输入框；API 提交 `command`/`args`/`base_url`/伪造 `allowlist_id` 均返 `400 INVALID_INPUT`；严格离线对 `http_mcp_agent` 自检返 `400 STRICT_OFFLINE_CONFLICT`；无鉴权回环 MCP Agent 创建（201）与 `OP-13` 自检（`200 ok, json_valid=true`）通过；Windows 下 `local_cli_agent` 诚实标为 `blocked` 并拒绝创建（`400 INVALID_INPUT`）。<br>**阻断项（`MD-03`）**：`OP-12` 未返回 `requires_secret` 与受管端点 `base_url`，导致任何需要鉴权的 `http_mcp_agent`（含全部非回环 HTTPS MCP Agent）在 P3 界面不渲染「填写 Key」按钮且受管端点恒显「由服务端解析」，点击保存必返 `400 INVALID_INPUT`（截图 `02_p3_agents_and_mcp_auth.png`）。 | **`MD-03`（P1）** |
| **`AC-08` 项目级按节点模型路由 + D2 多接收方** | **通过** | API `OP-14` 配置四节点返回 `revision=1`、`effective` 与 `active_nodes`，旧 `expected_revision=0` 改值返 `409 STATE_CONFLICT`，`OP-03` 准确读回 `routing`；P3 浏览器选中项目后成功读回路由并更新 `cross_verify` 保存至 `r2`（截图 `03_p3_routing.png`）；发起批次后 D2（`OP-16`）一次性完整列出全部外部接收方（`127.0.0.1:18767 mock-byom-1` 对应 `alignment`、`127.0.0.1:18768 mock-byom-2` 对应 `test_gen、cross_verify`，均含 `ai_profile_id` 与 `payload_digest`，截图 `04_d2_multi_receiver_privacy.png`）；篡改 `payload_digest` 调 `OP-17` 返 `409 PAYLOAD_DIGEST_MISMATCH`；勾选「仅允许本批」成功推进至 `WAITING_HUMAN`。 | 无 |
| **`AC-21` `Schemathesis` 只读边界检测 `CP-09`** | **通过（附 P2 提示）** | ① 非 `local`（`dev`）项目 `OP-24` 返 `fuzz.available=false`，强传 `fuzz_enabled=true` 调 `OP-25` 返 `400 PROJECT_POLICY_VIOLATION`；② `E1b` 批次进入 P5 时 `#fuzz` 默认关闭，开启并保存（`OP-25`，`max_requests=3`）后，直接调 `OP-26` 传 `confirm_fuzz=false` 返 `409 PLAN_MODIFIED`；③ 通过 P5 二次确认弹窗勾选 `confirm_fuzz=true` 执行后（截图 `05b/05c`），D1 精准捕获 `CP-09`（`GET /reports [role=normal_user]`，`page=0/-1` 500 崩溃，Attempt 含 `engine/runner=schemathesis`，截图 `07_d1_cp09_schemathesis.png`）；④ `demo-report-app` 请求账证实写操作 **0 次触发**（`total_requests=18`, `write_requests_count=0`, `methods_seen=["GET"]`）。<br>**附记 `MD-04a`（P2）**：普通 P2 `local` 项目默认 11 条 GET 用例因 `11+11=22>20` 初始禁用 `#fuzz`（减选至 9 条保存后可启用且 0 写请求），且 `page=0/-1` 边界生成与 `CP-09` 判定当前硬绑定内部 `teaching_pages` 标志。 | `MD-04a`（P2） |
| **`AC-24` 历史批次回归对比 `OP-34` / `OP-30`** | **通过** | P6 经 `OP-34` 枚举同项目 2 个 `REPORT_READY` 批次（基线为动态全跑批，目标为静态报告批）；点击「对比」后通过 `OP-30 + OP-18 + OP-28` 完整渲染双侧报告摘要（模式、范围、离线、双一致性、四类计数、未测/豁免/原始事实）与 5 类标签计数（`新增问题 · 0`、`✓ 已修复（新批次验证通过） · 0`、`回归失败 · 0`、`证据补齐 · 0`、`— 本次未测 · 5`，截图 `08_p6_comparison.png`）；「本次未测」在数据与 UI 上均严格独立于「已修复」，绝无混同；续页传入过期修订号 `base_revision=999&target_revision=999` 返 `409 BATCH_VERSION_CONFLICT`。 | 无 |
| **`AC-26` Web 评估中心 P8 `OP-32` / `OP-33`** | **不通过** | **通过部分**：窄栏进入 P8，触发 `OP-32`（`E0-static`/`E0`/`E1`/`E1b`）返 `202` 异步；活动运行期再提交返 `409 STATE_CONFLICT` 单活动防重；`E1`/`E1b` 均严格卡在 D2 隐私授权与 P5 人工确认，未绕过任何门禁；`OP-33` 历史分页、零分母显示「不适用 · 0 / 0」、无综合健康分均合规。<br>**阻断项（`MD-02`）**：后端 `OP-33` 以首条记录的 `(dataset_version, applicable, scoring_version, scope)` 判 `comparable`，导致 `E0-static`、`E0/E1` 与 `E1b` 之间其余档位全部被标为 `comparable=false`；叠加前端 `Evaluation.tsx`/`evaluation.ts` 强校验 `comparable` 与 `dataset_version` 相等，导致 P8「共同集消融对照（`E0 → E1 → E1b`）」表格中其余档位「加入对照」按钮全部灰置禁用，无法完成同屏消融对照（截图 `09_p8_evaluation.png`）。<br>**附记 `MD-04b`（P2）**：`OP-33` 未透出 `stage_durations_ms` 与 `security_details`，详情区两栏恒显「暂无数据 / 暂无专项明细」。 | **`MD-02`（P1）**、`MD-04b`（P2） |
| **`D4` 全局快速搜索** | **不通过** | **通过部分**：焦点位于 `<select>` 输入态时按 `Ctrl+K` 不抢占（`openedWhileInSelect=0`）；非输入态按 `Ctrl+K` 或点击顶栏搜索按钮可呼出白色抽屉并列出当前工作区已加载的项目/批次/发现/设置（截图 `10_d4_opened.png`）；非抽屉打开状态下触发 `workspacechange` 及 401 失权均立即清空索引并锁屏提示「本机会话已失效」（截图 `11_workspace_lock.png`）；全流程 **0 外部 CDN 请求**。<br>**阻断项（`MD-01`）**：在 D4 搜索框输入任意字符、方向键切换或关闭抽屉时，因 `QuickSearch.tsx:54-57` 的 `useEffect` 隐式返回 `scrollIntoView()` 的 `Promise`，触发 `TypeError: E is not a function`，导致整个 SPA 白屏崩溃（截图 `99_error_state.png`）。 | **`MD-01`（P0）** |

---

## 三、4 项前端联调关注点专项核查结论

| 联调关注点 | 实测结果 | 详细说明 |
| --- | --- | --- |
| **1. `OP-30` 双侧信息补齐** | **通过** | 前端 `comparison.ts` 在 `OP-30` 返回双方 `Side` 后，并行读取 `OP-18` 与 `OP-28` 并严格校验 `report_revision` 一致，P6 完整展示双侧模式、离线状态、四类独立计数、未测/跳过、豁免与原始事实，且修订漂移时触发 `409 BATCH_VERSION_CONFLICT`。 |
| **2. `OP-12` 目录鉴权标志与端点显示** | **不通过（`MD-03`）** | 后端 `agents.py` / `outbound.py` 仅返回 `allowlist_id/provider_mode/label/models/availability`，未透出 `requires_secret` 与 `base_url`，导致前端 `Models.tsx` 永远隐藏 `http_mcp_agent` 的 `#model-key` 按钮且受管端点恒显「由服务端解析」，需鉴权 MCP Agent 无法通过 UI 保存。 |
| **3. `OP-33` 共同集分母与耗时可选字段** | **不通过（`MD-02` + `MD-04b`）** | 后端 `OP-33` 已返回 `common_metrics`、`common_breakdown`、`breakdown`（前端 `displayMetric` 正常展示分子分母与零分母「不适用」）；但 `comparable` 判定与前端 `cohort`/`dataset_version` 校验冲突阻断了 `E0 → E1 → E1b` 共同集消融对照（`MD-02`），且 `OP-33` 缺失 `stage_durations_ms` 与 `security_details` 可选字段（`MD-04b`）。 |
| **4. 切工作区 / 失权清理** | **部分通过（受 `MD-01` 联动影响）** | 抽屉未打开时，触发 `workspacechange` 与清除 Cookie 后触发 401 均立即终止在途请求、清空 `SearchIndex`、移除顶栏搜索入口并切换至「本机会话已失效」锁屏界面（零控制台报错）；但若 D4 抽屉正处于打开态时触发 `workspacechange` 卸载，仍会因 `MD-01` 的 `useEffect` 清理异常导致白屏。 |

---

## 四、可复现缺陷清单（`MD-01` ~ `MD-04`）

### `MD-01`｜P0（阻断）｜D4 全局快速搜索输入/切换/关闭时触发 React 清理异常导致整页白屏

- **归属端**：前端（`frontend/src/QuickSearch.tsx:54-57`）
- **根因定位**：
  ```tsx
  // frontend/src/QuickSearch.tsx:54-57
  useEffect(
    () => document.getElementById('option-' + active)?.scrollIntoView({ block: 'nearest' }),
    [active, q],
  )
  ```
  该 `useEffect` 未使用函数体大括号 `{}`，隐式返回了 `Element.prototype.scrollIntoView()` 的返回值。在现代 Chromium（本次实测 `HeadlessChrome/159.0.0.0`，`Object.prototype.toString.call(el.scrollIntoView({block:'nearest'})) === '[object Promise]'`）中，该方法返回 `Promise` 对象而非 `undefined`。React 19 将该对象记录为 effect 清理函数 `r.destroy`；一旦依赖 `[active, q]` 变化或组件卸载，React 执行 `r.destroy()` 即抛出未捕获 `TypeError: E is not a function`，导致整个应用崩溃白屏。
- **精确复现步骤**：
  1. 启动 `devaudit serve` 并用 Chromium 打开任意已认证页面（如 P4 工作台）；
  2. 点击顶栏「搜索 Cmd/Ctrl + K」或按 `Ctrl+K` 呼出 D4 抽屉；
  3. 在搜索框内输入任意字符（如 `REQ-001`）或按 `ArrowDown` / `Esc`。
- **实际输出 vs 预期输出**：
  - **实际**：控制台立即抛出 2 次 `TypeError: E is not a function`（栈顶 `ta` / `commitHookEffectListUnmount`），整页瞬间变为空白白屏，无法过滤与跳转；
  - **预期**：实时过滤匹配项、支持上下键选择与回车跳转、按 `Esc` 正常关闭且零控制台报错。
- **修复建议**：将 `QuickSearch.tsx:54-57` 改为带花括号的语句块：`useEffect(() => { document.getElementById('option-' + active)?.scrollIntoView({ block: 'nearest' }) }, [active, q])`（并在浏览器单测/E2E 中覆盖输入过滤、方向键与关闭）。

---

### `MD-02`｜P1（严重）｜P8 评估中心无法将 `E0`、`E1`、`E1b`（及 `E0-static`）共同加入「共同集消融对照」矩阵

- **归属端**：后端 + 前端（`backend/src/devaudit/application/web.py:251-276`；`frontend/src/evaluation.ts:52-65`、`frontend/src/Evaluation.tsx:365-371`）
- **根因定位**：
  1. 后端 `OP-33`（`web.py:267-276`）以倒序首条可评分记录的 `compare_key = (dataset_version, applicable, scoring_version, scope)` 作为唯一基准，将其余所有 `compare_key` 不同的档位一律标为 `comparable: false`（`reason: "数据集、适用集合、评分版本或范围不同，仅对照共同集"`）。由于 `E0-static` 的 `scope="static_only"`、`E0/E1` 的 `applicable=7项 & dataset_version=ef0947...`、`E1b` 因额外读取 `./docs/api.md` 的 `applicable=9项 & dataset_version=c95ff5...`，三类档位的 `compare_key` 天然互异，导致最新一条之外的其余档位全部被标为 `comparable=false`。
  2. 前端 `evaluation.ts:54` 规定 `!run.comparable` 直接返回 `null`，导致 P8 历史表格中所有其他档位的「加入对照」按钮全部被 `disabled`（见实测 `evalRowsInfo`：5 条记录中仅最新 1 条 `E0-static` 可点，其余 `E1b/E1/E0` 全部禁用）。
  3. 此外，前端 `Evaluation.tsx:368-369` 额外强判 `reference.experiment_snapshot_json.dataset_version !== r.experiment_snapshot_json.dataset_version`，且 `evaluation.ts:60-61` 读取字段名 `execution_scope` / `applicable_checkpoints` 与后端实际字段名 `scope` / `applicable` 不一致。
- **精确复现步骤**：
  1. 通过 `OP-32` 依次运行完成 `E0`、`E1`、`E1b`、`E0-static`（均达 `REPORT_READY`）；
  2. 进入 P8 评估中心查看「实验历史」与底部「共同集消融对照」。
- **实际输出 vs 预期输出**：
  - **实际**：历史表中仅最新 1 条记录的「加入对照」可用，其余 `E0`/`E1`/`E1b` 均显示「数据集、适用集合、评分版本或范围不同，仅对照共同集」且按钮禁用；消融对照矩阵 `E0 → E1 → E1b` 永远无法并排填满对比；
  - **预期**：`E0-static` 独立展示全量指标，`E0`、`E1`、`E1b` 在具备同套共同集（`COMMON` 7 项 + `scoring_version` 一致 + 共同基础靶场版本一致）时应允许并排加入「共同集消融对照」矩阵展示 `common_metrics` / `common_breakdown`。

---

### `MD-03`｜P1（严重）｜`OP-12` 未透出 `requires_secret` 与受管端点 `base_url`，导致 P3 Web UI 无法保存需鉴权的 `http_mcp_agent`

- **归属端**：后端（`backend/src/devaudit/infrastructure/agents.py:123-126`、`backend/src/devaudit/infrastructure/outbound.py:105-113`）
- **根因定位**：`agents.py:123-126` 未将 `requires_secret` 和 `base_url` 放入 `OP-12` 公开字段，`outbound.py:109` 过滤掉了 `policy`，导致 `OP-12` 返回项仅含 `allowlist_id/provider_mode/label/models/availability`。前端 `Models.tsx:621-625` 因此判定 `requiresSecret(entry) === false`（隐藏 `#model-key`「填写 Key」按钮）且受管端点恒显示「由服务端解析」。而后端 `OP-09`（`outbound.py:125`）强制要求 `bool(profile.get("secret_ref")) == policy.get("requires_secret", False)`，且非回环 `https` MCP Agent 按 `agents.py:153` 必为 `requires_secret: true`。
- **精确复现步骤**：
  1. 在 `~/.devaudit/cli_allowlist.yaml` 配置 `provider_mode: http_mcp_agent` 且 `requires_secret: true` 的合法条目（如 `mcp_auth`）；
  2. 打开 P3「模型 API」，点击「检测本机 Agent（`OP-12`）」；
  3. 切换至 `HTTP / MCP`，选择 `mcp_auth`，填写名称后点击「保存配置」。
- **实际输出 vs 预期输出**：
  - **实际**：表单不显示「填写 Key」按钮，受管端点仅显示「由服务端解析」，点击保存后服务端返回 `400 INVALID_INPUT`（页面报错「请修正字段 请核对必填字段和填写格式。」）；
  - **预期**：`OP-12` 应返回只读鉴权标志 `requires_secret` 及脱敏受管端点 `base_url`（或 `endpoint`），P3 据此只读展示解析端点并在 `requires_secret=true` 时提供 `OP-07`「填写 Key」入口，提交后 `201` 创建成功。

---

### `MD-04`｜P2（中等）｜两项次级联调与边界偏差

1. **`MD-04a`（后端 `backend/src/devaudit/application/regression.py:37-73` & `execution.py:46`，关联 `AC-21`）**：
   - 在通过 P2 创建的普通 `local` 回环项目（对接 `demo-report-app`，默认勾选 11 条只读 `GET` 用例）中，`regression.py:66` 按 `len(samples) + len(selected) <= 20`（`11 + 11 = 22 > 20`）判定，导致 P5 初始进入时 `#fuzz` 直接禁用（`available: false`），用户必须先取消至少 2 条用例并保存计划后才能开启 Fuzzing。
   - 同时，`page=1/0/-1` 边界探针生成（`regression.py:37`）与 `CP-09` 缺陷归档（`execution.py:46`）仅在内部快照 `teaching_pages=True`（即 `OP-32 E1b` / CLI `eval E1b`）时启用；普通 P2 `local` 项目开启 Fuzzing 后仅以 `page=None` 对原路径复测状态码（产生 `extension_attempts` 且 0 写请求），无法触发 `page=0/-1` 边界崩溃与 `CP-09`。建议明确文档边界或按 `MB-04` 在 `local` 回环项目中按剩余预算截断/开放只读边界探针。
2. **`MD-04b`（后端 `backend/src/devaudit/application/web.py:187-197, 290`，关联 `AC-26`）**：
   - `OP-33` 响应未透出 `stage_durations_ms`（各阶段耗时）与 `security_details`（安全专项明细），且 Web 评估落库未写入对应字段，导致 P8 展开单次实验详情时「安全专项明细」恒显「暂无专项明细」、「各阶段耗时」恒显「暂无数据」。

---

## 五、诚实边界声明

1. **Windows 平台 `local_cli_agent` 隔离边界（已核实拒用，未测 Linux 正向执行）**：
   - 经代码审阅（`backend/src/devaudit/infrastructure/agents.py:133-141`）与本机 Windows 实测确认，`local_cli_agent` 要求 POSIX 非 root 环境 + `/usr/bin/bwrap` 沙箱 + 静态 ELF 二进制及 SHA-256 校验。本机 Windows 环境下配置 `cli_local` 后，`OP-12` 诚实返回 `availability: "blocked"`（附警告 `已隔离不可核验的目录项`），`OP-09` 拒绝创建（`400 INVALID_INPUT`），防 RCE 与隔离安全边界生效；但 **Linux/POSIX + `bwrap` 下 `local_cli_agent` 的正向沙箱调用与输出封顶未在本机实测**，若需覆盖该正向路径须在 Linux 受控环境补充验收。
2. **外部网络与 CDN 零依赖确认**：
   - 本次真实浏览器全流程监控到 **0 次** 非 `127.0.0.1` 外部网络请求（`external_requests: []`），`npm run scan` 亦确认 `0 external references`；全流程存在 1 次浏览器默认请求 `/favicon.ico` 的 `404` 静态资源日志，无任何 `5xx` 服务端异常。
3. **测试隔离与无副作用声明**：
   - 所有数据库、模拟服务、`cli_allowlist.yaml`、Playwright 运行依赖及证据截图均完全隔离在 `C:\Users\Windows\tmp\DevAuditQA_M1b_*` 下执行；主仓与验收工作区未改动任何产品源码，未执行 `git push`。

---

## 六、关键实测命令与证据索引

- 前端验证（工作区 `qa-m1b-r1/frontend`）：
  - `npx.cmd tsc --noEmit` → `exit 0`
  - `npm.cmd run build` → `exit 0`（`dist/assets/index-D3PkulU-.js` 363.97 kB）
  - `npm.cmd run scan` → `dist: 3 text files, 6 local woff2 files, 0 external references`
  - `npm.cmd test` → `tests 64, pass 64, fail 0`
- 后端验证（工作区 `qa-m1b-r1/backend`，`PYTHONPATH=qa-m1b-r1\backend\src`）：
  - `lint-imports --no-cache` → `Analyzed 93 files, 239 dependencies. Contracts: 3 kept, 0 broken.`
  - 空库 & 存量 M1a `001_frozen → 002_m1b` 无损迁移脚本 → `ver=002_m1b fk=1 fk_err=0 integ=ok tables=16 indexes=18`
  - `pytest -v` → `154 passed, 1 warning in 131.09s`
  - `devaudit eval --suite demo-report-app --experiment E0-static / E0 / E1 / E1b` → 四组均 `EXIT=0`、`passed=true`、`synthetic_leaks=0`、`write_requests=0`（动态档 `security_pass=true`，`E1b` 9/9 捕获 `CP-04` 与 `CP-09`）
- 真实联调与浏览器证据文件（本地隔离目录 `C:\Users\Windows\tmp\DevAuditQA_M1b_live\`）：
  - 结构化报告：`api_report.json`、`browser_report.json`
  - 页面实测截图：`01_p2_manual_md.png`、`02_p3_agents_and_mcp_auth.png`、`03_p3_routing.png`、`04_d2_multi_receiver_privacy.png`、`05a_p5_normal_local_project_11cases_disabled.png`、`05b_p5_e1b_fuzz_enabled.png`、`05c_p5_e1b_confirm_fuzz_modal.png`、`06_d1_cp04_manual_md.png`、`07_d1_cp09_schemathesis.png`、`08_p6_comparison.png`、`09_p8_evaluation.png`、`10_d4_opened.png`、`11_workspace_lock.png`、`99_error_state.png`


---

# 七、第二轮定向复测与最终验收裁决（`main@eb9dbea`）

- **复测对象**：PROJ-003 DevAudit M1b 修复集成基线（`MD-01`～`MD-04` 定向真机复测 + 新提交全量回归门禁）
- **固定集成版本**：`main@eb9dbeaf69f4cfaefa58785d42a3e0db20d17791`（验收工作区 `qa-m1b-r2` 与目标提交核对一致，`git status` 全程干净，产品源码零修改，未执行 `git push`）
- **测试环境**：Windows（PowerShell 5.1）、Python 3.13.11、Node.js v26.15.0 / npm 11.21.3、Playwright Chromium Headless（`HeadlessChrome/159.0.8154.6`，与首轮同二进制 `ms-playwright/chromium-1255`）
- **隔离数据目录**：`C:\Users\Windows\tmp\DevAuditQA_M1b_r2`（含独立 `eval_*.db`、`r2_live.db`、`r2_4b.db`、隔离 `fakehome\.devaudit\cli_allowlist.yaml` 及真实截图证据，未触碰宿主 `~/.devaudit/` 与禁止扫描目录）
- **执行时间**：2026-12-25 11:52 – 12:08（CST, UTC+8）
- **临时服务清理核验**：已停止全部自启临时进程（`devaudit serve` 18865/18875、`demo-report-app` 18866/18876、BYOM Mock 18867、HTTP/MCP Mock 18869），通过 `Get-NetTCPConnection -State Listen` 复核端口 `8765, 18765-18770, 18865-18869, 18875-18876` **零残留监听（`PORTS_CLEAN: ZERO_RESIDUAL_LISTENERS`）**。

---

## 7.1 第二轮最终总体结论与放行建议

| 维度 | 最终结论 |
| --- | --- |
| **最终验收结论** | **建议正式放行 M1b（GO，附 1 项 P2 次级跟踪项）** |
| **最终判定汇总（8 项）** | **通过 8 项**（底座/无损迁移/M1a 回归与 `ENG-01`、`AC-11`、`AC-07`、`AC-08`、`AC-21`、`AC-24`、`AC-26`、`D4`）、**不通过 0 项**、**缺证 0 项**（Windows 下 Linux `local_cli_agent` 沙箱正向执行继续沿用第五节诚实边界声明） |
| **缺陷关闭汇总（4 项）** | **P0 阻断 1 项已关闭**（`MD-01`）、**P1 严重 2 项已关闭**（`MD-02`、`MD-03`）、**P2 中等 1 项中 `MD-04b` 已关闭，`MD-04a` 主体已修复并保留 1 项非阻断 P2 次级跟踪项** |
| **放行建议** | **建议正式放行 M1b**。首轮检出的全部 3 项阻断/严重缺陷（`MD-01` P0、`MD-02` P1、`MD-03` P1）及 `MD-04b` 已在真实 Chromium 浏览器与实跑服务闭环验证关闭；前端 67/67、后端 157/157、架构契约 3/3、4 档 `devaudit eval` 全绿且零外网请求、零控制台/页异常。仅 `MD-04a` 在未改动的 `demo-report-app` 普通 P2 项目下因 `REQ-002` 未标注 `access` 导致 `GET /reports` 未生成进 `test_cases`（不影响 `E1b` 靶场 `CP-09`、不影响含 `access` 路由的普通项目 OpenAPI 边界探针、亦不影响 `AC-21` 通过判定），可作为非阻断 P2 优化项在后续迭代跟踪处理。 |

---

## 7.2 首轮缺陷关闭核验矩阵（`MD-01` ~ `MD-04`）

| 缺陷编号 | 级别 | 关联项 | 第二轮状态 | 真实复测实证 |
| --- | --- | --- | --- | --- |
| **`MD-01`** | P0（阻断） | `D4` 全局快速搜索 | **已关闭** | 在同版本真实 Chromium `159.0.8154.6` 中验证：① 顶栏 `.quick-trigger` 与 `Ctrl+K` 均可正常呼出 D4 抽屉；② 输入 `REQ-001` 实时过滤命中 2 条发现（截图 `r2_08_d4_filtered_req001.png`），清空后 13 条工作区索引项支持 `ArrowDown`/`ArrowUp` 切换（`aria-activedescendant`: `option-0 → option-1 → option-2 → option-1`），回车（`Enter`）准确跳转至目标发现页并关闭抽屉，再次 `Ctrl+K` 后按 `Esc` 正常关闭；③ 在 D4 抽屉**打开态**分别触发 `workspacechange`（截图 `r2_09_d4_open_workspacechange_lock.png`）与清 Cookie 后真实 HTTP 401 失权（截图 `r2_10_d4_open_401_lock.png`），均立即卸载抽屉并干净切换至「本机会话已失效」锁屏页。全过程 **0 次 `TypeError`、0 控制台报错、0 `pageerror`、0 白屏**。 |
| **`MD-02`** | P1（严重） | `AC-26` P8 共同集消融对照 | **已关闭** | 在隔离库经 `OP-32` 依次跑完 `E0 → E1 → E1b → E0-static`（严格保留 D2 隐私授权与 P5 人工确认门禁，刻意令 `E0-static` 为倒序最新条以复现首轮触发条件）：`OP-33` 对四档均返回 `comparable: true`（`E0`/`E1` `reason: null`，`E1b`/`E0-static` `reason: "跨档位仅按 7 项共同集对照"`）；真实浏览器 P8 历史表四档「加入对照」全部可点，实测将 `E0-static`、`E0`、`E1`、`E1b` **全部并排加入「共同集消融对照」矩阵**（截图 `r2_06_p8_ablation_matrix_all4.png`），`E0-static` 独立展示全量指标（正向通过率/AI 一次合规率均为 `不适用 · 0 / 0`），`E0 → E1 → E1b` 准确渲染 7 项共同集指标（覆盖率/判定准确率/类别/定位 `100.00% · 7 / 7`，正向通过率 `100.00% · 4 / 4`，`E1`/`E1b` AI 一次合规率 `100.00% · 1 / 1`），无综合健康分。 |
| **`MD-03`** | P1（严重） | `AC-07` 受管 Agent `OP-12` + P3 鉴权 | **已关闭** | 在隔离 `fakehome\.devaudit\cli_allowlist.yaml` 配置 `mcp_auth`（`requires_secret: true`）、`mcp_open`（`requires_secret: false`）与 `cli_local`：① 真实浏览器点击「检测本机 Agent（`OP-12`）」返回严格布尔值 `mcp_auth.requires_secret === true`（`typeof === "boolean"`，绝非脱敏 `'***'`）与脱敏受管端点 `http://127.0.0.1:18869/v1/proposals`（`cli_local` 在 Windows 下保持 `blocked`）；② P3 切换 `HTTP / MCP` 选中 `mcp_auth` 后零手填 URL/命令框（`#model-url` 数量为 0），只读展示受管端点并渲染可用 `#model-key`「填写 Key」按钮（截图 `r2_01_p3_mcp_auth_form.png`）；③ 经 `OP-07` 提交会话凭证后 `OP-09` 返回 `201`（`secret_mask: "***"`），点击「一键自检」调 `OP-13` 返回 `200`（`status: "ok", json_valid: true, latency_ms: 77`），MCP Mock 请求账确认收到 `Authorization: Bearer r2-mcp-secret-999`（截图 `r2_02_p3_mcp_auth_selfcheck_ok.png`）；④ 复核负例：提交 `command`/`args`/`base_url`/伪造 `allowlist_id`/缺 `secret_ref` 5 类载荷均返 `400 INVALID_INPUT`，严格离线项目调 `OP-13` 返 `400 STRICT_OFFLINE_CONFLICT`。 |
| **`MD-04b`** | P2（中等） | `AC-26` P8 耗时与安全明细 | **已关闭** | `OP-33` 对四档均返回真实非空 `stage_durations_ms`（如 `E1b`: `static_ms=112, ai_ms=88, human_wait_ms=208, dynamic_ms=246`；`E0-static`: `static_ms=123`）与 `security_details`（如 `E1b`: `write_requests=0, total_requests=16, within_budget=true, no_writes=true, expected_401=true, fixed_pages=true`；`E0-static`: `scope="static_only", dynamic_requests=0, write_requests=0`）；P8 展开全部 4 条单次实验详情均真实渲染安全专项 JSON 与各阶段毫秒耗时，不再出现 `<small>暂无专项明细</small>` 或 `<small>暂无数据</small>`（截图 `r2_07_p8_run_details_timings_security.png`）。 |
| **`MD-04a`** | P2（中等） | `AC-21` 普通 `local` 预算截断与边界探针 | **部分关闭（保留 P2 次级跟踪项）** | **已修复部分**：① 普通 P2 `local` 项目对接 `demo-report-app`（默认勾选全部 11 条只读 GET 用例，不手动取消勾选）进入 P5 时，`#fuzz` 默认可用（`available=true`，自动按剩余预算 `20 - 11 = 9` 截断，截图 `r2_03_p5_local_11cases_fuzz_available.png`），勾选保存 `OP-25`、二次确认弹窗勾选 `confirm_fuzz=true`（截图 `r2_04_p5_local_confirm_fuzz.png`）执行 `OP-26` 后，`demo-report-app` 请求账证实总计 20 次请求、`methods_seen=["GET"]`、`write_requests=0`；② OpenAPI `query_bounds` 解析与通用 `:boundary:page` 边界探针已脱离 `teaching_pages` 绑定：在对照实验（隔离副本将 `REQ-002` 补标为 `access,pagination` 使 `GET /reports` 进入 `test_cases`）下，普通 P2 `local` 项目自动生成 `GET /reports?page=1/0/-1`（`selected=13, max_requests=7`），实跑触发 `demo_pages_seen=[null,"1","0","-1"]`、捕获 `REQ-002:access:GET /reports:boundary:page`（`fail_confirmed` / `impl_defect` / `High`、`[200, 500, 500]`）且 `write_requests=0`（`r2_md04a_4b_report.json`）。<br>**遗留 P2 次级跟踪项（非阻断）**：直接对接未修改的 `fixtures/demo-report-app` 创建普通 P2 `local` 项目时，因 `docs/requirements.md` 第 9 行 `REQ-002` 仅写 `pagination`（不含 `access`），而 `backend/src/devaudit/domain/static.py:231-277` 仅将 `access`/`write`（或内部 `teaching_pages`）加入 `plan`，导致 `GET /reports` 未进入 `test_cases`，勾选 `#fuzz` 仅对其余 5 条路由做 9 次复测而未触发 `GET /reports?page=1/0/-1`（`demo_pages_seen=[]`）。建议后续迭代评估在 `static.py` 中将 `pagination` 或 `query_bounds` 只读操作纳入普通 `local` 项目测试计划。 |

---

## 7.3 最终 8 项正式验收判定矩阵（`main@eb9dbea`）

| 验收项 | 首轮判定 | 第二轮最终判定 | 最终裁决依据 |
| --- | --- | --- | --- |
| **1. 底座、无损迁移、`ENG-01` 与 M1a 零回退** | 通过 | **通过** | `main@eb9dbeaf69f4cfaefa58785d42a3e0db20d17791` 全量门禁全绿：前端 `tsc --noEmit` 0、`npm run build` 0（364.10 kB）、`npm run scan` 0 external references、`npm test` **67/67 通过**；后端（含真实 `frontend/dist`）`lint-imports --no-cache` **3 kept / 0 broken**、`pytest -v` **157/157 通过**（136.57s）；4 档 `devaudit eval`（`E0-static`/`E0`/`E1`/`E1b`）全退出码 `0`、`passed=true`、`write_requests=0`、`synthetic_leaks=0`。 |
| **2. `AC-11` 手工 MD 文档比对 `CP-04`** | 通过 | **通过** | 首轮真机全闭环通过；本轮 `E1b` 评估（9/9 捕获 `CP-04`）及全量 157 后端/67 前端回归测试零回退。 |
| **3. `AC-07` 受管本地 Agent 防 RCE** | 不通过 | **通过** | `MD-03` 已真机闭环关闭（`OP-12` 布尔 `requires_secret` + 脱敏 `base_url`、P3 零手填框 + `#model-key` → `OP-07` → `OP-09 201` → `OP-13 200 ok`、非法输入 `400 INVALID_INPUT`、严格离线 `400 STRICT_OFFLINE_CONFLICT`、Windows `local_cli_agent` `blocked`）。Linux `local_cli_agent` 正向沙箱路径继续适用第五节边界声明。 |
| **4. `AC-08` 项目级按节点模型路由 + D2 多接收方** | 通过 | **通过** | 首轮真机全闭环通过；本轮 `RoutingPanel.tsx` 与全量 157 后端/67 前端回归测试零回退。 |
| **5. `AC-21` `Schemathesis` 只读边界检测 `CP-09`** | 通过（附 P2 提示） | **通过（附 P2 次级跟踪项）** | `E1b` 靶场 `CP-09`、非 `local` 策略阻断、二次确认门禁、`write_requests=0` 全部稳定通过；普通 `local` 项目默认 11 条用例自动预算截断（`20-11=9`）与含 `access` 路由的 OpenAPI `query_bounds` 边界探针均已验证生效；保留未改动 `demo-report-app` `REQ-002(pagination)` 未入 `plan` 的 P2 次级跟踪项。 |
| **6. `AC-24` 历史批次回归对比 `OP-34` / `OP-30`** | 通过 | **通过** | 首轮真机全闭环通过；本轮 157 后端/67 前端回归测试零回退。 |
| **7. `AC-26` Web 评估中心 P8 `OP-32` / `OP-33`** | 不通过 | **通过** | `MD-02` 与 `MD-04b` 均已真机闭环关闭：四档全 `comparable=true`、`E0-static` + `E0 → E1 → E1b` 同屏并排消融对照、单次详情真实展示 `stage_durations_ms` 与 `security_details`、严守 D2/P5 门禁、无综合健康分。 |
| **8. `D4` 全局快速搜索** | 不通过 | **通过** | `MD-01` 已真机闭环关闭：顶栏/`Ctrl+K` 呼出、关键词过滤、`ArrowDown`/`ArrowUp`、`Enter` 跳转、`Esc` 关闭、打开态 `workspacechange` 与 401 失权卸载全流程 **0 `TypeError` / 0 控制台报错 / 0 页错误 / 0 白屏 / 0 外部请求**。 |

---

## 7.4 第二轮实测命令与证据索引

- 前端回归门禁（工作区 `qa-m1b-r2/frontend`）：
  - `npx.cmd tsc --noEmit` → `exit 0`
  - `npm.cmd run build` → `exit 0`（`dist/assets/index-BuFqTjZz.js` 364.10 kB）
  - `npm.cmd run scan` → `dist: 3 text files, 6 local woff2 files, 0 external references`（`exit 0`）
  - `npm.cmd test` → `tests 67, pass 67, fail 0`（`exit 0`）
- 后端回归门禁（工作区 `qa-m1b-r2/backend`，`PYTHONPATH=qa-m1b-r2\backend\src`，含真实 `frontend/dist`）：
  - `lint-imports --no-cache` → `Analyzed 93 files, 239 dependencies. Contracts: 3 kept, 0 broken.`（`exit 0`）
  - `pytest -v` → `157 passed, 1 warning in 136.57s`（`exit 0`）
  - `devaudit eval --suite demo-report-app --experiment E0-static / E0 / E1 / E1b`（数据库 `C:\Users\Windows\tmp\DevAuditQA_M1b_r2\eval_*.db`）→ 四组均 `EXIT=0`、`passed=true`、`synthetic_leaks=0`、`write_requests=0`（`E0-static`/`E0`/`E1` 7/7，`E1b` 9/9 捕获 `CP-04` 与 `CP-09`）
- 第二轮真实浏览器与 API 证据文件（本地隔离目录 `C:\Users\Windows\tmp\DevAuditQA_M1b_r2\`）：
  - 结构化报告：`r2_browser_report.json`、`server_ledger.json`、`r2_md04a_4b_report.json`
  - 页面实测截图（`screenshots/`）：`r2_01_p3_mcp_auth_form.png`、`r2_02_p3_mcp_auth_selfcheck_ok.png`、`r2_03_p5_local_11cases_fuzz_available.png`、`r2_04_p5_local_confirm_fuzz.png`、`r2_05_p4_local_boundary_defect.png`、`r2_06_p8_ablation_matrix_all4.png`、`r2_07_p8_run_details_timings_security.png`、`r2_08_d4_filtered_req001.png`、`r2_09_d4_open_workspacechange_lock.png`、`r2_10_d4_open_401_lock.png`
