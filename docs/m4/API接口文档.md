# API接口文档

> PROJ-003 DevAudit · v0.3-M4-frozen · 已冻结
> 2026-12-25 · main@dd4e0bc · ADR-070 / ADR-071 / ADR-072 · 已按 [M4设计一致性预审与裁决单](M4设计一致性预审与裁决单.md) 正式冻结。

## 1. 契约边界

承接 [M3 契约](../m3/API接口文档.md) 与 [现行路由](../../backend/src/devaudit/api/http.py)。以下省略 `/api/v1`。OP-01～35 的方法、路径、鉴权、响应码、必填项及默认行为保持；只增加可选成员或区分联合分支。无新状态、SSE 类型或实验编号。成功默认 200，JSON 直接返回对象，敏感响应 no-store。

- 继续 Gate 单 Host（localhost、127.0.0.1、[::1] 加服务端口）。浏览器 devaudit_session（HttpOnly、SameSite=Strict）写入必须唯一同源 Origin；本机 CLI 单 X-DevAudit-Token，不得混 Cookie，可缺 Origin。新路由任何已带 Origin 必须唯一等于 `http://{host}`。不开放 CORS。管理员即本地认证主体 local_admin，离线分享件无操作权限。
- workspace 由服务端确定。先查项目归属与 ordinary，再对规则双重过滤；发现反查 batch → project。跨域资源与不存在统一 404，评估项目禁用新增业务。ID 与幂等键沿用 `[A-Za-z0-9_-]{1,160}`。严格类型，禁未知键、重复键、重复查询、非有限数，JSON 请求上限 262144 B。
- K 表示唯一 Idempotency-Key，OP-23/37/38 必须携带。按 workspace、op、资源、K 隔离，规范 JSON 摘要同键异体 409；鉴权先于重放。23/37 同事务持久回执，38 仅进程内防重。OP-02 沿用 K，OP-04 全量 PUT，OP-07 仍仅内存写入。旧 OP-02 摘要排除缺省新增项，OP-23 摘要省略 false，保留旧 model_dump 其余默认值及既有归一逻辑。

新增操作须同步注册 ROUTES、BODY、parse_query、perform 与 K 校验。OP-37 同时读取两个路径参数，禁止仅使用旧的首项 rid。OP-36 将 page/page_size 显式转换为整数，OP-37/38 禁查询串。OP-04 保存与 current 读回须对称映射新增策略，不能仅扩展 DTO。

## 2. S1 · 人工复核与项目规则

**OP-23 POST /findings/{finding_id}/review · K** 增可选严格布尔 `promote_to_memory=false`。true 仅 REPORT_READY、当前正整数修订、非空 trim 后 reason、可构造精确签名且下列两种裁决。保留原 approve_exception 前置、attempt 限制和 resolve_unknown_outcome 分支。不得提交签名、项目、reviewer 或规则 ID。

```json
{"decision":"approve_exception","reason":"本期经业务负责人批准延期","expected_report_revision":2,"promote_to_memory":true}
```

```json
{"report_revision":3,"delivery_recommendation":"CONDITIONAL","memory_rule_id":"mr_1"}
```

mark_false_positive 同形。首次创建回 ID，已启用同签名同决定复用 ID 并留本次复核；停用或不同决定返回 409 MEMORY_RULE_CONFLICT，整笔不落库。管理员可取消勾选仅复核，或先管理旧规则再另行提交。普通请求响应不变。

**OP-36 GET /projects/{project_id}/memory-rules** 只读，沿 Page 的 page≥1 默认 1、page_size 1..100 默认 20，含停用项，created_at 降序、id 升序。空页 items=[]。reason 仅清洗后管理端可读，签名明细不返回原始路径参数。

