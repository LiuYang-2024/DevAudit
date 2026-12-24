# DevAudit｜M1a API接口文档

PROJ-003 · PROJ003-M1A-BE-DESIGN · 2026-12-24 · v0.3-M1a-frozen · AI应用开发主笔 / 架构师冻结修订

变更记录：依据 docs/baseline_v0.3 的 01、02、03、06、07、08、11 与 ADR-070 首次拆分，沿用 v1 操作号。2026-12-24 由 d1 增量同步 [架构师预审裁决单](M1a设计一致性预审与裁决单.md) R-01 至 R-06 至 d2；同日按独立冻结前审查完成最小修订（F-01～F-11），确认 R-06 三项默认策略并正式冻结为 M1a 唯一技术契约基线，未实施、未测试。

## 使用方式与共用协议

本文件是 M1a 唯一已冻结技术契约，取代 06 综合稿的接口部分作为实施基线；全部为首版新增，保留操作号、方法及路径。每节继承本章的请求头、字段字典、错误、验收与权限规则。示例为合成数据，各自独立。M1a 仅本机管理员，SPA 和 CLI 共享应用服务（复核人/访客仅作后期扩展说明，本期不开放多角色权限）。项目限当前工作区，子资源逐级反查父项目，模型配置限同工作区。复核者身份取会话。目标角色不授予平台权限。

- /api/v1 仅回环 Host（含启动端口）。浏览器一次性兑换后 303 清 URL，Cookie 为 HttpOnly、SameSite=Strict，非 GET 必带同源 Origin。CLI 改用 X-DevAudit-Token 非空秘密串，免 Origin。两者互斥，不回显、不记录。JSON 请求 Content-Type: application/json，默认 Accept: application/json，下载和 SSE 例外。无会话 401 LOCAL_AUTH_REQUIRED，来源非法 403 ORIGIN_DENIED，资源不存在或跨域 404 NOT_FOUND。
- 路径花括号均必填 ID，project_id 项目、batch_id 批次、finding_id 发现、id 模型；ID 是不透明非空 ASCII 字母数字、下划线或短横线串。无声明即无其他路径/查询/体。GET 无体。列表 L 查询 page、page_size 正整数，拟默认 1、20，大小上限 100 待联调；按创建时间再 ID 排序，越界空数组。响应 Page<T> 为 items:T[] 当前页、page:I 页码、page_size:I 每页上限、total:N 总数。
- 标 K 的写操作必带 Idempotency-Key（客户端生成唯一 ID）。工作区+操作+资源+键唯一，受理后同规范体回放首个成功码和体，同键异体 409 IDEMPOTENCY_CONFLICT。预检失败不缓存，瞬时 409 可原键补填重试；改体换新键。键随资源保留，清理后不承诺回放。其他写按节内语义，均不在事务内调用外部服务。
- S 非空 UTF-8 字符串，B 布尔，I 正整数，N 非负整数，T 为 UTC RFC3339 时间，D 为小写 64 位 SHA-256 十六进制摘要，J 为脱敏 JSON 对象，[] 数组。字段默认必填非空，? 可省略（无默认则不配置），~ 可为 null 表示暂无。未知字段、类型错误、空白理由、非法枚举 400 INVALID_INPUT。只允许 OP-07 的 value 接收秘密，其他输入拒绝嵌入凭据；所有输出含错误、文件、事件均去敏感头、口令、Cookie、个人信息和绝对根路径，二进制只留摘要。数组可空，日期与版本由服务生成。
- 通用错误体为 code:S 业务码、message:S 安全提示、scope?:ai/target、roles?:S[] 缺角色、suggestion?:S 修正建议。400 STRICT_OFFLINE_CONFLICT 附切换 disabled/回环建议，UNSAFE_PATH_OR_SSRF_BLOCKED 拒敏感目录、元数据或跳转，PROJECT_POLICY_VIOLATION 拒越权策略，MUTATING_CONFIRM_REQUIRED 缺写确认。409 SECRET_REAUTH_REQUIRED 唤起 D3，PLAN_MODIFIED 刷新计划，BATCH_VERSION_CONFLICT 刷新批次，PAYLOAD_DIGEST_MISMATCH 重看 D2，STATE_CONFLICT 阶段不符。探测超时 504 UPSTREAM_TIMEOUT，内部错误 500 INTERNAL_ERROR。校验失败不写业务数据、不发目标请求；已执行探测可能有一次外部请求。超时先查状态，禁止盲重发写请求。
- UI 验收共则：加载禁重按，空列表显示引导，成功刷新本节资源及父摘要，失败保留非秘密输入并按错误处理，401 重兑、403 禁操作、404 不泄露归属。每节正常示例为正例，异常为反例，边界另验空集合/缺条件/旧版本，无权均不得读写或触发外部调用。筛选胶囊、YAML 高亮、J/K 导航不调用 API。
- 异步受理后查 OP-18，OP-19 通知，OP-20 取消。客户端超时不会取消；服务超时参数待 S2 实测。终态 REPORT_READY、FAILED、CANCELLED。服务重启保留等待态；已派发未落结果 UNKNOWN_OUTCOME，写永不自动重发。进度和批次变更同事务，阶段变化 version+1。

### 枚举（沿用 06，后期值不开放输入）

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

### 请求与响应字典

