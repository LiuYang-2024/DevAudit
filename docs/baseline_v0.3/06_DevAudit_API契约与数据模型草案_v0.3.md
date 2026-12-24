# DevAudit｜API 契约与数据模型草案 v0.3

> **状态**：讨论草案 v0.3（原 v0.2 已归档于 `./archive_v0.2/`；**未冻结、未立项、未编写业务代码**）  
> **ADR-070 拆分说明**：本文件为立项前综合契约草案，已统一全部枚举、状态转换表、操作编号 `OP-01`~`OP-33` 与错误码。**正式立项进入 M1a 专业设计阶段时，将严格按 `ADR-070` 拆分为 4 份独立文档交付**：《后端概要设计.md》《后端详细设计.md》《API接口文档.md》《数据库设计.md》。

---

## 一、统一核心枚举（全项目唯一口径）

```text
ProjectMode:            whitebox | blackbox | static_only
Environment:            local | dev | staging | prod
BatchStatus:            DRAFT | READY | STATIC_SCANNING | WAITING_PRIVACY | AI_ANALYZING | WAITING_HUMAN | DYNAMIC_TESTING | REPORT_GENERATING | REPORT_READY | CANCELLED | FAILED
Verdict:                pass | fail_confirmed | insufficient_evidence | needs_human_review
DeliveryRecommendation: READY_TO_SHIP | CONDITIONAL | BLOCKED | UNDETERMINED
Severity:               Critical | High | Medium | Low | Info
EvidenceSupport:        supported_by_fact | contradicted_by_fact | unverified_semantic
BuildConsistency:       verified_match | user_declared_only | unverifiable | mismatch_detected
ContractConsistency:    verified_match | unverifiable | mismatch_detected
FindingCategory:        doc_missing | impl_defect | test_insufficient | rule_violation | contract_mismatch | unverified
EvidenceSource:         deterministic_ast | deterministic_openapi | deterministic_md_diff | deterministic_linter | code_rag | graph_rag | llm_proposal | dynamic_httpx | dynamic_schemathesis | dynamic_playwright | human_review
AiProviderMode:         disabled | byom_api | local_cli_agent | http_mcp_agent
AiNodeType:             embedding | alignment | test_gen | cross_verify
ExecStatus:             PENDING | DISPATCHING | PASSED | PASSED_CUSTOM | ASSERTION_FAILED | NETWORK_ERROR | CIRCUIT_BROKEN | CANCELLED | SKIPPED_MISSING_CRED | SKIPPED_MISSING_PARAM | UNKNOWN_OUTCOME
```

---

## 二、本地单机安全协议（所有 `/api/v1/*` 共用）

1. **网络监听与认证**：默认仅监听 `127.0.0.1`；启动生成一次性兑换码，浏览器打开后换取 `HttpOnly + SameSite=Strict` 会话 Cookie 并立即重定向去除 URL 参数，**明文口令不落持久日志**；CLI 可传 `X-DevAudit-Token`（免浏览器 `Origin` 头）。
2. **防 CSRF / DNS Rebinding / SSRF**：校验 `Host`（仅允许本机回环端口）与浏览器非 GET 请求 `Origin`；所有出站 HTTP 拒绝云元数据 IP 并默认 `follow_redirects=False`（或逐跳重校白名单）。
3. **防 RCE 与防任意文件读取**：Web API 严禁直接写入任意可执行 shell 命令（M1b 自定义 CLI 仅只读引用本机 `~/.devaudit/cli_allowlist.yaml`）；`source_dir` 规范化后拒绝系统敏感目录（`~/.ssh`, `~/.aws`, `C:\Windows`, `/etc` 等）。
4. **凭证与脱敏铁律**：模型凭证与目标测试凭证分离管理；**任何表、日志、SSE、异常文本、导出的 HTML/MD/`pytest` 包与 LangGraph Checkpointer 均严禁包含明文密钥**。

---

## 三、核心数据模型草案（SQLite 表结构，预留 PostgreSQL 迁移）

