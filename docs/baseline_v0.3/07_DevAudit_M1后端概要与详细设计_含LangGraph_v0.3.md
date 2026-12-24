# DevAudit｜M1 后端分层与 LangGraph 工作流详细设计（含安全、恢复与裁决引擎）v0.3

> **状态**：详细设计讨论稿 v0.3（原 v0.2 已归档于 `./archive_v0.2/`；**未立项、未建仓、未写代码、未执行测试**）  
> **ADR-070 / ADR-072 对齐**：本文件为立项前详细设计讨论稿；正式立项进入专业设计阶段时，按 `ADR-070` 拆分为《后端概要设计.md》与《后端详细设计.md》。

---

## 一、后端四层架构与 `ENG-01` 自身分层门禁

```text
api (FastAPI 路由 / 本地鉴权与 Host·Origin 守卫 / SSE / SPA 静态托管)
  ↓
application (纯 Python 业务服务 / 端口 / <30 行薄壳 LangGraph 节点)
  ↓
domain (Verdict Engine / 三维 EvidenceGuard / 四档交付建议表 / 脱敏规则 / 离线守卫)
  ↑
infrastructure (SQLite+Alembic / 凭证池 / AST+有效 OpenAPI / 异步 httpx+pytest 导出 / BYOM·BYOA / 脱敏报告)
```

- **自身分层门禁 `ENG-01`（M1a-S1 起启用）**：仓库自带 `backend/.importlinter`，强制 `api → application → domain` 单向依赖且禁止 `api` 直连 `infrastructure.db`（与 M3 目标项目分层检查 `AC-12` 严格区分）。
- **单入口托管与口令安全**：`devaudit serve` 监听 `127.0.0.1`、托管本地打包的 SPA 静态资源（排除 `/api/*`）；启动生成一次性兑换码，浏览器换取 `HttpOnly + SameSite=Strict` Cookie 后立刻重定向清 URL 参数，**明文口令绝不写入持久日志**。

---

## 二、LangGraph 状态分离、副作用隔离与恢复设计（A1 + A2 + A3）

### 2.1 轻量 `AuditState` 与 ADR-072 退出路径
- SQLite 业务表为唯一事实源；`AuditState` **仅存纯 JSON 轻量编排字段**（严禁 `set`、业务大对象或明文凭证）：
  `batch_id, project_id, mode, strict_offline, ai_mode, current_stage, privacy_decision, human_action, confirm_mutating, degraded_warnings, error_code`。
- 每个 LangGraph 节点仅为 <30 行薄壳，调用 `application/services/` 中的纯 Python 服务；随时可零改动业务逻辑退回原生 Python 状态机。

### 2.2 纯 `interrupt()` 门禁节点（防 LangGraph 恢复重跑副作用）
- `privacy_consent_gate` 与 `human_review_gate` 为**纯暂停节点**（节点内零 HTTP 请求、零外部写库副作用）；
- 真正的外部模型调用位于 `privacy_consent_gate` 之后的 `ai_analyze_and_gen` 节点；真正的动态 HTTP 执行位于 `human_review_gate` 之后的 `execute_dynamic` 节点。

### 2.3 `OP-26` 先预检后单事务切换流程（彻底修复 A1 / A2）
```text
1. 查 idempotency_keys：若该 key 曾成功受理，直接返回原成功响应；瞬时 409 预检失败不写幂等锁定。
2. 只读校验 audit_batches：status == WAITING_HUMAN 且 version == expected_version。
3. 按 action 分支：
   ├─ static_only_report：跳过写操作与目标凭证预检 → 置 REPORT_GENERATING → 同步/异步生成完整报告并落盘 → 确认可读后置 REPORT_READY。
   └─ run_dynamic：
        a) 校验 plan_revision == expected_plan_revision 且服务端重算 plan_digest 匹配（不匹配返 409 PLAN_MODIFIED）；
        b) 服务端重算所选用例风险（HTTP 方法 + 副作用标记），核对项目安全策略（如 prod 禁止项优先，违者返 400 PROJECT_POLICY_VIOLATION）；
        c) 若含写操作且 confirm_mutating != true，返 400 MUTATING_CONFIRM_REQUIRED；
        d) 核对所有 selected 用例涉及认证角色的 secret_ref 是否可解析，缺失返 409 SECRET_REAUTH_REQUIRED（保持 WAITING_HUMAN，出站 0 次）；
        e) 【单个 SQLite 事务】写 approval_records + 置 status = DYNAMIC_TESTING + version+1 + 批量插入 PENDING 的 execution_attempts + 写 idempotency_keys；
        f) 事务提交成功后，异步唤醒 LangGraph 从 human_review_gate 进入 execute_dynamic。
```
> 若进程恰在步骤 e 提交后、步骤 f 唤醒前崩溃，服务启动恢复器扫描 `status == DYNAMIC_TESTING` 且存在 `PENDING` 尝试的批次并自动续跑（或对残留 `DISPATCHING` 转 `UNKNOWN_OUTCOME`），彻底消除挂起孤儿批次。

---

## 三、逐用例执行引擎、崩溃恢复与 401 分类熔断（A3 + B4）