|对象|字段、含义与限制|
|---|---|
|Config|name:S 项目名，mode:ProjectMode，version_ref:S 声明基线，environment:Environment（静态可省默认 local），strict_offline?:B=false，description?:S 描述，confirm_prod?:B=false 生产二次确认且强制只读，confirm_remote?:B=false 非回环目标确认；blocking_policy?:Policy，strong_build_check?:B=false 强构建核验提案|
|Policy|blocking_min_severity?:Severity=High 阈值，blocking_category_overrides?:类别到 B 的映射默认空，明确类别优先；CLI YAML min_severity/category_overrides 映射到上述两项|
|Config 文档部分|source_dir?:S 白盒必填、黑盒禁用；requirements_path?:S 业务判断必需，缺则阻塞缺证；openapi_ref?:S 本地路径或 HTTP(S) URL，黑盒或无源码静态必填；contract_rules_path?:S 项目规范，arch_doc_path?:S 架构文档，test_records_path?:S 历史记录；exclude_globs?:S[] 额外排除默认空，内置 .env*、pem、secrets 不可取消。路径需本机授权根内，拒绝链接逃逸、系统和凭据目录。manual_api_doc_path、linter_config_path、frontend_url 后期保留|
|Config 运行部分|base_url:S 目标 HTTP(S) 根，无用户信息、查询、片段；allowed_methods?:Method[] 默认 GET/HEAD/OPTIONS；sample_vars?:精确参数名到 S 映射默认空，scoped_samples?:{method:Method,path:S,param_name:S,value:S}[] 默认空且精确三元组优先；auth_profiles?:Auth[] 默认空。以上静态禁填，缺样本或角色列未测。Method 为 GET/HEAD/OPTIONS/POST/PUT/PATCH/DELETE|
|Auth|role:S 唯一且非 anonymous，type:bearer/cookie/api_key_header，header_name?:S 仅自定义头必填且禁 Host 等传输头，secret_ref:S 同项目同角色会话引用，CLI 可用已授权 env:变量名|
|Config 模型部分|ai_provider_mode?:disabled/byom_api 默认 disabled，ai_profile_id?:ID~ 启用时必填非空，ai_provider_mode=disabled 时必须为 null（省略按 null 处理）。whitebox / blackbox 在 strict_offline=true 且 ai_provider_mode=disabled 时仅跳过 AI 语义分析和用例生成，仍可人工核准确定性规则用例，对严格解析为本机回环（127.0.0.1、::1 或仅解析到回环的 localhost）的目标实跑，外部出站为零。static_only 始终禁止动态请求。严格离线仅本机 UI、显式纯本地无转发回环模型、非静态回环目标；禁 CLI/MCP/代理/远程契约及云端，逐次校验解析地址、禁重定向|
|Project|project_id:ID，config:Config（省略一次性确认与秘密，仅返回授权路径别名），warnings:S[] 缺项和能力降级|
|ProfileInput|label:S 名称，provider_mode:disabled/byom_api，preset_type?:openai_compatible/gemini/ollama/custom，base_url?:S 同 URL 规则，model_name?:S 模型；启用时后三项必填。declared_strict_local?:B=false 仅无转发回环可声明，secret_ref?:S~ 模型专用引用，本机免鉴权 Ollama 等可为 null，需鉴权时必填非空，timeout_sec?:I 秒默认取服务设置待验证，is_default?:B=false 工作区唯一|
|Profile|ProfileInput 去掉 secret_ref，增加 id:ID、secret_mask:S~ 固定掩码、last_check_status:ok/failed/skipped/null、last_check_at:T~、capability_tags:S[] 能力标签|
|Counts|pass、fail_confirmed、insufficient_evidence、needs_human_review 各 N，按原始发现结论分组，独立于报告四种计数单位|
|Batch|batch_id:ID，project_id:ID，version_ref:S 冻结声明版本，mode:ProjectMode 冻结模式，environment:Environment 冻结环境，target_base_url:S~ 冻结脱敏目标根，ai_profile_id?:ID~ 冻结模型配置（供 D3 补密定位原绑定），execution_scope:S~（static_only/dynamic 实际范围），cancel_requested:B 取消已请求，status:BatchStatus，version:I 乐观锁，plan_revision:N 计划修订，plan_digest:D~ 计划摘要，report_revision:N 报告修订，build_consistency:BuildConsistency，contract_consistency:ContractConsistency，counts:Counts，error_code:S~ 安全错误，missing_roles?:S[] 重启待补角色|
|Finding|finding_id:ID，checkpoint_id:S 检查点，req_id:S~ 需求，title:S，category:FindingCategory，severity:Severity，is_blocking:B，verdict:Verdict，evidence_source:EvidenceSource，evidence_scope:S 证明范围，location_ref:S~ 定位，path_valid:B，symbol_aligned:B~ 非代码可空，evidence_support:EvidenceSupport，evidence_verified:B 引用核验，next_action:S 下一步|
|Expected|expected_statuses:I[] 非空去重 100~599，content_type?:S 媒体类型，json_path?:路径到 JSON 标量映射（仅字段及数组下标），body_contains?:S[] 必含，body_not_contains?:S[] 禁含；所有声明同时满足|
|Case|case_id:ID，method:Method，path:S 相对路由，role:S，selected:B，is_mutating:B 服务端重算，path_params:参数名到 S 映射，param_state:not_applicable/missing/provided_unverified/verified_precondition（无路径参数路由为 not_applicable），request_template:J 无凭证请求模板（query?:J、headers?:J、body?:J），original_expected:Expected，custom_expected:Expected~，override_reason:S~，overridden_at:T~，overridden_by:ID~，linked_req_version:S，overrides_requirement_expectation:B，yaml_raw:S 脱敏只读展示|
|Review|finding_id:ID 关联发现，attempt_id?:ID~ 关联未知写尝试（resolve_unknown_outcome 必填），report_revision:I~ 生效报告修订（CANCELLED/FAILED 未知写核对为 null），decision:confirm_defect/mark_false_positive/approve_exception/resolve_unknown_outcome，reason:S 理由，reviewer:ID 会话主体，created_at:T|
|ExportState|readonly_export_eligible:B 导出资格，export_ineligible_reason?:S~ 不可导出时给出原因，可导出时省略或 null。仅 WAITING_HUMAN/REPORT_READY、cancel_requested=false、当期修订与摘要匹配批准且 OP-27 只读交集非空才可用；前端按此控制按钮，服务端导出时重验|
|Attempt|attempt_id?:ID 执行尝试主键（供 OP-23 resolve_unknown_outcome 定位未知写尝试），case_id:ID 用例，attempt_no:I 序号，role:S 目标角色，is_mutating:B 写风险，exec_status:ExecStatus 结果，actual_status:I~ HTTP 码，duration_ms:N~ 耗时，error_code:S~ 安全错误。按用例及序号升序，无尝试返回空数组，不含凭证或原始报文|
|Report|batch_id:ID，report_revision:I，delivery_recommendation:DeliveryRecommendation（按复核后有效结论计算），delivery_reasons:S[]，build_consistency:BuildConsistency，contract_consistency:ContractConsistency，execution_scope:static_only/dynamic，strict_offline:B，requirements/checkpoints/findings/cases 各 N 独立计数，counts:Counts（原始发现口径），by_status:ExecStatus 到 N 映射（每用例最后一次），case_attempts_summary:Attempt[] 本修订全部尝试，untested:S[] 未测及原因，exceptions:Review[] 豁免（含 finding_id 与 report_revision），entries:Finding[] 证据索引|