| 表名 | 阶段 | 核心字段（草案） | 说明 |
| --- | --- | --- | --- |
| `projects` | M1a | `id`, `name`, `mode`, `environment`, `strict_offline`, `blocking_policy_json`, `description`, `workspace_id`, `created_at`, `updated_at` | 项目隔离单元与项目级阻塞策略 |
| `project_inputs` | M1a | `id`, `project_id`, `version_ref`, `source_dir`, `requirements_path`, `openapi_ref`, `contract_rules_path`, `manual_api_doc_path`, `arch_doc_path`, `linter_config_path`, `test_records_path`, `frontend_url`, `exclude_globs_json`, `base_url`, `allowed_methods_json`, `sample_vars_json`, `auth_profiles_meta_json` | 当前项目配置（凭证仅存 `secret_ref` 与角色元数据） |
| `ai_profiles` | M1a | `id`, `label`, `provider_mode`, `preset_type`, `base_url`, `declared_strict_local`, `model_name`, `allowlist_id`, `secret_ref`, `secret_mask`, `timeout_sec`, `capability_tags_json`, `last_check_status`, `last_check_at`, `is_default` | 用户自带模型/本地 Agent 配置（`declared_strict_local` 标识已声明纯本地无转发） |
| `ai_routing_rules` | M1b/M2 | `id`, `project_id`, `node_type` (`AiNodeType`), `ai_profile_id` | 按标准节点名路由 |
| `audit_batches` | M1a | `id`, `project_id`, `version_ref`, `status`, `version`（乐观锁）, `plan_revision`, `plan_digest`, `report_revision`, `execution_scope`, `strict_offline_snapshot`, `input_snapshot_json`, `build_manifest_json`, `experiment_snapshot_json`, `delivery_recommendation`, `delivery_reason_json`, `stage_timings_json`, `langgraph_thread_id`, `started_at`, `finished_at`, `error_summary` | **唯一业务事实源主表**：冻结输入快照、构建/契约双一致性快照、AI 实验配置快照、计划修订号与分阶段耗时 |
| `privacy_consents` | M1a | `id`, `project_id`, `batch_id`, `payload_digest`, `receivers_json`, `decision`（`allow_once`/`fallback_deterministic`）, `sanitized_preview_summary_json`, `created_at` | 单批隐私授权留痕，强绑定 `(project_id, batch_id, payload_digest)`，禁跨项目/跨批次复用 |
| `approval_records` | M1a | `id`, `batch_id`, `plan_revision`, `plan_digest`, `action`（`run_dynamic`/`static_only_report`）, `environment`, `target_base_url`, `approved_case_ids_json`, `confirm_mutating`, `approved_at` | 动态执行批准快照（不含凭证明文） |
| `findings` | M1a | `id`, `batch_id`, `checkpoint_id`, `req_id`, `title`, `category`, `severity`, `is_blocking`, `verdict`, `evidence_source`, `evidence_scope`, `location_ref`, `path_valid`, `symbol_aligned`, `evidence_support`, `evidence_verified`, `evidence_payload_json`, `next_action`, `created_at` | 审查发现条目（含五级严重度、独立阻塞、证据证明范围与三维核验结果） |
| `test_cases` | M1a | `id`, `batch_id`, `source_ref`, `linked_req_version`, `method`, `path`, `role`, `path_params_json`, `param_state`（`missing`/`provided_unverified`/`verified_precondition`）, `is_mutating`, `selected`, `request_template_json`, `original_expected_json`, `custom_expected_json`, `overrides_requirement_expectation`, `override_reason`, `overridden_at`, `overridden_by`, `origin`, `yaml_raw` | P5 人工核准与自定义预期完整追溯数据源 |
| `execution_attempts` | M1a | `id`, `batch_id`, `test_case_id`, `attempt_no`, `runner`, `role`, `is_mutating`, `exec_status` (`ExecStatus`), `actual_status`, `duration_ms`, `sanitized_request_json`, `sanitized_response_json`, `assertion_details_json`, `error_code`, `error_message`, `dispatched_at`, `finished_at` | 逐用例持久化执行尝试，支持崩溃 `UNKNOWN_OUTCOME` 与 401 分类熔断 |
| `batch_events` | M1a | `seq_id`, `batch_id`, `event_type`, `payload_json`（脱敏）, `created_at` | 支撑 `OP-19` SSE 按 `Last-Event-ID` 只读重放 |
| `human_reviews` | M1a | `id`, `finding_id`, `decision`（`confirm_defect`/`mark_false_positive`/`approve_exception`）, `reason`, `reviewer`, `promote_to_memory`, `created_at` | 追加式人工裁决与豁免（不改原 `findings` 事实，递增 `report_revision`） |
| `idempotency_keys` | M1a | `key`, `op_id`, `resource_id`, `response_status`, `response_body_json`, `created_at` | 仅缓存**已受理成功**的状态切换，瞬时预检失败（如 `409 SECRET_REAUTH_REQUIRED`）不锁死重试 |
| `memory_rules` | M4 | 人工批准沉淀的项目例外规则 | M4 预留 |
| `graph_nodes` / `graph_edges` | M2 | 轻量 GraphRAG 持久化表（配合 NetworkX） | M2 预留 |
| `eval_runs` | M1a/M1b | `id`, `suite_name`, `experiment_snapshot_json`, `checkpoint_coverage`, `verdict_accuracy`, `fpr`, `fnr`, `category_accuracy`, `location_accuracy`, `out_of_scope_misjudgments`, `ai_schema_pass_rate`, `duplicate_rate`, `extra_findings_count`, `details_json`, `created_at` | 非循环多维靶场评估结果 |

