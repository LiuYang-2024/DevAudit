# DevAudit · M1a 页面控件与 API 映射

PROJ-003 / PROJ003-M1A-FE-DESIGN · v0.3-M1a-frozen · 2026-12-24 已冻结基线。依据[预审裁决单](M1a设计一致性预审与裁决单.md) R-01～R-06 与独立复核修订 F-01～F-11 与已冻结[后端 API](API接口文档.md)（v0.3-M1a-frozen）完全对齐。依据 baseline_v0.3 的 01、02、05、[06 契约草案](../baseline_v0.3/06_DevAudit_API契约与数据模型草案_v0.3.md)、09、11（差异以本冻结基线与裁决单为准）。视觉已锁定。配套[三页线框](P2_P3_P5低保真交互布局说明.md)。

## 全站显示与数据边界

沿用 Stitch p1 与 v2_linear_split_pane，统一左侧 56px 图标窄栏、顶端单行面包屑，字体、图标、样式 100% 本地打包，零 CDN。demo-report-app 仅 10 条需求 REQ-001～REQ-010，001 为健康检查与公开公告，003 为报表导出权限。旧图 REQ-014 的副标签改为「待核实 · 证据不足」，该旧编号不进入演示集。原「执行 pytest」改「执行接口验证」。

P1/P4/P6 单项计数按 pass 通过、fail_confirmed 确认不通过、insufficient_evidence 证据不足、needs_human_review 待人工复核分栏。项目徽章独立显示 BLOCKED 暂不建议交付、UNDETERMINED 暂无法判断、CONDITIONAL 有条件交付、READY_TO_SHIP 可交付。按服务端建议和原因展示，未知建议兜底暂无法判断。未豁免阻塞失败优先，其次关键缺证或一致性冲突，再看豁免、未测和非阻塞风险。只有全通过且双核验匹配并含动态验证才可能可交付。无总分。

以下均为本地有效会话。M1a 仅本机管理员单一会话，操作所选项目、模型配置、复核与报告；需求中的复核人、访客仅作后期多角色扩展标注，M1a 不生成多角色权限入口。切项目清空旧详情和授权，事件与回包按当前资源隔离。路径省略 /api/v1，P = /projects/{project_id}，B = /batches/{batch_id}，A = /ai-profiles/{id}，F = /findings/{finding_id}。输入列为业务字段，表结构不直接作为请求 Schema。每行同时适用下方同页五态及错误处理。

OP-01、08、21 及 OP-16 的 payload 采用 Page<T>（items、page、page_size、total），page、page_size 正整数，拟默认 1、20，越界空页，筛选变更回第一页。OP-02、09、15、17、20、23、25、26 带 Idempotency-Key，同意图重试复用，新意图换键。

## 操作与数据去向

