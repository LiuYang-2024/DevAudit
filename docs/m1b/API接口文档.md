# DevAudit M1b｜API接口文档

> v0.3-M1b-frozen · 已冻结（依据 [M1b预审裁决单](M1b设计一致性预审与裁决单.md) MB-01～MB-07 对齐）  
> PROJ-003 DevAudit · 2026-12-25 · main@b54eaf4 · 相对 [M1a API](../m1a/API接口文档.md) 与 [M1a 数据库](../m1a/数据库设计.md) v0.3-M1a-frozen 的已冻结增量技术契约。依据 baseline_v0.3 的 01、03、08、11。未实施、未执行迁移或测试。

**兼容基线**　保留 M1a 15 条 AC、15 张原表的既有数据与约束语义、OP-01～29 已开放行为和 136 项回归语义。预留入口按下文开放。缺少扩展数据按旧版解释，不反写历史。

## 公共协议与清单（OP-01～34 · AC-07/08/11/21/24/26）

下列路径统一加 /api/v1。继承冻结稿同号全文与字典，示例为合成增量片段，D 在例中以 <摘要> 代指 64 位小写 SHA-256。ID 为非空 ASCII 字母数字、下划线或短横线，S 非空串，B 布尔，I 正整数，N 非负整数，T 为 UTC RFC3339，? 可省，~ 可空。JSON 禁未知输入。L 为 page/page_size 正整数，建议 1/20，上限 100，Page 含 items、page、page_size、total，越界空页。GET 无体无副作用，未声明无额外参数，默认 200。

只限本机管理员和当前工作区，沿父链验权。复核人、学习者为交互视角，未新增账号权限。回环 Host、浏览器会话 Cookie 与写操作同源 Origin，或互斥 CLI X-DevAudit-Token。401 LOCAL_AUTH_REQUIRED、403 ORIGIN_DENIED、跨域或不存在 404 NOT_FOUND。K 要求 Idempotency-Key，工作区、操作、资源、键唯一，同体回放首个成功响应，异体 409 IDEMPOTENCY_CONFLICT。预检失败不缓存、不出站。无 K 的 PUT/PATCH 按节内版本与同值处理。所有响应和日志脱敏。

错误体例 {"code":"STRICT_OFFLINE_CONFLICT","message":"离线策略禁止此接收方"}。400 INVALID_INPUT、UNSAFE_PATH_OR_SSRF_BLOCKED、PROJECT_POLICY_VIOLATION、STRICT_OFFLINE_CONFLICT，409 STATE_CONFLICT、SECRET_REAUTH_REQUIRED、PLAN_MODIFIED、BATCH_VERSION_CONFLICT、PAYLOAD_DIGEST_MISMATCH，504 UPSTREAM_TIMEOUT，500 INTERNAL_ERROR。加载禁重按，空页给引导，成功重读资源，冲突刷新并由人确认，401 重兑、403 禁操作，超时先查进度。

|处理|操作清单|
|---|---|
|原样继承|OP-01、05～07、19～20、23、29，OP-32 CLI|
|兼容增补或沿用门禁|OP-02～04、08～11、13、15～18、21～22、24～28|
|开放预留|OP-12、14、30、32 HTTP、33|
|未开放与新增批准|OP-31 仍留 M2；OP-34 已按 MB-01 批准新增（仅历史已发布批次分页）|

## P3 模型（R02.03 · OP-08～13 · AC-07）