## 操作分册（未标预留均 M1a）

以下示例路径变量依次用 p1、b1、f1、m1 替换对应项目、批次、发现、模型。K 示例头 Idempotency-Key: demo-op-编号-1。未标 L 不分页。所有 GET 同参数可重复，只读无状态变化，读取同一事务快照；除注明外写操作单事务。

### OP-01　项目列表

`GET /api/v1/projects` · R01.01 · AC-01

L，另可传 mode?:ProjectMode、status?:BatchStatus（最近批次）、q?:S（项目名子串）。默认不限，条件取交集后分页。返回 Page<ProjectRow>。ProjectRow 含 project_id:ID、name:S、mode:ProjectMode、version_ref:S（项目当前声明版本）、environment:Environment、strict_offline:B、latest_batch:Latest~。Latest 含 batch_id:ID、version_ref:S（该批次冻结声明版本，与项目当前版本分栏展示）、status:BatchStatus、version:I、report_revision:N、counts:Counts、delivery_recommendation:DeliveryRecommendation~。无批次返回 latest_batch=null，不匹配 status 筛选。M1a 单项目同时仅允许 1 个非终态活动批次，避免 latest_batch 遮挡待处理卡点。P1 据待办状态和批次 ID 跳转 D2/P5。

请求示例 ?mode=whitebox&status=WAITING_HUMAN&q=demo&page=1&page_size=20

成功 200

```json
{
  "page": 1,
  "page_size": 20,
  "total": 1,
  "items": [{"project_id":"p1","name":"demo","mode":"whitebox","version_ref":"v2","environment":"local","strict_offline":true,"latest_batch":{"batch_id":"b1","version_ref":"v1","status":"WAITING_HUMAN","version":3,"report_revision":0,"counts":{"pass":0,"fail_confirmed":0,"insufficient_evidence":0,"needs_human_review":0},"delivery_recommendation":null}}]
}
```

异常 401　`{"code":"LOCAL_AUTH_REQUIRED","message":"请重新认证"}`

### OP-02　新建项目

`POST /api/v1/projects` · R01.01 · AC-01、R01.02 · AC-02

K，体 Config。校验模式、离线及路径后同时建项目与输入，返回 Project，刷新列表。新键视作新建。

请求示例 `{"name":"demo","version_ref":"v1","mode":"static_only","source_dir":"./app"}`

成功 201

```json
{
  "project_id": "p1",
  "config": {
    "name": "demo",
    "version_ref": "v1",
    "mode": "static_only",
    "source_dir": "./app"
  },
  "warnings": [
    "缺需求"
  ]
}
```

异常 400　`{"code":"UNSAFE_PATH_OR_SSRF_BLOCKED","message":"路径或地址未获允许"}`

### OP-03　项目详情

`GET /api/v1/projects/{project_id}` · R01.01 · AC-01

读当前配置返回 Project（本地文件路径统一返回授权根相对路径别名，如 `./app`，供 OP-04 编辑时原样回传），不取历史快照。

请求示例 无体

成功 200

```json
{
  "project_id": "p1",
  "config": {
    "name": "demo",
    "version_ref": "v1",
    "mode": "static_only",
    "source_dir": "./app"
  },
  "warnings": [
    "缺需求"
  ]
}
```

异常 404　`{"code":"NOT_FOUND","message":"资源不可见"}`

### OP-04　输入设置保存

`PUT /api/v1/projects/{project_id}/inputs` · R01.02/04 · AC-02/04

体 Config 全量替换项目和输入，相同配置重复结果一致。支持原样回传 OP-03 返回的授权根相对路径别名（如 `./app`），显式传 `null` 或省略可选路径才清空；修改 `base_url` 或 `openapi_ref` 时自动清空对应失效探测缓存槽位。原批次不变，返回 Project。

请求示例 `{"name":"demo","version_ref":"v1","mode":"static_only","source_dir":"./app"}`

成功 200

```json
{
  "project_id": "p1",
  "config": {
    "name": "demo",
    "version_ref": "v1",
    "mode": "static_only",
    "source_dir": "./app"
  },
  "warnings": [
    "缺需求"
  ]
}
```

异常 400　`{"code":"STRICT_OFFLINE_CONFLICT","message":"离线设置冲突","suggestion":"改用本机文件与 disabled"}`

### OP-05　探测契约

`POST /api/v1/projects/{project_id}/probe-openapi` · R01.03 · AC-03

可选体 `{"source"?: "auto"|"declared_openapi"|"runtime_openapi"}`（省略默认 `auto`；`static_only` 仅允许 `declared_openapi` 读取本地文件）。`declared_openapi` 读取项目 `openapi_ref`（本地文件或已允许远程地址）写入 `declared_openapi_probe`；`runtime_openapi` 对非静态目标 `{base_url}/openapi.json` 发被动 GET 写入 `runtime_openapi_probe`；`auto` 分别探测两个可区分来源并各自独立缓存，严禁单源或同源结果混用自证 `contract_consistency=verified_match`。返回 `operations:N` 操作数、`duration_ms:N` 耗时、`digest:D` 契约摘要（及可选 `probed_slots?:S[]` 标明本次写入槽位）。只更新脱敏探测缓存，重复重探。

请求示例 `{"source":"auto"}`

成功 200

```json
{
  "operations": 3,
  "duration_ms": 8,
  "digest": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "probed_slots": ["declared_openapi_probe", "runtime_openapi_probe"]
}
```

异常 400　`{"code":"UNSAFE_PATH_OR_SSRF_BLOCKED","message":"路径或地址未获允许"}`

### OP-06　探测运行服务

`POST /api/v1/projects/{project_id}/probe-runtime` · R01.03 · AC-03

非静态已配目标，重复仅重新发被动只读请求并更新探测缓存。返回 reachable:B 可达、duration_ms:N、build_ref:S~ 可选构建标识。

请求示例 无体

成功 200

```json
{
  "reachable": true,
  "duration_ms": 9,
  "build_ref": null
}
```

异常 400　`{"code":"STRICT_OFFLINE_CONFLICT","message":"离线设置冲突","suggestion":"改用本机文件与 disabled"}`

### OP-07　D3 写入或补填

`POST /api/v1/secrets/session` · R01.04 · AC-04