|菜单 / 场景|控件动作与前置|操作与方法|关键输入|成功输出、业务变化与刷新范围|需求 / 验收|
|---|---|---|---|---|---|
|P1 项目总览|进入、搜索、过滤或翻页|OP-01 GET /projects|mode?、status?、q?、page、page_size|项目 project_id、name、mode、当前 version_ref、environment、strict_offline 和 latest_batch（batch_id、冻结 version_ref、status、version、report_revision、counts、delivery_recommendation），两者版本分栏展示；单项目单活动批次防遮挡；null 时无批次，不显示待办。STATIC_DONE → REPORT_READY，纯静态批次附「纯静态完成」|R01.01 AC-01|
|P1 待处理|点 WAITING_PRIVACY / WAITING_HUMAN 或新建|不调用 API，仅路由|当前项目、批次或空草稿|分别进入 D2、P5、P2，目标页另取数|R05.01/02 AC-15、AC-16|
|P1 → P2 项目设置|打开配置|OP-03 GET P|project_id|脱敏配置回填表单（本地文件保留授权根相对路径别名供原样回传）与能力条|R01.01 AC-01|
|P2 输入源|切模式、离线、修正、上下步|不调用 API，本地推演|草稿与字段规则|刷新必填星号、冲突及降级条|R01.02 AC-02|
|P2 新建|校验后创建|OP-02 POST /projects|name、version_ref、mode、environment、strict_offline、策略、文档、运行、AI 选择见线框|建立项目，展示缺项与降级，刷新 P1、P2|R01.01/02 AC-01、AC-02|
|P2 编辑|保存配置|OP-04 PUT P/inputs|Config 全量替换项目和输入，支持原样回传 OP-03 相对路径别名，显式 null/省略可选路径才清空；含 sample_vars、scoped_samples、exclude_globs、auth_profiles 引用|刷新 OP-03、P1，改 base_url/openapi_ref 自动清失效探测缓存，新批次生效，历史快照不变|R01.02/04 AC-02、AC-04|
|P2 已保存项目|探测 OpenAPI|OP-05 POST P/probe-openapi|可选 source=auto/declared_openapi/runtime_openapi（默认 auto，纯静态仅 declared_openapi）|分别探测声明契约与非静态目标 /openapi.json 并独立缓存双槽（禁单源自证一致），返回 operations、duration_ms、digest、probed_slots?|R01.03 AC-03|
|P2 已保存项目|检查服务|OP-06 POST P/probe-runtime|项目、base_url 上下文|展示连通性、耗时及可选构建指纹|R01.03 AC-03|
|P2 角色 / P3 Key / D3 补填|提交对应秘密|OP-07 POST /secrets/session|value 仅此处传入。scope=ai 新建省略 ai_profile_id，补填带 ai_profile_id。scope=target 在 P2 带 project_id、role，在 D3 补填批次凭证必带 batch_id、role（服务端按冻结快照解析原绑定，失效返 409 提示重建批次）|仅内存存放，返回 secret_ref 与打码摘要，清空输入，刷新对应行|R01.04 AC-04、AC-15、AC-16|
|设置 → P3 模型 API|进入、刷新|OP-08 GET /ai-profiles|会话|打码列表、最近自检，联动 P2 选择器|R02.01 AC-05|
|P3 配置|切换模式与声明|不调用 API，仅编辑|provider_mode、declared_strict_local|刷新字段与自检可用性|R02.01 AC-05|
|P3 配置|新增|OP-09 POST /ai-profiles|label、provider_mode、preset_type、base_url、model_name、声明、secret_ref|新增配置，刷新 OP-08 与 P2|R02.01 AC-05|
|P3 配置|保存修改|OP-10 PATCH A|id、变更项|刷新列表及选择器，旧自检标待重检|R02.01 AC-05|
|P3 配置|确认删除|OP-11 DELETE A|id|删除配置及内存凭证，清除失效选择并刷新 OP-08|R02.01 AC-05|
|P3 自检|已保存且允许通信时点击|OP-13 POST A/self-check|id、project_id?、strict_offline? 默认 false|无项目可自检，有项目继承离线限制。展示 latency_ms、json_valid、capability_tags、status、error_code|R02.02 AC-06|
|P1 项目 → P4|发起审查|OP-15 POST P/batches|项目与当前配置（单项目仅允许 1 个活动批次，已有活动批次返 409 STATE_CONFLICT）|冻结输入、构建、实验快照，进入 STATIC_SCANNING，刷新 P1/P4。展示 AST 方法、路径、参数、行区间及有效契约对账|R03.01/02、R05.01 AC-09、AC-10、AC-15|
|P4 批次头|打开、重连、恢复前核对|OP-18 GET B|batch_id|冻结 project_id、version_ref、mode、environment、target_base_url、execution_scope、cancel_requested 及阶段、version、plan_revision、plan_digest、双一致性与计数同步 P4/P5、D2|R05.01 AC-15|
|P4 进度|订阅、断线续接|OP-19 GET B/events|Last-Event-ID 为本批最后事件号|SSE 按 seq_id 大于游标升序去重，首次、游标清除或越界用 snapshot，终态关闭，阶段变化回查 OP-18，刷新 P1、发现和卡点，不重跑|R05.01 AC-15|
|P4 进度|仅 STATIC_SCANNING、WAITING_PRIVACY、AI_ANALYZING、WAITING_HUMAN、DYNAMIC_TESTING、REPORT_GENERATING 确认取消|OP-20 POST B/cancel|expected_version、Idempotency-Key|cancel_requested 后显示取消中并锁 D2/P5 新提交，version+1，停止新派发，等待在途落盘，按 OP-18 更新 CANCELLED 与 P1|R05.01 AC-15|
|P4 → D2 单批隐私确认|WAITING_PRIVACY 打开、查看真实脱敏待发内容、翻页|OP-16 GET B/privacy-preview|详情 include_payload=true&page=1 起，下载全量脱敏 JSON 另加 download=true，下载不授权|列项目、批次、所有接收方、模型、统计、payload_digest 与分页脱敏正文。跨页摘要变更重置选择|R05.01 AC-15|
|D2 底栏|仅允许本批 / 改用确定性检查（cancel_requested=true 时禁提交）|OP-17 POST B/privacy-consent|decision=allow_once 或 fallback_deterministic、expected_version、payload_digest、Idempotency-Key|绑定项目、批次、摘要留痕，version+1。前者才允许外发进入 AI_ANALYZING，后者转 WAITING_HUMAN 或 REPORT_GENERATING；已取消返 409 STATE_CONFLICT。刷新 P1/P4|R05.01 AC-15|
|P4 左栏|加载发现|OP-21 GET B/findings|batch_id|刷新发现、Severity 五级 Critical/High/Medium/Low/Info 及独立 is_blocking。无文档规范时不直接判实现缺陷|R03.02 AC-10|
|P4 左栏|筛选胶囊、J/K 移动焦点|不调用 API，仅过滤已加载行|本地筛选与索引|更新可见列表，高亮焦点，输入时停用快捷键|R05.03 AC-17|
|P4 → D1 右栏|点击或回车打开证据|OP-22 GET F|finding_id|需求原文、Diff、位置、exchange、attempts_summary 逐用例摘要、evidence_scope、复核历史（含 finding_id、report_revision、attempt_id）。AI 建议显示 path_valid、symbol_aligned、evidence_support，代码横滚。静态声明不证明运行正确，全局中间件待人工复核|R05.03 AC-09、AC-17|
|D1 人工复核|REPORT_READY 支持四类复核；CANCELLED/FAILED 仅对关联 UNKNOWN_OUTCOME 写尝试的发现开放 resolve_unknown_outcome；其余阶段置灰提示|OP-23 POST F/review|REPORT_READY：expected_report_revision、Idempotency-Key、decision（confirm_defect/mark_false_positive/approve_exception/resolve_unknown_outcome）、reason；CANCELLED/FAILED：仅 decision=resolve_unknown_outcome、attempt_id、expected_version、reason、Idempotency-Key|REPORT_READY 追加历史、按有效结论重算建议并递增 report_revision（不覆盖原事实、豁免不计通过）；CANCELLED/FAILED 记录线下核对（report_revision=null，不改批次终态、不重发）并放行 purge。重取详情、列表与可读报告|R05.03 AC-17|
|P4 → P5 人工确认|打开计划，REPORT_READY 仅回看|OP-24 GET B/test-cases|batch_id|返回 batch_id、version 及平铺 readonly_export_eligible、export_ineligible_reason，与 OP-18 对齐冻结目标/版本/摘要；刷新用例、param_state（无路径参数为 not_applicable）、原与自定义预期、计划修订号及摘要|R05.02、R06.01 AC-16、AC-19|
|P5 编辑区|勾选、脱敏 yaml_raw 只读高亮、对比、二次确认|不调用 API，仅草稿|勾选项、参数、预期与理由|刷新风险计数、差异及待保存标识|R06.01 AC-19|
|P5 底栏|WAITING_HUMAN 且 cancel_requested=false 保存|OP-25 PUT B/test-cases|Idempotency-Key、expected_plan_revision、全量 cases（case_id、selected、path_params、custom_expected、override_reason）、confirm_readonly_export 可选默认 false|保持等待，旧批准失效，计划与批次版本各加一，重算摘要，仅开关为 true 时记录 readonly_export 批准绑定新修订与摘要，不执行，已取消返 409 STATE_CONFLICT，重取 OP-18/24|R05.02、R06.01 AC-16、AC-19|
|P5 底栏|执行接口验证（cancel_requested=false）|OP-26 POST B/resume|action=run_dynamic、expected_version、expected_plan_revision、plan_digest、confirm_mutating、Idempotency-Key|预检通过（全取批次冻结快照）才写批准和 PENDING 尝试，version+1，转 DYNAMIC_TESTING，已取消返 409 STATE_CONFLICT，刷新 P4/P1|R05.02、R06.02 AC-16、AC-20|
|P5 底栏|仅生成静态报告（cancel_requested=false）|OP-26 POST B/resume|action=static_only_report、expected_version、Idempotency-Key|跳过写与目标凭证预检，REPORT_GENERATING，落盘后 REPORT_READY，已取消返 409 STATE_CONFLICT，刷新 P1/P4/P6，失败 FAILED|R05.02 AC-16|
|P5 导出|WAITING_HUMAN 或 REPORT_READY、cancel_requested=false 且 readonly_export_eligible=true，否则置灰显示 export_ineligible_reason|OP-27 GET B/test-cases/export|batch_id|下载已批准只读 pytest 套件 zip，仅环境变量占位符，排除写项、未选项及 missing 参数项，批次不变|R06.02 AC-20|
|P4 → P6 验收报告|报告可读后打开|OP-28 GET B/report|batch_id|报告头显示按有效结论计算的建议及原因、构建与契约一致性、实际范围、report_revision。需求数、检查项数、发现数、用例数分别列出，counts 标注为原始发现口径，展开含 finding_id/report_revision 的豁免、未测项及 by_status、case_attempts_summary 执行摘要|R07.01 AC-23|
|P6 导出|选择独立报告|OP-29 GET B/report/export|format=html 或 md，report_revision 可选，省略取最新|指定时精确取对应 report_snapshots 历史快照（不混后续复核）。核对 X-Report-Revision 与所选修订，若不符暂停保存并提示刷新，不改变报告|R07.01 AC-23|