- OP-12 GET /ai-profiles/detect-local → {"items":[{"allowlist_id":"gemini","provider_mode":"local_cli_agent","label":"Gemini","availability":"missing","models":[]}],"warnings":[]}。ID、两种 Agent 模式、label:S、availability:available/missing/blocked、models:S[] 为核准模型，warnings:S[]。无查询、不分页、不启动程序。目录异常隔离对应项，空列表合法。
- OP-09 POST /ai-profiles，K，201 Profile。例 {"label":"本机候选","provider_mode":"local_cli_agent","allowlist_id":"gemini","model_name":"demo"}。OP-10 PATCH /ai-profiles/{id} 非空子集，如 {"label":"候选二"} → 200 Profile。Agent 分支必填 allowlist_id:ID、model_name:S，二者须匹配可用目录。preset_type 固定 custom、base_url 由服务解析（CLI 无此值），禁止客户端提供两者。declared_strict_local 只能 false。CLI 不收 secret_ref，HTTP/MCP 仅按目录鉴权要求引用 OP-07。label、timeout_sec、is_default 沿用。切换模式先清旧分支专属字段和失效凭证，再验证完整新分支，同值不变，原模式禁非空 allowlist_id。
- OP-08 GET /ai-profiles，L → Page<Profile>。Profile 追加 allowlist_id?:ID~，例 {"id":"m2","provider_mode":"http_mcp_agent","allowlist_id":"agent01","model_name":"demo","secret_mask":"***"}。OP-11 DELETE /ai-profiles/{id} → {"deleted":true}，路由或活动快照引用中 409 STATE_CONFLICT。
- OP-13 POST /ai-profiles/{id}/self-check，例 {"project_id":"p1","strict_offline":false} → {"status":"ok","latency_ms":12,"json_valid":true,"capability_tags":["alignment"],"error_code":null}。项目或请求任一离线则两种 Agent 均 400 STRICT_OFFLINE_CONFLICT。自检更新记录，无业务数据，结构错 200 failed / INVALID_MODEL_JSON。命令字符串、参数模板或伪造 ID 均 400 INVALID_INPUT。

## P2/P3 与 D2（R02.04 · OP-02～04/14～18 · AC-08/07）

OP-02 POST /projects（K，201）、OP-04 PUT /projects/{project_id}/inputs（200，全量 Config）→ Project。ai_provider_mode 新增上述两值，启用必填同模式 ai_profile_id。OP-03 GET /projects/{project_id} → Project 可选顶层 routing，复用详情避免新增读接口，OP-04 不改路由。项目 disabled 总关闭，显式 disabled 配置可关闭单节点。

OP-14 PUT /ai-routing，例 {"project_id":"p1","expected_revision":0,"routes":{"embedding":null,"alignment":"m2","test_gen":"m1","cross_verify":null}}。project_id:ID、expected_revision:N、routes 四键齐全，值 ID~，null 继承项目，允许默认的上下文再回退工作区默认，最后禁用。返回 Routing 如 {"revision":1,"routes":{"embedding":null,"alignment":"m2","test_gen":"m1","cross_verify":null},"effective":{"embedding":null,"alignment":"m2","test_gen":"m1","cross_verify":null},"active_nodes":["alignment","test_gen"]}。revision:N 初始 0，effective 同键，未启用或禁用为 null，active_nodes 为本期可执行节点名数组。事务内整组替换，内容相同不增版，异值旧版 409 STATE_CONFLICT。越权引用 404，离线冲突 400。仅后续批次生效。

OP-15 POST /projects/{project_id}/batches（K，无体）→ 202 Batch，例 {"batch_id":"b1","version":1}。OP-18 GET /batches/{batch_id} → Batch，增 routing?:Routing、missing_ai_profile_ids?:ID[]，D3 逐配置按 OP-07 原绑定补填。单项目单活动批次，冲突 409。

OP-16 GET /batches/{batch_id}/privacy-preview，L、include_payload?:B=false、download?:B=false（下载需含载荷）。例 ?include_payload=true → {"payload_digest":"<摘要>","receivers":[{"host":"cli:gemini","model":"demo","nodes":["alignment"],"ai_profile_id":"m2"}],"categories":["contract"],"fragments":1,"filtered":0,"payload":{"items":[{"task_id":"t1","node_type":"alignment","payload":{}}],"page":1,"page_size":20,"total":1}}。保留 host/model，增 nodes?:节点名数组、ai_profile_id?:ID。接收方全列，载荷默认 null，分页给实际脱敏包，下载全量。CLI 标识及受管上游均须披露，未知去向禁用。

OP-17 POST /batches/{batch_id}/privacy-consent，K，例 {"expected_version":2,"payload_digest":"<摘要>","decision":"allow_once"} → Batch 片段 {"status":"AI_ANALYZING","version":3}。仅 WAITING_PRIVACY，fallback_deterministic 零模型。全清单绑定节点、端点、模型版本和脱敏包，任一变化 409 PAYLOAD_DIGEST_MISMATCH，禁止局部补发。