体 scope:ai/target，value:S 密件仅入内存。scope=ai 新建前不传 ai_profile_id，补填现有模型必传 ai_profile_id:ID，由服务查原引用；scope=target 在 P2 配置时传 project_id:ID、role:S（修改既有配置可带原 secret_ref），在 D3 补填重启丢失的批次凭证时必传 batch_id:ID、role:S（由服务直接从 `audit_batches.input_snapshot_json` 解析该批次冻结的原绑定 `secret_ref` 原位替换，绝不读取当前改动后的 `project_inputs`；原绑定不可用时返 409 STATE_CONFLICT 提示重建批次）。返回 secret_ref:S 随机引用、secret_mask:S 掩码。新建分配引用，补填原位替换，分池隔离。重启后按已存元数据恢复绑定，再重试原动作。

请求示例 `{"scope":"target","project_id":"p1","role":"admin","value":"<仅示意>"}`

成功 200

```json
{
  "secret_ref": "session:r1",
  "secret_mask": "***"
}
```

异常 400　`{"code":"INVALID_INPUT","message":"请修正字段"}`

### OP-08　模型列表

`GET /api/v1/ai-profiles` · R02.01 · AC-05

L，返回 Page<Profile>，初次空，不内置 Key。

请求示例 ?page=1

成功 200

```json
{
  "page": 1,
  "page_size": 20,
  "total": 0,
  "items": []
}
```

异常 401　`{"code":"LOCAL_AUTH_REQUIRED","message":"请重新认证"}`

### OP-09　新增模型

`POST /api/v1/ai-profiles` · R02.01 · AC-05

K，体 ProfileInput，本机免鉴权 ollama 允许 secret_ref=null，返回 Profile，同事务切换唯一默认值，刷新列表。

请求示例 `{"label":"local","provider_mode":"byom_api","preset_type":"ollama","base_url":"http://127.0.0.1:11434","model_name":"demo","declared_strict_local":true,"secret_ref":null}`

成功 201

```json
{
  "label": "local",
  "provider_mode": "byom_api",
  "preset_type": "ollama",
  "base_url": "http://127.0.0.1:11434",
  "model_name": "demo",
  "declared_strict_local": true,
  "id": "m1",
  "secret_mask": null,
  "last_check_status": null,
  "last_check_at": null,
  "capability_tags": []
}
```

异常 400　`{"code":"INVALID_INPUT","message":"请修正字段"}`

### OP-10　修改模型

`PATCH /api/v1/ai-profiles/{id}` · R02.01 · AC-05

体 ProfileInput 非空子集，本机免鉴权 ollama 允许 secret_ref=null，省略引用则保留原绑定（变更接收方除外），合并后全量验证，重复同值不变。变更接收方须解除旧密件并重新授权，不追改历史快照。返回 Profile。

请求示例 `{"label":"local2"}`

成功 200

```json
{
  "label": "local2",
  "provider_mode": "byom_api",
  "preset_type": "ollama",
  "base_url": "http://127.0.0.1:11434",
  "model_name": "demo",
  "declared_strict_local": true,
  "id": "m1",
  "secret_mask": null,
  "last_check_status": null,
  "last_check_at": null,
  "capability_tags": []
}
```

异常 400　`{"code":"INVALID_INPUT","message":"请修正字段"}`

### OP-11　删除模型

`DELETE /api/v1/ai-profiles/{id}` · R02.01 · AC-05

无活动引用才删除配置并清内存，引用中 409 STATE_CONFLICT。返回 deleted:B，重复 404，历史脱敏快照保留。

请求示例 无体

成功 200

```json
{
  "deleted": true
}
```

异常 404　`{"code":"NOT_FOUND","message":"资源不可见"}`

### OP-12　M1b 预留占位

GET /api/v1/ai-profiles/detect-local · R02.03 · AC-07。本机白名单探测。

### OP-13　模型自检

`POST /api/v1/ai-profiles/{id}/self-check` · R02.02 · AC-06

体 project_id?:ID、strict_offline?:B=false。未建项目可传 {}；传项目时继承项目离线限制，请求仅能加严，有效值为两者逻辑或。重复重检，固定无业务材料探针，更新配置自检记录。返回 status:ok/failed/skipped、latency_ms:N、json_valid:B~、capability_tags:S[]、error_code:S~。disabled 跳过；非法 JSON 同为 200 但 failed、false、INVALID_MODEL_JSON，禁止展示通过。

请求示例 `{"strict_offline":true}`

成功 200

```json
{
  "status": "ok",
  "latency_ms": 25,
  "json_valid": true,
  "capability_tags": [
    "json"
  ],
  "error_code": null
}
```

异常 400　`{"code":"STRICT_OFFLINE_CONFLICT","message":"离线设置冲突","suggestion":"改用本机文件与 disabled"}`

### OP-14　M1b/M2 预留占位

PUT /api/v1/ai-routing · R02.04 · AC-08。按 AiNodeType 路由。

### OP-15　启动审查

`POST /api/v1/projects/{project_id}/batches` · R05.01 · AC-15、R03.01/02 · AC-09/10、AC-06

K，无体。重检项目、离线设置与并发约束（M1a 限制单项目同时仅允许 1 个非终态活动批次，已有活动批次返 409 STATE_CONFLICT），冻结输入、构建、实验快照并创建批次和事件。返回 Batch，提交后仅本地扫描，外发前停 D2，disabled 零模型调用。不同键在上一批次终态后创建独立批。

请求示例 无体

成功 202

```json
{
  "batch_id": "b1",
  "project_id": "p1",
  "version_ref": "v1",
  "mode": "whitebox",
  "environment": "local",
  "target_base_url": "http://127.0.0.1:8000",
  "execution_scope": null,
  "cancel_requested": false,
  "status": "STATIC_SCANNING",
  "version": 1,
  "plan_revision": 0,
  "plan_digest": null,
  "report_revision": 0,
  "build_consistency": "unverifiable",
  "contract_consistency": "unverifiable",
  "counts": {
    "pass": 0,
    "fail_confirmed": 0,
    "insufficient_evidence": 0,
    "needs_human_review": 0
  },
  "error_code": null
}
```

异常 400　`{"code":"STRICT_OFFLINE_CONFLICT","message":"离线设置冲突","suggestion":"改用本机文件与 disabled"}`

### OP-16　D2 待发预览

`GET /api/v1/batches/{batch_id}/privacy-preview` · R05.01 · AC-15