## 各页五态与恢复

|页面|加载|空态|成功|失败|无权|
|---|---|---|---|---|---|
|P1|列表骨架|新建项目，无批次显示未审查|更新待办|保留旧数据标过期、重试|隐藏列表，重建会话|
|P2|锁保存与探测|显示必填清单|显示能力变化|定位冲突字段，保留非密草稿|禁保存、探测，重新认证|
|P3|列表骨架，自检按钮忙|零预置 Key，引导新增或禁用|刷新三卡|分项说明失败，可重检|清密禁改，重新认证|
|P4|阶段占位|暂无发现不等于通过|双栏更新|断流显示重连，FAILED 展示脱敏摘要|断流并遮蔽内容|
|D1|右栏骨架|选择发现或提示缺证|显示复核修订|空理由就地提示，提交失败核历史|关闭详情并禁复核|
|D2|禁同意，正文加载|无可核对内容时禁外发|返回批次进度|重新预览或补模型凭证，关闭不授权|清空预览停止授权|
|P5|锁计划和执行|无用例提示仅出静态报告|显示受理阶段|冲突刷新，缺密进 D3|锁编辑、执行、下载|
|D3|锁补填按钮|无明确缺项则回查原操作上下文|清密返回原卡点|提示缺失角色，可重填或取消留在等待态|清密，重新认证|
|P6|生成中禁导出|未生成或无记录，注明未测|显示修订及下载结果|报告失败显示原因，下载失败可重试|遮蔽报告、禁下载|

