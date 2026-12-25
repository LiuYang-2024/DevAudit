# DevAudit · M1b 页面控件与 API 映射

PROJ-003 · v0.3-M1b-frozen · 已冻结 · main@b54eaf4

承接 [M1a 映射](../m1a/前端页面控件与API映射.md) 与 [M1b 冻结 API](API接口文档.md)，依据 [M1b 预审裁决单](M1b设计一致性预审与裁决单.md) MB-01～MB-07 完成跨端对齐。配套[交互说明](M1b页面低保真交互布局说明.md)。

## 全站显示与数据边界

Stitch 56px 窄栏，零 CDN。以下省略 /api/v1。管理员、复核人、学习者为需求使用者，沿用宿主授权，不自行新增角色判定。仅展示当前工作区获准数据。OP-02、09、15、17、25、26 沿用 Idempotency-Key，同意图复用，改意图换键。凭据只引用，不回显明文。

## 操作与数据去向

|入口与使用者|控件与前置|操作|输入|输出、状态与刷新|追溯|
|---|---|---|---|---|---|
|P2 项目编辑者|可选 MD 路径、能力条|OP-03 回填，OP-02 创建 / OP-04 全量替换|manual_api_doc_path 可选路径字符串，原样回传授权根相对别名，省略或显式 null 清空|输入预览不调用 API。保存后重读项目，缺失只关闭此项，历史不变|R03.03 AC-11|
|P1 → P4/D1 系统自动|发起审查、查看差异|OP-15 → OP-21 → OP-22|项目、批次、发现标识|冻结输入后静态比对。CP-04 在 OP-22 `locations[]` 并列 docs/api.md 的 createdAt 与源码/契约 created_at，链接双方位置，缺证不判通过|R03.03 AC-11|
|P3 管理员|检测本机 Agent|OP-12 GET /ai-profiles/detect-local|显式点击，只读|预设 gemini 与 ~/.devaudit/cli_allowlist.yaml 受管条目（availability + models）供选择。禁止任意命令、参数、URL 和白名单编辑|R02.03 AC-07|
|P3 管理员|新增、编辑、自检|OP-09 / OP-10 → OP-08，另点 OP-13|provider_mode 为 local_cli_agent 或 http_mcp_agent，均必选受管 allowlist_id 与 model_name（preset_type=custom、base_url 由服务端解析）；CLI 禁 secret_ref，HTTP/MCP 仅按目录要求经 OP-07 引用|刷新 P2 与路由选择器，修改后待重检。strict_offline=true 阻断两类通信和绑定（400 STRICT_OFFLINE_CONFLICT），提示切纯规则 disabled、ai_profile_id=null|R02.03 AC-07|
|P3 管理员（选所属项目）/ P2 入口|选项目读回、四行独立下拉、保存|OP-01 选项目 → OP-03 读 routing → OP-14 PUT /ai-routing|project_id、expected_revision、routes（embedding/alignment/test_gen/cross_verify 四键，null 继承或显式配置）|保存后回显 revision/effective/active_nodes；项目 disabled 总关闭；冲突 409 STATE_CONFLICT 刷新重核，不改历史快照|R02.04 AC-08|
|P4/D2 批次授权人|WAITING_PRIVACY 查看、授权或降级|OP-16 → OP-17 → OP-18|脱敏正文分页，decision、expected_version、payload_digest|一次列全本批外部接收方（含 host/model/nodes/ai_profile_id）。allow_once 进入 AI_ANALYZING，fallback_deterministic 转人工或报告。摘要变化 409 重预览，取消中禁提交|R02.04 AC-08|
|P5 计划确认人|WAITING_HUMAN 且未请求取消，开关默认关|OP-24 → OP-25 → OP-18/24|全量 cases、expected_plan_revision 与 fuzz_enabled?:B=false（仅内置样本及 local 回环可用，硬上限 max_requests<=20）|保存修订与版本各加一，旧批准失效，重算含 fuzz 范围的摘要。保存不执行，独立于只读导出|R06.03 AC-21|
|P5 → P4 系统执行|确认执行接口验证|OP-26 run_dynamic → OP-18/21/22|expected_version、expected_plan_revision、plan_digest、confirm_mutating、confirm_fuzz?:B=false（须与计划开关一致，不匹配 409 PLAN_MODIFIED）|Schemathesis 仅批准 GET/HEAD/OPTIONS，写操作全部排除，写确认不扩范围；Attempt 带 runner=schemathesis。纯静态或仅生成静态报告不运行。CP-09 展示 page=0/-1 与 500 证据|R06.03 AC-21|
|P6 管理员/复核人|选同项目两个不同已发布批次对比|OP-34 GET /projects/{project_id}/batches 选两端 → OP-30 GET /projects/{project_id}/compare|base_batch_id、target_batch_id、kind?、分页 L 及成对 base_revision/target_revision|只读展示五类计数与分页 changes、双一致性、范围及建议变化；修订变动 409 BATCH_VERSION_CONFLICT。仅目标实跑原预期通过可标 fixed_verified，严禁与 untested_in_target 混同|R07.02 AC-24|
|P8 管理员/学习者|获执行授权后启动内置靶场|OP-32 POST /eval/runs（K，202 异步）|suite=demo-report-app、experiment（E0-static/E0/E1/E1b）、ai_profile_id?、strict_offline?|复用工作区隔离评估项目与 OP-18/19/20/D2/P5 门禁，绝不绕过隐私授权。提交锁定，冲突或结果未知查 OP-33，不自动重发|R08.02 AC-26|
|P8 可读用户|历史翻页、选同口径实验|OP-33 GET /eval/runs|page/page_size、experiment?、run_id?|eval_runs 分页表（含活动与历史、metrics/common_metrics/breakdown 分子分母、comparable 与 reason），E0-static 独列，E0 → E1 → E1b 共同集消融对照，零分母标不适用，无综合分|R08.02 AC-26|
|D4 当前用户|快捷键、过滤、跳转|不调用 API（MB-06 批准），仅复用 OP-01/18/21 已加载可见数据及获准菜单|内存关键词（同步匹配发现内 req_id、接口路径与文件定位）|项目、批次、发现、设置。切工作区或 401/403 清索引，跳转后目标页照常鉴权|05 D4，关联 AC-07/24|