WAITING_PRIVACY。L 及 include_payload?:B=false、download?:B=false（true 需 include_payload，返回全量 JSON 附件）。返回 payload_digest:D、receivers:{host:S,model:S}[]、categories:S[]、fragments:N、filtered:N、payload:Page<J>~。J 为各接收方实际脱敏业务请求，默认 null，不含认证头。

请求示例 ?include_payload=true&page=1

成功 200

```json
{
  "payload_digest": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "receivers": [
    {
      "host": "example.invalid",
      "model": "demo"
    }
  ],
  "categories": [
    "route"
  ],
  "fragments": 1,
  "filtered": 2,
  "payload": {
    "page": 1,
    "page_size": 20,
    "total": 1,
    "items": [
      {
        "route": "GET /health"
      }
    ]
  }
}
```

异常 409　`{"code":"STATE_CONFLICT","message":"当前阶段不允许此操作"}`

### OP-17　D2 单批决定

`POST /api/v1/batches/{batch_id}/privacy-consent` · R05.01 · AC-15

K。体 expected_version:I、payload_digest:D、decision:allow_once/fallback_deterministic。WAITING_PRIVACY 且事务内复查 cancel_requested=false（已请求取消返 409 STATE_CONFLICT），核版本和摘要，变化 409 PAYLOAD_DIGEST_MISMATCH；仅同意校模型凭证。写授权、事件与回执，version+1，返回 Batch。同意后进 AI_ANALYZING 并按清单调用，回退进 WAITING_HUMAN 或 REPORT_GENERATING。缺 Key 原态原键可补。

请求示例 `{"expected_version":2,"payload_digest":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision":"allow_once"}`

成功 202

```json
{
  "batch_id": "b1",
  "project_id": "p1",
  "version_ref": "v1",
  "mode": "whitebox",
  "environment": "local",
  "target_base_url": "http://127.0.0.1:8000",
  "execution_scope": null,
  "cancel_requested": false,
  "status": "AI_ANALYZING",
  "version": 3,
  "plan_revision": 0,
  "plan_digest": null,
  "report_revision": 0,
  "build_consistency": "unverifiable",
  "contract_consistency": "unverifiable",
  "counts": {
    "pass": 0,
    "fail_confirmed": 0,
    "insufficient_evidence": 0,
    "needs_human_review": 0
  },
  "error_code": null
}
```

异常 409　`{"code":"SECRET_REAUTH_REQUIRED","message":"请补填会话凭证","scope":"ai","roles":[]}`

### OP-18　批次详情

`GET /api/v1/batches/{batch_id}` · R05.01 · AC-15

返回冻结后的 Batch（含 project_id、version_ref、mode、environment、target_base_url、execution_scope 与 cancel_requested）并平铺 ExportState 两字段，重启后缺凭证显示 error_code 与 missing_roles，不隐式恢复或发请求。修改项目当前配置后，历史批次仍展示建批时冻结目标与环境。

请求示例 无体

成功 200

```json
{
  "batch_id": "b1",
  "project_id": "p1",
  "version_ref": "v1",
  "mode": "whitebox",
  "environment": "local",
  "target_base_url": "http://127.0.0.1:8000",
  "execution_scope": null,
  "cancel_requested": false,
  "status": "WAITING_HUMAN",
  "version": 3,
  "plan_revision": 1,
  "plan_digest": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "report_revision": 0,
  "build_consistency": "unverifiable",
  "contract_consistency": "unverifiable",
  "counts": {
    "pass": 0,
    "fail_confirmed": 0,
    "insufficient_evidence": 0,
    "needs_human_review": 0
  },
  "error_code": null,
  "readonly_export_eligible": false,
  "export_ineligible_reason": "当前修订尚无只读批准"
}
```

异常 404　`{"code":"NOT_FOUND","message":"资源不可见"}`

### OP-19　批次进度流

`GET /api/v1/batches/{batch_id}/events` · R05.01 · AC-15

Accept: text/event-stream。Last-Event-ID?:N 上次事件号，按批次过滤 seq_id 大于游标的升序记录。首次、游标被清理或越界发 snapshot，之后增量，终态关闭；断线重连先去重，不触发任务。下例为 data JSON，异常在开流前返回。

请求示例 Last-Event-ID: 7

成功 200

```json
{
  "batch_id": "b1",
  "version": 3,
  "status": "WAITING_HUMAN",
  "message": "等待核准"
}
```

异常 401　`{"code":"LOCAL_AUTH_REQUIRED","message":"请重新认证"}`

线格式为 UTF-8，每帧空行结束。id:N 事件序号，event:snapshot/stage/progress/warning/terminal，data 含 batch_id:ID、version:I、status:BatchStatus、message:S 安全短讯。心跳仅注释行，流内断开后按 OP-18 校准。

```text
id: 8
event: stage
data: {"batch_id":"b1","version":3,"status":"WAITING_HUMAN","message":"等待核准"}

```

### OP-20　安全取消

`POST /api/v1/batches/{batch_id}/cancel` · R05.01 · AC-15

Idempotency-Key 和体 expected_version:I 均必填。允许取消全部非终态活动阶段（STATIC_SCANNING、WAITING_PRIVACY、AI_ANALYZING、WAITING_HUMAN、DYNAMIC_TESTING、REPORT_GENERATING）。活动批次写取消标记，version+1，停新派发并阻断 OP-17/25/26 新提交，返回 batch_id:ID、cancel_requested:B、version:I。宽限内收尾后 CANCELLED，超期未知写尝试必建关联发现保留人工核对（经 OP-23 resolve_unknown_outcome 处置）。重复已申请返回当前标记，其他终态拒绝。

请求示例 `{"expected_version":3}`

成功 202

```json
{
  "batch_id": "b1",
  "cancel_requested": true,
  "version": 4
}
```

异常 409　`{"code":"STATE_CONFLICT","message":"当前阶段不允许此操作"}`

### OP-21　发现列表

`GET /api/v1/batches/{batch_id}/findings` · R03.02 · AC-10、17

L，返回 Page<Finding>，未产出时空页，前端按阶段标未完成。

请求示例 ?page=1

成功 200

```json
{
  "page": 1,
  "page_size": 20,
  "total": 1,
  "items": [
    {
      "finding_id": "f1",
      "checkpoint_id": "CP-01",
      "req_id": "REQ-003",
      "title": "缺显式 403",
      "category": "doc_missing",
      "severity": "High",
      "is_blocking": true,
      "verdict": "fail_confirmed",
      "evidence_source": "deterministic_openapi",
      "evidence_scope": "契约声明",
      "location_ref": "GET /reports/export",
      "path_valid": true,
      "symbol_aligned": null,
      "evidence_support": "supported_by_fact",
      "evidence_verified": true,
      "next_action": "补契约"
    }
  ]
}
```