## P2/D1 文档（R03.03 · OP-02～04/15/21/22 · AC-11）

Config 增 manual_api_doc_path?:S~，例 {"manual_api_doc_path":"./docs/api.md"}。授权根、链接与别名同 requirements_path，OP-04 省略或 null 清空，保存返回相对别名，非法路径 400 UNSAFE_PATH_OR_SSRF_BLOCKED。OP-15 自动触发。OP-21 GET /batches/{batch_id}/findings，L → Page<Finding>，例 {"checkpoint_id":"CP-04","category":"contract_mismatch","location_ref":"docs/api.md#response"}。OP-22 GET /findings/{finding_id} → 原详情增 locations?:Location[]，例 {"locations":[{"kind":"md","ref":"docs/api.md#response","start":18,"end":18,"field":"createdAt"},{"kind":"ast","ref":"src/api/report.py","start":42,"end":43,"field":"created_at"}]}。kind:md/openapi/ast，ref:S 别名含锚点或 JSON Pointer，start/end?:I 从 1 起含两端，文本必给，field?:S。缺证注明原因，禁止伪造定位。

## P5 批准（R06.03 · OP-22/24～28 · AC-21）

- OP-24 GET /batches/{batch_id}/test-cases → 原计划增 fuzz?:Summary。例 {"available":true,"enabled":false,"case_ids":[],"max_requests":20,"sample_digest":null,"reason":null}。前两项 B，case_ids:ID[] 为服务端计算的只读交集，max_requests:N 为本次额外请求上界（默认硬上限 20），sample_digest:D~，reason:S~。无此对象按关闭。仅内置隔离样本及 environment='local' 本机回环目标可用（硬禁 dev/staging/prod 及非回环）。
- OP-25 PUT /batches/{batch_id}/test-cases，K。原 expected_plan_revision 与全量 cases 不变，增 fuzz_enabled?:B=false，例 {"expected_plan_revision":1,"cases":[{"case_id":"c1","selected":true,"path_params":{},"custom_expected":null,"override_reason":null}],"fuzz_enabled":true} → Batch 片段 {"plan_revision":2,"plan_digest":"<摘要>"}。保存后重取 OP-24，不执行。无资格或超预算 400 PROJECT_POLICY_VIOLATION。
- OP-26 POST /batches/{batch_id}/resume，K。例 {"action":"run_dynamic","expected_version":4,"expected_plan_revision":2,"plan_digest":"<摘要>","confirm_fuzz":true} → 202 Batch 片段 {"status":"DYNAMIC_TESTING","version":5}。confirm_fuzz?:B=false 必须匹配动态计划开关，错配 409 PLAN_MODIFIED。仅 WAITING_HUMAN 可批，独立于 confirm_mutating。静态报告不传扩展开关、不执行。原计划关闭时沿旧摘要算法。
- OP-27 GET /batches/{batch_id}/test-cases/export 沿旧只读导出，排除扩展样本。OP-22 与 OP-28 GET /batches/{batch_id}/report 的 Attempt 增 runner?:httpx/schemathesis，例 {"runner":"schemathesis","actual_status":500,"exec_status":"ASSERTION_FAILED"}。扩展结果单列，不覆盖原用例最后状态。

## P6 对比（R07.02 · OP-30/34 · AC-24）

OP-34（MB-01 已批准）GET /projects/{project_id}/batches，L，只列可见 REPORT_READY，启动时间、ID 倒序。例 ?page=1 → Page<Side>。OP-01 只有最近批次，单独列表避免项目详情无限膨胀。Side 示例 {"batch_id":"b1","version_ref":"v1","report_revision":1,"build_consistency":"verified_match","contract_consistency":"unverifiable","execution_scope":"dynamic","delivery_recommendation":"BLOCKED"}，类型继承 Batch/Report。

OP-30 GET /projects/{project_id}/compare?base_batch_id=b1&target_batch_id=b2。两个 ID 必填且不同，同项目、按请求方向，未发布 409 STATE_CONFLICT。支持 L、kind?:以下五值，base_revision/target_revision?:I 成对传递用于续页锁定，修订变动 409 BATCH_VERSION_CONFLICT。返回 base、target 各 Side，counts 五键 N 为筛选前总数，changes:Page<Change> 按 kind、检查点、匹配键排序。示例片段