## 各页五态与恢复

同组全部控件适用。加载时锁对应提交并丢弃旧请求结果。400 定位首错保留非敏草稿，401 清敏感视图并提示恢复会话，403 清受限内容并禁操作，409 重读权威状态后人工复核，禁止覆盖。网络异常显示重试，写入结果未知先查证。

|区域|加载|空态|成功|失败|无权|
|---|---|---|---|---|---|
|P2 / D1|路径回填中|未提供或无可比来源|显示别名与双证|路径纠错或重取证据|隐藏路径和证据|
|P3 检测与表单|检测或自检中|无可用项，指引本机维护|显示来源与自检结果|分开重试检测和自检|隐藏清单，锁保存|
|路由 / D2|解析中禁授权|无候选提示配置，预览缺失禁授权|展示有效绑定与全部接收方|重取路由或预览|清正文禁提交|
|P5|同步修订中|无合格项禁开|显示新摘要待确认|冲突重读计划再编辑|禁改与执行|
|P6|双栏占位|不足两批或该类零条|五类可查|保留选择重查|撤下对应报告|
|P8 启动与历史|锁启动，表格占位|无记录或缺组|显示实验与指标|冲突查历史，读失败重试|分别锁执行或清历史|
|D4|源页未就绪提示部分结果|无匹配|回车跳转|目标失效移除并提示|不列出，跳转失权清除|

## 冻结闭环记录

已按 [M1b 预审裁决单](M1b设计一致性预审与裁决单.md) MB-01～MB-07 与 [M1b 冻结 API](API接口文档.md) 全部对齐冻结（含 `OP-34` 批次列表、`OP-03` 读回项目路由、受管白名单目录、`confirm_fuzz`、`OP-32` 异步复用门禁、`OP-33` 共同集指标与 D4 内存检索）。