```json
{"page":1,"page_size":20,"total":1,"items":[{"memory_rule_id":"mr_1","project_id":"p1","checkpoint_id":"cp_7","category":"impl_defect","operation":"GET /orders","req_id":"R7","role":"reader","decision":"approve_exception","reason":"本期经业务负责人批准延期","source_review_id":"rv_1","enabled":true,"version":1,"created_at":"2026-12-25T01:00:00Z","updated_at":"2026-12-25T01:00:00Z"}]}
```

**OP-37 POST /projects/{project_id}/memory-rules/{rule_id} · K**，资源键为项目与规则 ID 的无歧义组合。action 枚举 disable / enable / delete，expected_version 正整数。相同目标状态且版本正确返回原版本；变更加一。delete 物理移除，响应 enabled=false、deleted=true、version 为删除前版本加一。项目鉴权后先查回执再查行，同键可重放删除；新键查已删 404。无批量创建、修改匹配范围或导入接口。

```json
{"action":"disable","expected_version":1}
```

```json
{"memory_rule_id":"mr_1","enabled":false,"deleted":false,"version":2}
```

## 3. S2 · 先换后存

先用 OP-02 建项目或 OP-04 保存可信 base_url，再依次执行下列操作。草稿不能覆盖出站主机。所有示例均为结构占位。

**OP-07 POST /secrets/session** 增 scope=login_exchange，project_id、非匿名 role 必填，禁止 batch_id、ai_profile_id、secret_ref。专用 value 为严格二元对象，两个非空字符串各 1..4096 字符，拒绝 CR/LF/NUL。仅 value 跳过通用入参扫描，专用分支分别 remember 后以不透明引用入独立池。ai/target 仍用原 string。返回同 OP-38 结构，其中 secret_ref 属登录池。

```json
{"scope":"login_exchange","project_id":"p1","role":"reader","value":{"account_input":"<临时账号>","pass_input":"<临时密文>"}}
```

**OP-38 POST /projects/{project_id}/login-exchange · K**。仅使用该项目已保存目标及当前管理员提交的声明。login_ref 即 OP-07 返回引用，绑定工作区、项目、角色、首次使用的声明和目标；每次显式换取使用新登录引用。无任意 URL 参数。成功只返回新 target 引用和固定掩码。

```json
{"role":"reader","login_ref":"session:input_example","login_exchange":{"endpoint_path":"/login","method":"POST","content_type":"json","body_template":{"account_field":"username","pass_field":"password"},"extract_from":"json_path","extract_key":"data.token","inject_as":"bearer"}}
```

```json
{"secret_ref":"session:target_example","secret_mask":"***"}
```

同 K 同体仅重放仍有效的内存结果，处理中或已失效报 409 STATE_CONFLICT。锁内登记 K 并消费 login_ref 的显式使用权再发 POST，失败也不自动重送；不同 K 不可复用。重启引用全失效，需重新输入。无持久回执、凭证摘要或网络补偿。

**OP-04 PUT /projects/{project_id}/inputs** 的 config 片段如下，OP-03 的 config 回显同形。auth_profiles[].secret_ref 仍必填；声明、目标、角色须与换得引用完全绑定，编辑后须重换；原引用同配置可保留，缺值须补给后执行。OP-02 创建时无项目归属，先不传换取角色。OP-15 仅冻结声明和 target 引用，OP-18 可回显黑盒策略与 login_exchange_roles（冻结声明的角色名数组，缺省为空），不附登录输入。

```json
{"auth_profiles":[{"role":"reader","type":"bearer","secret_ref":"session:target_example","login_exchange":{"endpoint_path":"/login","method":"POST","content_type":"json","body_template":{"account_field":"username","pass_field":"password"},"extract_from":"json_path","extract_key":"data.token","inject_as":"bearer"}}]}
```