~~~json
{"counts":{"new_issue":0,"fixed_verified":0,"regressed":0,"evidence_upgraded":0,"untested_in_target":1},"changes":{"items":[{"kind":"untested_in_target","checkpoint_id":"CP-09","base_finding_id":"f1","target_finding_id":null,"attempt_ids":[],"reason":"目标仅静态"}],"page":1,"page_size":20,"total":1}}
~~~

Change 含 kind 枚举、checkpoint_id:S、两侧 finding_id:ID~、目标 attempt_ids:ID[]、reason:S。五类依次为新增、实际原预期验证修复、通过后失败、缺证补实、本次未测。分类优先级见[详细设计](后端详细设计.md)。未测不可显示为已修复。

## P8 评估（R08.02 · OP-32/33 · AC-26）

OP-32 POST /eval/runs，K，例 {"suite":"demo-report-app","experiment":"E1b","ai_profile_id":"m1","strict_offline":false} → 202 {"run_id":"r1","batch_id":"b1","status":"STATIC_SCANNING"}。suite 固定，experiment:E0-static/E0/E1/E1b。ai_profile_id?:ID 仅 E1/E1b 可用，省略取合规默认，E1 仅 BYOM，E1b 允许 BYOM 或受信 CLI。strict_offline?:B 仅加严服务策略。拒绝自定义目标、脚本或数据集。缺配置 400 INVALID_INPUT，活动冲突 409 STATE_CONFLICT。run_id、batch_id 为 ID，status 沿 BatchStatus。OP-18/19/20 查进度、事件、取消，D2、P5 原门禁不变。

OP-33 GET /eval/runs，L，例 ?experiment=E1b&page=1，另可传 run_id?:ID。按创建时间、ID 倒序，Page<Run> 包含活动与历史。Run 示例

~~~json
{"run_id":"r1","batch_id":"b1","suite":"demo-report-app","experiment":"E1b","status":"WAITING_HUMAN","created_at":"2026-12-25T01:00:00Z","comparable":false,"reason":"等待核准","metrics":null,"security_pass":null,"experiment_snapshot_json":{"experiment":"E1b","dataset_version":"demo-b","rule_version":"v1","workflow_version":"v1","prompt_version":"v1","model_provider":"byom_api","model_name":"demo","model_version":null,"retrieval_config":{}}}
~~~

历史 CLI 的 batch_id、status 可 null，不推断成功。created_at:T，comparable:B，reason:S~，security_pass:B~ 单列，experiment_snapshot_json 为脱敏对象，版本 S~，可增 routing、适用检查点集合、评分版本。metrics 对象未完成为 null。按数据集、适用集合、口径版本和范围判可比，跨版只展示共同集合有分子分母的结果。可选 breakdown 为各率到 {numerator:N,denominator:N} 映射，common_metrics 为共同集同构指标。零分母 null，率为 0～1，次数 N。

|metrics 字段|口径|
|---|---|
|checkpoint_coverage / verdict_accuracy|有输出数 / 适用数，理想判定命中数 / 适用数，冲突判错|
|fpr / fnr / positive_pass_rate|正常误判数 / 正常数，漏报数 / 适用缺陷数，正常明确通过数 / 正常数|
|category_accuracy / location_accuracy|类别正确数 / 有候选数，命中独立标准位置数 / 有标准位置且有候选数，缺位置计错，±3 行、同函数或规范契约节点匹配|
|ai_schema_pass_rate / duplicate_rate|一次通过结构及证据核验数 / 调用数，重复条数 / 输出条数|
|out_of_scope_misjudgments / extra_findings_count|范围外误判次数、未匹配检查点的多余报警数|

## 冻结记录（MB-01～MB-07）

OP-34 编号、受管 Agent 白名单目录、项目总开关与项目级 OP-14 路由、Schemathesis 内置靶场 + local 回环上限（<=20）、OP-32 异步复用门禁与 D4 内存搜索均已按 [M1b预审裁决单](M1b设计一致性预审与裁决单.md) 正式冻结。M1b 前后端同步升级，P2 编辑页保留 `manual_api_doc_path` 相对别名不误清。冻结后仅可兼容增补可选字段。