---

## 四、稳定操作清单（`OP-01` ~ `OP-33` · 保持编号稳定）

> 纯本地 UI 交互（筛选胶囊切换、YAML 高亮、`J/K` 键盘导航）均**不调用 API**。

### 4.1 项目、输入源与会话凭证（`R01`）
| 操作编号 | 阶段 | 方法与路径 | 关键语义 |
| --- | --- | --- | --- |
| `OP-01` | M1a | `GET /api/v1/projects` | 项目列表、最近批次四档计数与项目交付建议（不含总分） |
| `OP-02` | M1a | `POST /api/v1/projects` | 创建项目与配置；校验敏感目录、SSRF 与 `strict_offline` 冲突 |
| `OP-03` | M1a | `GET /api/v1/projects/{project_id}` | 项目详情与脱敏配置摘要 |
| `OP-04` | M1a | `PUT /api/v1/projects/{project_id}/inputs` | 更新项目配置（不影响已创建批次冻结的 `input_snapshot_json`） |
| `OP-05` | M1a | `POST /api/v1/projects/{project_id}/probe-openapi` | 被动探测 `/openapi.json`（`strict_offline` 拒远程 URL；禁自动重定向） |
| `OP-06` | M1a | `POST /api/v1/projects/{project_id}/probe-runtime` | 被动探测 `base_url` 连通性与可选构建指纹（`strict_offline` 仅允许回环） |
| `OP-07` | M1a | `POST /api/v1/secrets/session` | 写入/补填仅会话内存凭证（模型 Key 或角色 Token 分开存储），返回 `secret_ref` 与打码摘要 |

### 4.2 模型与本地 Agent 接入（`R02`）
| 操作编号 | 阶段 | 方法与路径 | 关键语义 |
| --- | --- | --- | --- |
| `OP-08` | M1a | `GET /api/v1/ai-profiles` | 获取配置列表（Key 强制打码） |
| `OP-09` | M1a | `POST /api/v1/ai-profiles` | 新增配置（M1a `disabled`/`byom_api`；M1b `local_cli_agent`/`http_mcp_agent`，CLI 仅限预设或白名单 ID） |
| `OP-10` | M1a | `PATCH /api/v1/ai-profiles/{id}` | 局部更新配置 |
| `OP-11` | M1a | `DELETE /api/v1/ai-profiles/{id}` | 删除配置并清理对应内存凭证 |
| `OP-12` | M1b | `GET /api/v1/ai-profiles/detect-local` | 只读检测本机 CLI 与 `~/.devaudit/cli_allowlist.yaml` |
| `OP-13` | M1a | `POST /api/v1/ai-profiles/{id}/self-check` | 一键连通性 + 微型 JSON 结构化输出自检 + 能力标签 |
| `OP-14` | M1b | `PUT /api/v1/ai-routing` | 按标准节点名（`embedding`/`alignment`/`test_gen`/`cross_verify`）配置路由 |