异常 404　`{"code":"NOT_FOUND","message":"资源不可见"}`

### OP-22　D1 证据

`GET /api/v1/findings/{finding_id}` · R05.03 · AC-17

返回 Finding 扩展 requirement:S~ 需求摘录、diff:S~ 差异、code_location:S~ 源码区间、exchange:J~ 脱敏请求与响应、attempts_summary:Attempt[] 仅关联本发现的尝试、reviews:Review[] 按时间追加历史。

请求示例 无体

成功 200

```json
{
  "finding_id": "f1",
  "checkpoint_id": "CP-01",
  "req_id": "REQ-003",
  "title": "缺显式 403",
  "category": "doc_missing",
  "severity": "High",
  "is_blocking": true,
  "verdict": "fail_confirmed",
  "evidence_source": "deterministic_openapi",
  "evidence_scope": "契约声明",
  "location_ref": "GET /reports/export",
  "path_valid": true,
  "symbol_aligned": null,
  "evidence_support": "supported_by_fact",
  "evidence_verified": true,
  "next_action": "补契约",
  "requirement": "仅管理员",
  "diff": "403 未声明",
  "code_location": null,
  "exchange": null,
  "attempts_summary": [],
  "reviews": []
}
```

异常 404　`{"code":"NOT_FOUND","message":"资源不可见"}`

### OP-23　D1 复核

`POST /api/v1/findings/{finding_id}/review` · R05.03 · AC-17

必带 Idempotency-Key，支持两类受控路径，绝不改写原发现事实或重发请求：
1. **REPORT_READY 态**：体 decision（confirm_defect/mark_false_positive/approve_exception/resolve_unknown_outcome）、reason、expected_report_revision:I（resolve_unknown_outcome 另必带 attempt_id:ID）。事务追加复核、按复核后有效结论重算交付建议、写入新 report_snapshots 并递增 report_revision，不覆盖原事实或将豁免改为通过。返回 report_revision:I、delivery_recommendation:DeliveryRecommendation，刷新 D1、报告与列表；新键新修订可再复核。
2. **CANCELLED / FAILED 态**：**仅允许对关联 `UNKNOWN_OUTCOME` 写尝试的发现项提交 `decision="resolve_unknown_outcome"` + `attempt_id:ID` + `expected_version:I` + 必填 `reason`**（其他决策一律返 409 STATE_CONFLICT）。记录 `report_revision=null` 的线下核对留痕，**不改变批次 CANCELLED/FAILED 终态、不重发请求**，返 `report_revision:null`、`resolved_attempt_id:ID`、`batch_status:BatchStatus`，待同批全部未知写尝试均核对后放行 `devaudit purge`。其他非终态阶段均禁用并返 409 STATE_CONFLICT。

请求示例（REPORT_READY）`{"decision":"approve_exception","reason":"接受当前文档缺口","expected_report_revision":1}`；CANCELLED/FAILED 未知写核对示例 `{"decision":"resolve_unknown_outcome","attempt_id":"a1","expected_version":5,"reason":"已登录目标库确认该次写请求未落盘"}`。

成功 200

```json
{
  "report_revision": 2,
  "delivery_recommendation": "CONDITIONAL"
}
```

异常 400　`{"code":"INVALID_INPUT","message":"请修正字段"}`

### OP-24　P5 计划

`GET /api/v1/batches/{batch_id}/test-cases` · R05.02、R06.01 · AC-16/19

计划已生成，REPORT_READY 支持只读回看。返回 batch_id:ID、version:I、plan_revision:I、plan_digest:D、cases:Case[] 及平铺的 ExportState 两字段。yaml_raw 仅脱敏展示，编辑通过 OP-25 结构化字段。无路径参数路由 `param_state="not_applicable"`（不计入已验证前置样本），缺参标 `missing`，写默认不勾选。仅配 `expected_statuses` 未配响应体断言时，动态通过的 `evidence_scope` 须注明“仅验证 HTTP 状态码”。

请求示例 无体

成功 200

```json
{
  "batch_id": "b1",
  "version": 3,
  "plan_revision": 1,
  "plan_digest": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "readonly_export_eligible": true,
  "export_ineligible_reason": null,
  "cases": [
    {
      "case_id": "c1",
      "method": "GET",
      "path": "/reports/export",
      "role": "normal_user",
      "selected": true,
      "is_mutating": false,
      "path_params": {},
      "param_state": "not_applicable",
      "request_template": {},
      "original_expected": {
        "expected_statuses": [
          403
        ]
      },
      "custom_expected": null,
      "override_reason": null,
      "overridden_at": null,
      "overridden_by": null,
      "linked_req_version": "v1",
      "overrides_requirement_expectation": false,
      "yaml_raw": "method: GET"
    }
  ]
}
```

异常 409　`{"code":"STATE_CONFLICT","message":"当前阶段不允许此操作"}`

### OP-25　P5 保存

`PUT /api/v1/batches/{batch_id}/test-cases` · R05.02、R06.01 · AC-16/19

K，WAITING_HUMAN 且事务内复查 cancel_requested=false（已请求取消返 409 STATE_CONFLICT）。体 expected_plan_revision:I、cases:全量数组，每项 case_id:ID、selected:B、path_params:参数名到 S、custom_expected:Expected~（null 恢复原值）、override_reason:S~（偏离时必填）；confirm_readonly_export?:B=false 仅 true 时在同一事务写 approval_records(action=readonly_export)，绑定新 plan_revision 和 plan_digest，不触发动态执行。禁止新增、遗漏、重复 ID 或改方法。原预期、关联版本、时间与人员由服务补全，覆盖通过只记 PASSED_CUSTOM。原态，重算摘要，两个版本各加一，旧批准失效，返回 Batch。旧修订新键拒绝。

请求示例 `{"expected_plan_revision":1,"cases":[{"case_id":"c1","selected":true,"path_params":{},"custom_expected":{"expected_statuses":[200]},"override_reason":"观察现状"}]}`

成功 200