1. **逐用例状态机（`execution_attempts`）**：
   - 发请求前落盘 `DISPATCHING`（记录 `dispatched_at`）；收到响应或异常后落盘终态（`PASSED / PASSED_CUSTOM / ASSERTION_FAILED / NETWORK_ERROR / CIRCUIT_BROKEN / CANCELLED`）；
   - **崩溃恢复铁律**：服务重启巡检发现残留 `DISPATCHING` → 统一置为 **`UNKNOWN_OUTCOME`**；**凡 `is_mutating == true` 的操作严禁自动重发**，在报告中标为阻塞级 `needs_human_review` 交人工核对。
2. **安全取消（`OP-20`）**：设置取消标志，立即停止派发剩余 `PENDING` 用例并置 `CANCELLED`；等待宽限期（如 3 秒，待联调确认）让已在途请求记录结果，不假装撤回已发出的网络请求。
3. **预期 401 与凭证异常 401 分类熔断（修复 B4）**：
   - 仅当 **`actual_status == 401` 且 `401 not in expected_statuses` 且 `role != "anonymous"`** 时，才计入该认证角色的连续异常 401 计数；
   - 同一认证角色连续达到阈值（默认 2 次）时，仅熔断**该角色**剩余未派发用例（标 `CIRCUIT_BROKEN`），其他角色正常执行，且报告明示未验证范围；
   - 匿名用例或负向用例预期 `401` 返回 `401` 记为 `PASSED`，绝不触发熔断。
4. **结构化响应体断言（A5）**：不仅断言 `status_code`，同时校验 `content_type`、`json_path` 字段值与 `body_contains / body_not_contains`，防“HTTP 200 内嵌业务错误码/登录页”误判通过。
5. **路径参数与 `OP-27` 导出**：路径参数按精确参数名或 `(METHOD, path, param_name)` 绑定，缺参用例标 `SKIPPED_MISSING_PARAM`；`OP-27` 默认仅导出已批准且只读的用例 + `${ENV_VAR}` 占位符。

---

## 四、独立 `Verdict Engine` 与三维 `EvidenceGuard`（A5 + B5 + C4）

1. **五层分离**：`AI 候选建议` → `三维 EvidenceGuard（path_valid / symbol_aligned / evidence_support）` → `逐用例执行结果（含 PASSED_CUSTOM 隔离）` → `单项四档结论（+ Severity + is_blocking + evidence_scope）` → `项目级四档交付建议（P1→P4 显式匹配 + 异常兜底 UNDETERMINED）`。
2. **有效 OpenAPI 契约解析（B5）**：解析器合并顶层 `security` 与操作级覆盖，识别显式状态码、`4XX` 与 `default`，再按项目 `contract_rules_path` 给出确定性判断；缺项目文档规范时不武断判 `fail_confirmed`。
3. **构建与契约双一致性采集（A4）**：
   - `build_manifest_json` 分开记录 `build_consistency`（仅可信构建指纹匹配且 `git_dirty=false` 才为 `verified_match`；`git_dirty=true` 单独记录脏文件数，不单独判 `mismatch_detected`）与 `contract_consistency`（本地契约 vs 运行时 `/openapi.json` 路由/Schema 摘要）；
   - 非 `verified_match` 构建下，动态结果独立呈现为运行证据，禁止直接归因到具体源码行号。

---

## 五、全出口脱敏、严格离线守卫与清理机制（A6 + C2）

- **统一 `Sanitizer` 覆盖全出口**：所有入库 JSON、应用日志、`batch_events` SSE、异常堆栈、HTML/MD 报告与 `pytest` 导出包均走同一脱敏器清洗密钥/Token/Cookie/敏感头，并对二进制响应仅留摘要。
- **出站 HTTP 统一守卫**：`strict_offline == true` 时在启动与每次出站前强制按 5 类通信规则校验（允许自身前后端、本机回环待测服务、用户显式声明纯本地的回环模型；阻断 CLI/MCP/代理与一切远程地址）；所有出站关闭自动重定向。
- **`devaudit purge`**：提供按批次或保留天数一键清理本地脱敏载荷、事件日志与临时快照的 CLI 命令。

---

## 六、待验证清单（留待编码与 M1a 实测确认，不阻塞设计）

- [ ] 本机加密凭证库具体选型（`keyring` 调 Windows 凭据管理器 vs 本地加密文件，会话内存模式 M1a 先行兜底）。
- [ ] 默认超时、重试次数、取消宽限期秒数及 401 熔断连续窗口阈值（M1a-S2 靶场实测校准）。
- [ ] M1b `gemini` CLI 实际安装后的非交互参数与输出捕获细节。
- [ ] M2 嵌入式向量库二选一（Chroma vs `sqlite-vec`）。

---

## 七、变更记录

- **2026-12-24（v0.3）**：重构 `OP-26` 先预检后单事务顺序与纯 `interrupt()` 节点（A1/A2）；补齐 `execution_attempts` 崩溃 `UNKNOWN_OUTCOME` 恢复与 401 分类熔断（A3/B4）；建立独立 `Verdict Engine`、三维 `EvidenceGuard`、双一致性采集与严格离线五类通信守卫；列出待验证清单遵循 YAGNI。
- **2026-12-24（v0.2）**：历史版归档于 `./archive_v0.2/`。