### 4.3 审查批次、单批隐私授权与人工卡点（`R03` / `R05` / `R06`）
| 操作编号 | 阶段 | 方法与路径 | 关键语义 |
| --- | --- | --- | --- |
| `OP-15` | M1a | `POST /api/v1/projects/{project_id}/batches` | 校验离线冲突 → 冻结 `input_snapshot_json`、`build_manifest_json` 与 `experiment_snapshot_json` → 启动纯本地 `STATIC_SCANNING` |
| `OP-16` | M1a | `GET /api/v1/batches/{batch_id}/privacy-preview` | 在 `WAITING_PRIVACY` 返回 `payload_digest`、所有外部接收方、模型、统计数，并支持 `?include_payload=true&page=1` 查看真实脱敏待发内容 |
| `OP-17` | M1a | `POST /api/v1/batches/{batch_id}/privacy-consent` | 单批确认（见下表转换规范）：仅允许 `allow_once` 或 `fallback_deterministic`；校验 `payload_digest`、模型凭证就绪性、`expected_version` 与 `Idempotency-Key` |
| `OP-18` | M1a | `GET /api/v1/batches/{batch_id}` | 批次详情、状态机阶段、`version`、`plan_revision`、`plan_digest`、双一致性与四档计数 |
| `OP-19` | M1a | `GET /api/v1/batches/{batch_id}/events` | SSE 实时进度流（按 `batch_events` 重放或返回当前快照，严格只读绝不重跑用例） |
| `OP-20` | M1a | `POST /api/v1/batches/{batch_id}/cancel` | 安全取消：停止派发新 `PENDING` 用例，等待宽限期内在途请求落盘后其余标 `CANCELLED` |
| `OP-21` | M1a | `GET /api/v1/batches/{batch_id}/findings` | 查询发现列表（含严重度、`is_blocking`、三维核验状态） |
| `OP-22` | M1a | `GET /api/v1/findings/{finding_id}` | 证据详情（D1：需求原文、Diff、代码位置、脱敏报文、`evidence_scope`、复核历史） |
| `OP-23` | M1a | `POST /api/v1/findings/{finding_id}/review` | 提交人工复核/豁免（`reason` 必填），追加记录不改原事实，重算项目交付建议并递增 `report_revision` |
| `OP-24` | M1a | `GET /api/v1/batches/{batch_id}/test-cases` | 获取 P5 用例清单（含 `plan_revision`、`plan_digest`、`param_state`、原/自定义预期对比） |
| `OP-25` | M1a | `PUT /api/v1/batches/{batch_id}/test-cases` | 保存修改后的勾选/预期/路径参数（见下表：校验 `expected_plan_revision`，成功递增 `plan_revision` 与 `version` 并使旧批准失效） |
| `OP-26` | M1a | `POST /api/v1/batches/{batch_id}/resume` | 解除 `WAITING_HUMAN`（见下表：先预检后单事务切换；`static_only_report` 跳过动态预检） |
| `OP-27` | M1a | `GET /api/v1/batches/{batch_id}/test-cases/export` | 默认仅导出**已批准的只读用例 + 环境变量占位符**（`.zip`），不含未勾选项、真实凭证或隐式写授权 |

### 4.4 报告、回归对比、图谱与靶场评估（`R04` / `R07` / `R08`）
| 操作编号 | 阶段 | 方法与路径 | 关键语义 |
| --- | --- | --- | --- |
| `OP-28` | M1a | `GET /api/v1/batches/{batch_id}/report` | 结构化验收报告（四档交付建议、双一致性、实际执行范围、独立四计数、`report_revision`、豁免与未测清单） |
| `OP-29` | M1a | `GET /api/v1/batches/{batch_id}/report/export` | 导出脱敏独立报告（`format=html\|md`，附 `report_revision`） |
| `OP-30` | M1b | `GET /api/v1/projects/{project_id}/compare` | 对比两个历史批次，明确区分 `已修复` 与 `本次未测` |
| `OP-31` | M2 | `GET /api/v1/batches/{batch_id}/graph` | 轻量 GraphRAG 关系图数据 |
| `OP-32` | M1a/M1b | `POST /api/v1/eval/runs` | 运行内置微型靶场评估（M1a CLI / M1b API+UI） |
| `OP-33` | M1b | `GET /api/v1/eval/runs` | 查询历史非循环多维评测与 `E0→E4` 消融对照 |

---

## 五、关键授权与恢复操作状态转换表（`OP-17 / OP-25 / OP-26 / OP-27`）