|声明字段|约束|
|---|---|
|endpoint_path、method、content_type|单斜杠开头的同源路径，长度 1..256，仅 ASCII 字母数字、下划线、短横与分隔斜杠；禁双斜杠、编码、查询、片段。仅 POST，json 或 form|
|body_template|只接受上例两个不同字段名，按位绑定内存输入；无自定义字面值、脚本、插值、嵌套或文件|
|extract_from、extract_key|json_path 为 1..8 个点分标识符，仅对象逐层取唯一字符串；cookie 取唯一同名 Set-Cookie 值；header 取单一同名响应头，禁多值、跳转及整组 Cookie|
|inject_as、inject_name|bearer 省略名称，type=bearer；header 必填且等于 header_name，type=api_key_header，沿用 Auth 禁用头；cookie 必填名称，type=cookie，Vault 组合单个 name=value，禁分隔符注入|

标识符/字段名 `[A-Za-z_][A-Za-z0-9_-]{0,63}`，头名大小写不敏感。配置只存标识符，诸如 password 仅可作字段名字符串值。所有元数据经 [Sanitizer](../../backend/src/devaudit/domain/safety.py) 结构化 clean 等值检查，拒绝命中 KEY/RISK 或已知秘密的声明；无白名单放宽。

## 4. S3 · 策略与读模型

OP-02/04 顶层可选 blackbox_policy，仅 blackbox 可传非空对象，OP-03/15/18 同名读取或冻结。整项省略沿用原行为，内部缺项使用下表默认。示例为主动收紧值。

```json
{"blackbox_policy":{"rate_limit_rps":2,"readonly_max_retries":1,"max_response_bytes":524288,"timeout_sec":5}}
```

|整数|范围|默认|
|---|---|---|
|rate_limit_rps|1..20|省略不额外限速|
|readonly_max_retries|0..2|0|
|max_response_bytes|1024..2000000|2000000|
|timeout_sec|1..10|10|

- OP-21 列表项、OP-22 详情及 OP-28 entries 新增可空 memory_rule_id / applied_memory_decision（上述两值），OP-22 可附 memory_eligible 布尔及 reviews[].promote_to_memory。空或缺失按未命中处理。黑盒显式 code_location=null，location_ref 仅契约/运行引用。
- OP-28 新增可选 mode、observation_boundary（黑盒固定“仅基于契约与运行态观测”）、memory_hits 数组，每项含 finding_id、memory_rule_id、applied_memory_decision、effective 布尔。OP-29 GET /batches/{batch_id}/report/export?format=html|md&report_revision=N 按指定修订渲染同一清单，省略修订取最新。OP-30 保留原对比语义，OP-31 不新增源码节点。OP-32/33 不接收盲测。
- 不携带声明的旧角色、旧报告、旧评估和 OP-35 二进制保持原契约。OP-26 复用原授权与恢复路径，不接受临时脚本、凭证或放宽策略参数。

## 5. 失败语义

沿用 Problem，无原请求、上游正文、堆栈或引用回显。下例为新增冲突。

```json
{"code":"MEMORY_RULE_VERSION_CONFLICT","message":"规则已变化，请刷新后确认"}
```

|HTTP|code|处理|
|---|---|---|
|400|INVALID_INPUT / PROJECT_POLICY_VIOLATION|字段、资格、模式或生产限制，修正再提交|
|400|UNSAFE_PATH_OR_SSRF_BLOCKED / STRICT_OFFLINE_CONFLICT|停止出站，不降级绕过|
|401 / 403 / 404|LOCAL_AUTH_REQUIRED / ORIGIN_DENIED / NOT_FOUND|清敏感输入，重新认证或返回项目|
|409|IDEMPOTENCY_CONFLICT / BATCH_VERSION_CONFLICT / MEMORY_RULE_VERSION_CONFLICT / MEMORY_RULE_CONFLICT / STATE_CONFLICT|核对当前修订、规则或会话；禁止盲重发|
|502 / 504|LOGIN_EXCHANGE_FAILED / LOGIN_EXCHANGE_TIMEOUT|上游拒绝、响应不合规或超时，人工确认后重新注入；上游 401 不冒充 Gate 401|