- 401 LOCAL_AUTH_REQUIRED 全页停止请求，从本机启动入口重新兑换会话，清除 URL 兑换参数，重新读取资源，不自动重放写请求。目标接口 401 单独处理，见线框。密钥不入持久缓存、日志、事件、错误、报告或套件。
- 400 STRICT_OFFLINE_CONFLICT 返回 P2/P3 按建议修正。400 UNSAFE_PATH_OR_SSRF_BLOCKED 定位路径或 URL。400 PROJECT_POLICY_VIOLATION 禁止越权，400 MUTATING_CONFIRM_REQUIRED 回到写确认。
- 409 SECRET_REAUTH_REQUIRED 自动拉起 D3，scope=ai 对应 D2，target 按缺失角色对应 P5。OP-07 成功后复核原批次、等待态、版本与相应摘要，未变才沿用原决策和幂等键续提一次。预检失败不缓存，只有成功受理缓存。取消不执行。
- 409 PLAN_MODIFIED 或 BATCH_VERSION_CONFLICT 停止提交，重新核对 OP-18 与 OP-24 或 OP-16，清旧确认。409 PAYLOAD_DIGEST_MISMATCH 重新预览并手动决定，授权不可跨批复用。

- OP-20 冲突重取 OP-18，OP-23 旧修订重取 OP-22/28 后重新判断。已批准未派发的恢复由服务端核验，补密后不再提交 OP-26。

## 分期与裁决记录

M1b 预留 P3 本机检测 OP-12、节点路由 OP-14、P6 对比 OP-30、P8 评估 OP-32/OP-33、D4 全局搜索（无指定 API）。M2 预留 P7 图谱 OP-31。M1a 上述入口不调用 API，R08.01 AC-25 仅 CLI，无 Web 评分或历史查询。

- R-01 / R-03 / R-06 纯静态零动态。白盒、黑盒在 strict_offline + disabled 下可人工核准回环确定性验证，外部出站为零。disabled 传 ai_profile_id=null，免鉴权 ollama 可用 secret_ref=null。strong_build_check 默认 false。远程 openapi_ref 必须显式 OP-05 缓存，静态扫描不联网。
- R-05 从未配置角色默认不选，记 SKIPPED_MISSING_CRED，不阻断其他角色。已勾选且原会话凭证丢失才由 OP-26 阻断拉起 D3。执行明细使用 OP-22/28，不增接口。
- R-04 CLI 不增页面。scan 退出码 0 可交付或有条件交付，1 阻塞，2 暂无法判断或非交互遇卡点，3 配置或运行错误。eval 依次为 0 达标、1 未达标、2 参数或配置错误。
- R-06 确认生效：purge（统一 `--batch` 或 `--older-than-days`）无前端入口，默认仅清理终态预览、脱敏报文、临时索引、事件和独立检查点，跳过活动批次及存在未核对 UNKNOWN_OUTCOME 写结果的批次（须在 D1 经 `OP-23 resolve_unknown_outcome` 核对留痕后方可清理），保留批准、结论、复核历史与报告摘要。已清理内容标不可用，不推断无发现。超时、重试、熔断窗口和取消宽限数值留待准入后实测。