```json
{
  "batch_id": "b1",
  "project_id": "p1",
  "version_ref": "v1",
  "mode": "whitebox",
  "environment": "local",
  "target_base_url": "http://127.0.0.1:8000",
  "execution_scope": null,
  "cancel_requested": false,
  "status": "WAITING_HUMAN",
  "version": 4,
  "plan_revision": 2,
  "plan_digest": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "report_revision": 0,
  "build_consistency": "unverifiable",
  "contract_consistency": "unverifiable",
  "counts": {
    "pass": 0,
    "fail_confirmed": 0,
    "insufficient_evidence": 0,
    "needs_human_review": 0
  },
  "error_code": null
}
```

异常 409　`{"code":"PLAN_MODIFIED","message":"计划已变化，请刷新"}`

### OP-26　P5 核准

`POST /api/v1/batches/{batch_id}/resume` · R05.02、R06.02 · AC-16/20

K，WAITING_HUMAN 且事务内复查 cancel_requested=false（已请求取消返 409 STATE_CONFLICT）。体 action:run_dynamic/static_only_report、expected_version:I。动态另必填 expected_plan_revision:I、plan_digest:D，confirm_mutating?:B=false。计划过期优先 PLAN_MODIFIED，后验版本、所选非空、服务端风险、项目禁用、写确认、认证角色引用（均取该批次冻结快照）。从未配置的角色默认未选并记 SKIPPED_MISSING_CRED，不影响其他角色。已选角色原有会话凭证因重启丢失则 409 SECRET_REAUTH_REQUIRED，唤起 D3（通过 OP-07 传 batch_id+role 原位补填冻结引用）。失败原态零出站。单事务批准、DYNAMIC_TESTING、version+1、PENDING、回执，提交后执行，返回 Batch。静态仅传 action 和版本，跳过动态预检，记空批准进 REPORT_GENERATING，落盘可读后 REPORT_READY。

请求示例 `{"expected_version":3,"action":"run_dynamic","expected_plan_revision":1,"plan_digest":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}`

成功 202

```json
{
  "batch_id": "b1",
  "project_id": "p1",
  "version_ref": "v1",
  "mode": "whitebox",
  "environment": "local",
  "target_base_url": "http://127.0.0.1:8000",
  "execution_scope": "dynamic",
  "cancel_requested": false,
  "status": "DYNAMIC_TESTING",
  "version": 4,
  "plan_revision": 1,
  "plan_digest": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "report_revision": 0,
  "build_consistency": "unverifiable",
  "contract_consistency": "unverifiable",
  "counts": {
    "pass": 0,
    "fail_confirmed": 0,
    "insufficient_evidence": 0,
    "needs_human_review": 0
  },
  "error_code": null
}
```

异常 409　`{"code":"SECRET_REAUTH_REQUIRED","message":"请补填会话凭证","scope":"target","roles":["admin"]}`

静态请求 `{"action":"static_only_report","expected_version":3}`。写未确认返回 400 `{"code":"MUTATING_CONFIRM_REQUIRED","message":"请二次确认写操作"}`。

### OP-27　P5 导出 pytest

`GET /api/v1/batches/{batch_id}/test-cases/export` · R06.02 · AC-20

WAITING_HUMAN 或 REPORT_READY（且 cancel_requested=false），须有匹配修订和摘要的动态批准或只读确认。重算选中且已批且无副作用且参数非 missing（not_applicable/provided_unverified/verified_precondition）的交集，空集拒绝。200 application/zip 附件，下例为包内 manifest.json，case_ids:ID[]、env:S[] 占位符。无真实值、不含写项。

请求示例 Accept: application/zip

成功 200

```json
{
  "case_ids": [
    "c1"
  ],
  "env": [
    "${ENV_NORMAL_USER}"
  ]
}
```

异常 409　`{"code":"STATE_CONFLICT","message":"当前阶段不允许此操作"}`

### OP-28　报告详情

`GET /api/v1/batches/{batch_id}/report` · R07.01 · AC-23

仅 REPORT_READY，返回 Report 当前完整修订，含 by_status、case_attempts_summary 与带 finding_id/report_revision 的 exceptions，无总分；counts 固定为原始发现口径，delivery_recommendation 基于复核后有效结论计算。未完成 409，刷新批次。

请求示例 无体

成功 200

```json
{
  "batch_id": "b1",
  "report_revision": 1,
  "delivery_recommendation": "BLOCKED",
  "delivery_reasons": [
    "未豁免阻塞项"
  ],
  "build_consistency": "unverifiable",
  "contract_consistency": "unverifiable",
  "execution_scope": "static_only",
  "strict_offline": true,
  "requirements": 1,
  "checkpoints": 1,
  "findings": 1,
  "cases": 0,
  "counts": {
    "pass": 0,
    "fail_confirmed": 1,
    "insufficient_evidence": 0,
    "needs_human_review": 0
  },
  "by_status": {},
  "case_attempts_summary": [],
  "untested": [
    "动态"
  ],
  "exceptions": [],
  "entries": [
    {
      "finding_id": "f1",
      "checkpoint_id": "CP-01",
      "req_id": "REQ-003",
      "title": "缺显式 403",
      "category": "doc_missing",
      "severity": "High",
      "is_blocking": true,
      "verdict": "fail_confirmed",
      "evidence_source": "deterministic_openapi",
      "evidence_scope": "契约声明",
      "location_ref": "GET /reports/export",
      "path_valid": true,
      "symbol_aligned": null,
      "evidence_support": "supported_by_fact",
      "evidence_verified": true,
      "next_action": "补契约"
    }
  ]
}
```

异常 409　`{"code":"STATE_CONFLICT","message":"当前阶段不允许此操作"}`

### OP-29　报告下载

`GET /api/v1/batches/{batch_id}/report/export` · R07.01 · AC-23

REPORT_READY。查询 format:html/md 必填，report_revision?:I 省略取最新，指定时精确导出 report_snapshots(batch_id, report_revision) 对应修订（严禁混入后续修订的新复核处置），不存在返回 404 NOT_FOUND，禁止回退最新。返回 text/html 或 text/markdown 自包含脱敏附件，Content-Disposition 含文件名，X-Report-Revision:I。下例为等价 JSON 元数据，实际响应体是文件，修订号同时呈现在正文。

请求示例 ?format=md&report_revision=1

成功 200

```json
{
  "filename": "b1-r1.md",
  "report_revision": 1
}
```

异常 400　`{"code":"INVALID_INPUT","message":"请修正字段"}`

### OP-30　M1b 预留占位