| 操作 | 前置状态与版本校验 | 成功后状态与版本 | 预检失败后状态 | 允许重试与幂等 | 外部副作用与必留证据 |
| --- | --- | --- | --- | --- | --- |
| **`OP-17`** 隐私同意 | `WAITING_PRIVACY`；`expected_version` + `payload_digest` 匹配；选 `allow_once` 时需模型凭证就绪 | `AI_ANALYZING`（`allow_once`）或跳过 AI 进 `WAITING_HUMAN`/`REPORT_GENERATING`（`fallback_deterministic`）；`version+1` | **保持 `WAITING_PRIVACY` 不变**（如缺模型 Key 返回 `409 SECRET_REAUTH_REQUIRED`） | 仅缓存成功受理的 `Idempotency-Key`；409 预检失败可补 Key 后重试 | 仅 `allow_once` 触发外部模型调用；必留 `privacy_consents` |
| **`OP-25`** 修改计划 | `WAITING_HUMAN`；`expected_plan_revision` 匹配 | 保持 `WAITING_HUMAN`；`plan_revision+1`、`version+1`、重算 `plan_digest` | 保持原计划与版本（返回 `409 PLAN_MODIFIED`） | 幂等覆盖提交（受 `expected_plan_revision` 保护） | 无外部副作用；若改预期必留 6 个覆盖追溯字段 |
| **`OP-26`** 恢复执行 (`run_dynamic`) | `WAITING_HUMAN`；`expected_version` + `expected_plan_revision` + `plan_digest` 匹配；服务端重算写风险 + 校项目禁止项 + 校 `confirm_mutating` + 校目标角色凭证就绪 | **单事务**切为 `DYNAMIC_TESTING`、`version+1`、写 `approval_records` 与 `PENDING` `execution_attempts` | **保持 `WAITING_HUMAN` 不变**，出站请求数为 0（缺凭证返 `409 SECRET_REAUTH_REQUIRED`；写未确认返 `400`；计划过期返 `409 PLAN_MODIFIED`） | 仅成功受理锁定 `Idempotency-Key`；409 补凭证后允许重试；写操作崩溃转 `UNKNOWN_OUTCOME` 禁自动重发 | 会向目标 `base_url` 发 HTTP 请求；必留 `approval_records` 与逐条 `execution_attempts` |
| **`OP-26`** 仅出静态报告 (`static_only_report`) | `WAITING_HUMAN`；`expected_version` 匹配（**跳过写操作与目标凭证预检**） | 先切 `REPORT_GENERATING`，报告完整落盘可读后置 `REPORT_READY`、`version+1` | 保持 `WAITING_HUMAN`（若生成失败置 `FAILED`） | 同上 | 无外部网络副作用；必留静态报告快照 |
| **`OP-27`** 导出 `pytest` | `WAITING_HUMAN` / `REPORT_READY`（须存在已批准或只读确认计划） | 不改变批次状态 | 不改变批次状态 | 纯只读安全幂等 | 无外部副作用；仅导出批准只读用例 + 环境变量占位符 |

---

## 六、标准错误码

| 错误码 | HTTP | 含义与前端处理 |
| --- | --- | --- |
| `LOCAL_AUTH_REQUIRED` | `401` | 缺少有效本地会话 Cookie / `X-DevAudit-Token` |
| `STRICT_OFFLINE_CONFLICT` | `400` | 严格离线模式与外部模型/代理/CLI/远程 URL 冲突，附一键修正建议 |
| `UNSAFE_PATH_OR_SSRF_BLOCKED` | `400` | 命中敏感目录黑名单或 SSRF/重定向拦截 |
| `PROJECT_POLICY_VIOLATION` | `400` | 请求突破项目级安全禁止项（如 `prod` 只读锁） |
| `MUTATING_CONFIRM_REQUIRED` | `400` | 勾选写操作但 `confirm_mutating != true` |
| `SECRET_REAUTH_REQUIRED` | `409` | 会话内存凭证丢失（含 `scope: "ai"\|"target"` 与缺失角色清单），弹 D3 补填；保持原等待态 |
| `PLAN_MODIFIED` / `BATCH_VERSION_CONFLICT` | `409` | 计划已被其他页面修改或乐观锁冲突，提示刷新，不执行 |
| `PAYLOAD_DIGEST_MISMATCH` | `409` | 待发脱敏内容/接收方已变更，须重新拉取 `OP-16` 确认 |

---

## 七、变更记录

- **2026-12-24（v0.3）**：新增 `REPORT_GENERATING`、`DeliveryRecommendation`、`Severity`、`EvidenceSupport`、`BuildConsistency`、`ContractConsistency`、`ExecStatus` 枚举；重构 `OP-17/25/26/27` 状态转换表（修复 A1/A2/A3/B4）；新增 `privacy_consents`、`approval_records`、`execution_attempts`、`batch_events` 与 `experiment_snapshot_json`；规范 `OP-16` 脱敏内容查看与单批授权。
- **2026-12-24（v0.2）**：历史版归档于 `./archive_v0.2/`。