GET /api/v1/projects/{project_id}/compare · R07.02 · AC-24。回归对比。

### OP-31　M2 预留占位

GET /api/v1/batches/{batch_id}/graph · R04.02 · AC-14。关系图。

### OP-32　M1a CLI 评估，M1b HTTP 预留占位

POST /api/v1/eval/runs · R08.01 · AC-25。M1a 不注册 HTTP，无头、路径参数或查询，访问返回 404 NOT_FOUND。管理员本机同步执行 devaudit eval --suite demo-report-app --experiment E0-static。必填 suite:S 仅内置样本、experiment:E0-static/E0/E1。隔离靶场，E1 仍需模型授权，动态仍须核准；重复创建独立 eval_runs，完成后事务写结果，失败不得伪记成功。CLI 逐行 JSON 示例，非 HTTP 响应。

```jsonl
{"suite":"demo-report-app","experiment":"E0-static"}
{"run_id":"r1","experiment":"E0-static","metrics":{"checkpoint_coverage":1,"verdict_accuracy":1,"fpr":0,"fnr":0,"positive_pass_rate":null,"category_accuracy":1,"location_accuracy":0.8,"out_of_scope_misjudgments":0,"ai_schema_pass_rate":null,"duplicate_rate":0,"extra_findings_count":0},"security_pass":null}
{"code":"INVALID_INPUT","message":"实验不属于本期"}
```

run_id:ID、experiment 同输入、security_pass:B~ 专项是否通过、metrics 各字段依次为覆盖、判定、误报、漏报、正向通过、类别、定位、范围外误报次数、AI 一次合规、重复、多余报警数。次数和数量 N，率为 [0,1] 数值或 null（N/A）。退出 0 达标、1 未达标、2 参数或配置错误。仅展示格式，非实测。

### OP-33　M1b 预留占位

GET /api/v1/eval/runs · R08.02 · AC-26。评估历史。M3/M4 预留占位沿用 OP-04/15/23 的目标分层、浏览器、交叉验证、记忆与登录扩展，不分配新号，不接受本期越界字段。所有预留 HTTP 路由本期不开放。

## 冻结记录与准入待验证项

双端已核对并冻结 Config 全量替换与相对路径别名、双源契约探测、单项目单活动批次、批次目标冻结与 D3 批次原绑定补填、取消竞态锁、`CANCELLED/FAILED` 未知写核对、复核有效结论与历史快照隔离、列表分页、K、D2 下载、SSE 游标及下载头（详见[预审裁决单](M1a设计一致性预审与裁决单.md) R-01～R-06 与 F-01～F-11）。devaudit scan 按基线 04 及 R-04 返回退出码：0 表示 READY_TO_SHIP 或 CONDITIONAL 无阻塞放行，1 表示 BLOCKED，2 表示 UNDETERMINED 或 --non-interactive（默认 --on-gate stop）遇隐私、人工卡点停止，3 表示配置冲突或运行错误；传 --non-interactive --on-gate static-only 时仅允许在 D2 走 fallback_deterministic、在 P5 走 static_only_report 产出纯静态报告（按实际交付建议返 0/1/2），严禁默认同意。devaudit eval 的 0、1、2 分别表示达标、未达退出线、参数或配置错误。

R-06 三项默认策略随冻结生效：strong_build_check 项目级高级开关默认 false；远程 HTTP(S) openapi_ref 须先由用户显式调用 OP-05 缓存脱敏契约快照，静态节点不联网；devaudit purge（统一 `--batch` 或 `--older-than-days`）默认温和清理终态批次的预览、脱敏报文、临时索引、事件及独立检查点，跳过活动批次和含未核对 UNKNOWN_OUTCOME 写结果的批次，保留批准、结论、复核历史和报告摘要，不可逆物理删除另行批准。

测试设计按每节 AC 正反例（含 AC-16 拆双独立批次、AC-20 拆 0/1 次双中断点）与 ENG-01 对照，正式测试待 M1a 全量开发集成后统一启动。冻结后仅可兼容增补可选字段；改变必填、枚举含义、权限或事务须联审并同步四文档。

## 联调补充与边界样例

OP-32 上方三行是独立 JSON 消息，按请求、成功、失败顺序展示。OP-07 新建 AI 引用由本地工作区持有，绑定配置后只允许该配置使用。OP-08 不回传引用；D3 补模型密件时由服务依据原配置解析，既有模型补填必须提供 ai_profile_id:ID。补目标密件在 P2 按 project_id+role 检查，在 D3 按 batch_id+role 从冻结 `audit_batches.input_snapshot_json` 解析原绑定引用，不得改变凭证作用域或读取改动后的 `project_inputs`（原绑定不可用返 409 STATE_CONFLICT）。等待态以外若重启时尚有已批准但未派发用例，OP-18 提示补填；OP-07 成功后由恢复器重新核对批准及引用，禁止重新提交 OP-26。

|分支|边界响应示例|前端动作|
|---|---|---|
|OP-13 结构失败|200 `{"status":"failed","latency_ms":16,"json_valid":false,"capability_tags":[],"error_code":"INVALID_MODEL_JSON"}`|显示失败，允许修正后重检|
|OP-17 预览失效|409 `{"code":"PAYLOAD_DIGEST_MISMATCH","message":"接收方或内容已变化"}`|丢弃旧确认，重取 OP-16|
|OP-26 补凭证|409 `{"code":"SECRET_REAUTH_REQUIRED","message":"请补角色凭证","scope":"target","roles":["normal_user"]}`|停留 P5，补齐后原键原体重试|
|OP-26 双标签页|409 `{"code":"PLAN_MODIFIED","message":"计划已变化"}`|刷新 OP-18/24，不自动核准|
|OP-26 项目禁写|400 `{"code":"PROJECT_POLICY_VIOLATION","message":"当前项目禁止该操作"}`|移除禁止项，二次确认不能突破|
|OP-23 旧修订|409 `{"code":"BATCH_VERSION_CONFLICT","message":"报告已有新修订"}`|重读 OP-22/28，用户重新判断|
|通用越权|403 `{"code":"ORIGIN_DENIED","message":"来源未授权"}`|停止操作，不展示受保护数据|

操作演示的 URL、标识、摘要与版本均为独立占位。以模板中的实际路径变量发请求，K 每次新意图生成新值。OP-16 分页以接收方和待发任务的固定次序遍历，末页空不改变摘要。OP-27 和 OP-29 无 JSON 成功包裹。
