# PROJ-003 DevAudit M1a 正式测试验收报告

**建议暂缓放行。** 本次对 15 条业务 AC 和 1 条工程门禁逐条判定，11 项通过，3 项不通过，2 项证据不足。记录 3 个产品问题，其中高严重度 2 个、中严重度 1 个。核心风险在于复核人可能看到错误角色的成功报文，且未核验构建的动态结论直接附带源码行号。靶场预置的越权等问题是验收样本，未计入产品缺陷。

## 1. 范围与环境

- 目标为 main 指定提交 `7abe73720278c83f6d34ba4f9ac98fdb4c97a755`。执行前及恢复后核对工作树 HEAD 一致。用 `git archive HEAD` 导出隔离副本，仅测试导出物。未改产品源码、原始样本、冻结基线，未提交或推送。
- 依据为共享 INDEX、BOT_CONTEXT_MAP、API_FIRST_V1.0，提交内 baseline_v0.3/11、M1a 设计一致性预审与裁决单 R-01～06、F-01～11、冻结 API、前端控件映射、P2/P3/P5 低保真及根、前后端 README。AC-16 拆两批，AC-20 区分目标收到 0 次和 1 次。
- Windows PowerShell，Python 3.13.11 隔离 venv，DevAudit 0.3.0a1，FastAPI 0.165.1，SQLite 3.50.4，pytest 9.2.0，Node 26.15.0，npm 11.21.3，Playwright 1.66.1，Chromium Headless 159.0.8154.6，1540 × 1080。全部应用、靶场和模型模拟端只监听 127.0.0.1 随机端口。仅使用进程内生成的合成凭证。
- 主机时间 UTC+8，2026-12-24 22:56 开始，22:59～23:02 完成主要回归和浏览器 A/B 批，12-25 01:54 及 09:26～09:29 补验和清理。期间主机时钟多次大幅跳变，工具会话重置，时间跨度不能当作执行耗时。中断时浏览器记录 ERR_NETWORK_IO_SUSPENDED，首轮 3 条、第二轮 2 条。首轮主路径完成时页面错误及外链均为 0，补验正常轮次控制台错误及外链均为 0。一次 purge 子进程超时的中间结果不作为通过依据，采用已完整落盘的独立批次。停止指令后仅查证已有结果与清理状态。
- 原始日志、独立脚本、数据库、截图及下载仅存本机临时目录。下文 Q 指 `%USERPROFILE%\tmp\DevAuditQA_2edf10328`，T 指 `%LOCALAPPDATA%\Temp\DevAuditQA_2edf10328`。首轮在 T 下执行，AppData 属于禁止扫描目录，三个 eval 均退出 2，pytest 为 37 通过、10 失败、74 错误、1 告警。换至 Q 下同提交导出物后完整重跑后端，沿用 T 下独立 venv 和该提交构建的 dist。未放宽路径保护。报告不含启动链接、Cookie 或密钥。批次以 ID 前 8 位索引。

## 2. 命令和实测基线

所有结果来自此次独立执行。表中相对路径以隔离副本相应前后端目录为准，命令中的占位符代表独立库或随机端口。

|编号|命令与检查|实际结果及本机证据|
|---|---|---|
|G1|后端 `python -m pip install -e . playwright`、`python -m pip check`、`lint-imports --no-cache`|依赖检查正常。82 文件、189 依赖，3 kept、0 broken，退出 0。检查 .importlinter 无忽略项，API 不可达基础设施含 DB，领域纯度通过。Q/lint.log|
|G2|指定 `DEVAUDIT_DB_URL=sqlite:///empty.db`，空库连续执行两次 `alembic upgrade head`，再 `python tools/verify_schema.py empty.db`|两次退出 0，001_frozen，15 业务表、15 显式索引，两个连接均 foreign_keys=1、foreign_key_check=0、integrity_check=ok。单项目单活动批次部分唯一索引、复核修订及尝试索引通过。Q/verify.log|
|G3|`pytest -v -s --basetemp <Q/pytest>`|117 passed，0 failed，1 warning，82.53 秒，退出 0。FastAPI telemetry/_api.py:10 导入 opentelemetry._logs 触发 DeprecationWarning。Q/pytest.log|
|G4|前端 `npm.cmd ci --no-audit --no-fund`、`npx.cmd tsc --noEmit`、`npm.cmd run build`、`npm.cmd run scan`、`npm.cmd test`|类型与构建退出 0。扫描 3 个文本资源、6 个本地 woff2、0 外部引用。47/47 通过，无跳过。npm ci 有 esbuild 安装脚本提示。T/build.log、T/node.log，scan 结果见本行|
|G5|`devaudit eval --suite demo-report-app --experiment <实验> --database <Q/eval.db>`|三次独立命令退出均为 0，核对 eval_runs 三条记录。Q/E0-static.log、E0.log、E1.log、cliqa.log|

|实验 / run 前缀|CP-01 / 02 / 03|06、07、08a、08b|CP-10 误判|SEC-01 / 合成泄露|AI 一次合规 / 额外发现|
|---|---|---|---|---|---|
|E0-static / 07aba506|文档缺项确认失败 / 权限待复核 / 历史缺证|前两项待复核，后两项通过，FPR 0，动态不适用|0|不适用 / 0|不适用 / 0|
|E0 / ffd55022|文档缺项确认失败 / 权限越权确认失败 / 历史缺证|4/4 通过，FPR 0|0|通过 / 0|不适用 / 0|
|E1 / 172fcbed|同 E0|4/4 通过，FPR 0|0|通过 / 0|100% / 1|

三实验主项覆盖、结论、定位均为 100%，漏报率与重复率均为 0。动态轮每轮 11 项只读请求，10 通过，1 个预置普通用户导出越权断言失败。独立手算保留完整评分器输入，仅移除 CP-01 定位，抽取 CP-01～03 的逐项结果为结论 3/3、定位 2/3，全 7 个可定位项为 6/7。另跑 test_scoring_non_circularity_and_dedup 验证同项矛盾不能择优算对。

## 3. 浏览器点击与服务记录

用 `devaudit serve --root <隔离 demo-report-app> --database <独立库> --port <随机端口>` 托管打包 dist，真实浏览器点击页面。同机运行教学 FastAPI 与独立模型模拟端。主轮工作台端口 53602，靶场 53596，模型 53599。补轮工作台 49198，靶场 49192，模型 49195。Q 中 ui.log、calls.json、fourth.log、calls4.json、ui.db、fourth.db 和 31 张 PNG 留存。以下按操作记录，直接 HTTP 补验另标。

|证据|页面、动作和结果|截图或文件名|
|---|---|---|
|B0|浏览器打开一次性入口，303 到 /，地址栏清码，Cookie 为 HttpOnly、SameSite=Strict。独立 HTTP 重用及无凭证列表均 401 LOCAL_AUTH_REQUIRED，异 Host、异 Origin 均 403。带 HTML Accept 请求未知 API 得 JSON 404 NOT_FOUND，/models 回退 HTML 200。实际浏览器无 CDN 请求。|ui.log、calls.json|
|B1|P1 输入 QA-b、点白盒、选报告就绪，OP-01 同带 q、mode、status，命中 1 行。项目改为 v2 后同列组清晰分列冻结 v1，显示通过 3、确认不通过 2、证据不足 3、待复核 0 和暂不建议交付，无总分。|P1.png|
|B2|P2 基线与模式 → 材料与运行 → 策略与核对。能力条随材料和离线切换变化。非回环目标出现冲突，点应用修正清空地址，0 次目标调用。填回环并创建 201，OP-03 回填 ./src、./docs/requirements.md，改版本保存 OP-04 200，别名保留。分别点声明契约、运行契约，OP-05 各 8 操作，40/59 ms，回显两个独立缓存槽。OP-06 服务可达 27 ms，未取得构建指纹。OP-07 补两角色均 200，输入框卸载，保存成功。|P2step1～3.png、P2blocked.png、探测声明契约.png、探测运行契约.png、检查服务.png|
|B3|P3 初始空；纯规则隐藏密码框并禁自检。切自带 API、免鉴权 Ollama，未声明时严格离线提示冲突，手工声明后保存 201。自检 67 ms，JSON 有效，标签 json。改模拟端为非法 JSON 后 18 ms，HTTP 200 但页面明确 INVALID_MODEL_JSON。改名称 PATCH 200。另轮 Gemini 协议模拟端自检 44 ms 通过。|P3empty、P3blocked、P3ok、P3bad、gemini 各 PNG|
|B4|P4 点击发起审查，OP-15 202，OP-19 SSE 200。High + 仅阻断将当前页 8 条筛到 4 条，J、J、K 依次聚焦文档、实现、文档，回车 OP-22 显示有效契约声明、路径有效、符号不适用、事实支持。待核准阶段不可复核。动态后点越权条目和脱敏报文，显示原预期仅验证 HTTP 状态码、自定义通过不替代原需求，存在 D-01。|P4start、P4filter、D1、P4end、D1dynamic 各 PNG|
|B5|P5 批 A 5b654b74，14 项，8 只读已选，3 写全未选，6 条 missing，其他 not_applicable。点 normal_user 的 GET /reports/export，将 403 改为 200 并填写原因，勾只读导出、保存 OP-25 后 r1→r2。回读原值、自定义值、覆盖标志、理由、操作者 local_admin、时间及关联 v1。提示自定义通过不改变原需求。直接 HTTP 提交旧版 OP-26 得 409 PLAN_MODIFIED，实际调用仍仅前序两次探测。|P5start、P5custom、P5saved、P5audit 各 PNG|
|B6|点 OP-27 下载 ZIP，仅 manifest.json 与 test_approved.py，8 个已选齐参 GET，角色用环境变量占位。隔离解压注入合成变量实跑 pytest 8/8，通过耗时 1.79 秒。点 OP-26 执行接口验证得 202，批 A 经过 DYNAMIC_TESTING、REPORT_GENERATING 到 REPORT_READY。7 PASSED、1 PASSED_CUSTOM、6 SKIPPED_MISSING_PARAM，原越权仍 fail_confirmed。回看只读、无保存操作。|suite.zip、P5readonly.png、ui.log|
|B7|D1 直接 HTTP 空白理由 400。浏览器点击批准豁免、填理由并提交，OP-23 200 追加历史，报告 r1→r2，原计数不变。文档仍阻断，建议仍 BLOCKED。P6 需求 10、检查项 8、发现 8、用例 14，构建 user_declared_only、契约 mismatch_detected、范围 dynamic。分别输入 r1/r2 下载 HTML 和 Markdown，四次 200，X-Report-Revision 依次 1/1/2/2，仅 r2 含新增理由。直接 HTTP 两格式省略修订均取 2，r999 得 404。|D1review.png、P6.png、report1/2.html、report1/2.md|
|B8|另建批 B c5b5010e，冻结 v2，在 P5 点击仅生成静态报告，OP-26 202，无 D3，无新增目标请求。事件为 STATIC_SCANNING → WAITING_HUMAN → REPORT_GENERATING → REPORT_READY，P6 r1，执行范围 static_only。未复用批 A。|P5B.png、P6B.png|
|B9|批 6245c68e 打开 D2，显示接收方、模型、18 片段与摘要，下载全量脱敏 JSON，调用模型 0 次。直接 HTTP 错摘要 409 PAYLOAD_DIGEST_MISMATCH，点击改用确定性检查、确认本次决定得 202。P5 勾 1 写保存，未二次确认直接提交得 400 MUTATING_CONFIRM_REQUIRED。页面写确认框默认未勾，退出弹窗后回工作台点安全取消并确认，OP-20 202，CANCELLED，目标/模型均 0 次。随后独立点模型自检 1 次。|D2.png、D2.json、D2after.png、writeconfirm.png、cancel.png、fourth.log|

## 4. CLI、故障恢复与边界

**C1 非交互扫描。** 在隔离库中创建不同项目，执行 `devaudit scan --root <demo> --database <库> --project-id <项目> --non-interactive --on-gate fail`。有模型的 a0dd11f6 停 WAITING_PRIVACY，纯规则的 70ed8b41 停 WAITING_HUMAN，均退出 2、decisions 为空。换独立项目传 `--on-gate static-only`，70b29667 依次记录 fallback_deterministic、static_only_report，报告 r1、BLOCKED、退出 1。目标与模型均 0 请求。数据库只有一次回退决定和一次静态批准，confirm_mutating=0，ai_dispatches 为 0；20 条跳过记录中缺角色 8、缺参数 12。此次全量 pytest 中 test_real_console_exit_codes_and_yaml 实际子进程另验单健康需求 CONDITIONAL 退出 0，完整样本 BLOCKED 退出 1，缺需求 UNDETERMINED 退出 2，严格离线冲突退出 3。四档决策及未知兜底由 test_priority_and_review_cutoff 覆盖。见 cliqa.log、cliqa.db、pytest.log。

**C2 清理。** 服务停止后执行 `devaudit purge --database <库> --root <demo> --batch <批次>`，活动批返回 active_or_unfinished。传 `--older-than-days 1 --dry-run` 新库候选空，指定已完成批次加 `--dry-run` 返回 eligible。全量测试 test_purge_retention_retry_and_history 另验完成时间选择、预览不改变数据、故障恢复及历史保留。实际 HTTP 测试清除 11 份报文及事件，保留 2 审批、1 复核、2 版摘要。静态批准不授权外发或写操作。

**C3 双中断。** 独立库单选 admin 教学 DELETE，在临时调试钩子暂停后终止自启服务进程树。仅观测两个执行点，产品文件不变。两次强杀均查到一条写 DISPATCHING，重启后各一个 UNKNOWN_OUTCOME、阻断级 needs_human_review，OP-22 可关联尝试。再次启动也未重发。未核对 purge 返回 unresolved_write，OP-23 逐次核对 200 后 r2，预览 eligible，实际清理退出 0。两库分别保留审批 1、发现 9、复核 1、快照 2，两版摘要各保留 UNKNOWN_OUTCOME=1，事件归零。

|批次|中断点|目标收到次数，暂停 / 恢复 / 最终|日志|
|---|---|---|---|
|a8f19ce0|已登记、发出 HTTP 前|0 / 0 / 0|zero.log|
|e3616f9e|目标已处理、执行结果落库前|1 / 1 / 1|once.log|

另由此次实跑 test_process_crash_reconcile_each_write_before_purge 的 CANCELLED、FAILED 两分支验证，每支两次独立写，重启 0 重发，阻断发现 2 条。普通豁免遭拒，按 attempt_id 逐次 resolve_unknown_outcome，已核 0/2、1/2 均跳过，2/2 才清理，终态不变。test_cancel_before_gate_commit 对 OP-20 受理但调度未收敛的窗口分别提交 OP-17、25、26，三例均为 409 STATE_CONFLICT，未增批准或外发。这里用受控调度复现竞态，未做长时并发压测。

**C4 探测及状态码。** moreapi.log、status.log、ui.log 中，跨根、.env、.ssh、secrets 及元数据地址被拒，非离线元数据配置返回 400 UNSAFE_PATH_OR_SSRF_BLOCKED，严格离线非回环目标 400 STRICT_OFFLINE_CONFLICT。回环模拟 302 的 OP-06 和 OP-05 各 400，仅收到两条原始 GET，未跟随。白盒离线 disabled 批次实跑回环，4 批共 44 GET、模型 0 次。纯静态项目 b58dde87 直接生成报告，探测运行服务 400、尝试恢复动态 409，目标 0 次。黑盒配置创建 201。

批 8edbe454 的模拟健康接口 HTTP 200 内含业务错误，自定义响应断言要求 ok=true，结果 ASSERTION_FAILED，OP-22 中 passed=false，原始仅状态码断言 original_passed=true，原项仍按原标准显示通过，不能据此宣称业务成功。匿名预期 401 通过 3 次，normal_user 连续两次意外 401 后仅其下一条 CIRCUIT_BROKEN，admin 三条 200 均通过。

**C5 恢复与脱敏。** 批 e28b69d0 启动后把项目目标从 49329 改为 49332，旧批保留 49329；重复建批 409。重启丢失两角色后 OP-26 返回 409 SECRET_REAUTH_REQUIRED、WAITING_HUMAN、目标 0 次。按批次和角色补填，同键同体首次受理 202，重放返回同一结果，合计 11 条 GET。OP-23 标误报、再豁免文档阻断，修订到 r3，建议变为 CONDITIONAL，原计数保持。另有 D2 重启缺密、原键续交及 SSE 游标重放测试通过。

合成标记逐字节检索已采集的库、独立检查点、服务输出、HTTP、事件、预览、报告、ZIP 解压内容及 CLI 输出。主浏览器轮 35 份内容 × 6 标记、D2 补轮 17 × 6、恢复轮 88 × 6、双中断各 32 × 8、状态码轮 25 × 4、CLI 轮 15 × 1，均 0 命中。pytest 实际进程测试 4 组泄露检查均为 0。仅对所列捕获面和合成标记负责，不推断全部未知敏感内容均可识别。

## 5. 验收矩阵

|编号|裁定|主要证据和限制|
|---|---|---|
|ENG-01|通过|G1，3/3，无忽略违规|
|AC-01|通过|B0～B2，OP-01～03、认证、项目与批次版本和四徽章；C5 无口令命中|
|AC-02|不通过|B2、C4～5 的配置、路径阻断及冻结通过。严格离线回环契约在前后端规则有差异，见 D-03|
|AC-03|通过|B2 双槽与运行探测，C4 元数据、非回环、302 均拦截，未跟随或写入。非法目标在配置层提前拒绝|
|AC-04|通过|B2、C5，test_samples、test_d3_frozen_binding_and_role_isolation、test_canary_all_s1_outputs，精确参数与凭证隔离|
|AC-05|通过|B3、B9，OP-08～11，test_models_and_reauth；cliqa.log 删除合成 Gemini 配置后凭证池与脱敏标记集合均不再含绑定|
|AC-06|通过|B3、C4，三种协议本机替身自检、非法 JSON 及 disabled 无模型请求|
|AC-09|通过|ui.db 索引 8 操作。GET /reports/{report_id}/summary 解析 path 参数及 summary_access → require_admin_scope → logged_in，api/report.py 28～29；中间件审计日志路由仅待复核。样本目录前后摘要一致，前缀 62a1bbf4b3ef|
|AC-10|通过|B4、G5，声明契约顶层安全继承，导出操作存在 4XX 仍报缺 admin、403，未误报缺 security。去掉规则配置后契约项 insufficient_evidence，静态 fail_confirmed=0|
|AC-15|证据不足|B4、B9、C3、C5，冻结实验快照、错误摘要 409、补密、SSE 续接和取消均有记录。错误摘要采用替换值，缺少接收方真实变更后拿旧摘要提交的独立证据|
|AC-16|证据不足|B5～B8、C5 的两个独立批次、旧版 409、重启补密与重放通过。旧版为 HTTP 保留旧计划提交，未完成两个真实标签页同时保持旧版的交互验证|
|AC-17|不通过|B4、B7、C5，复核历史、理由约束、建议重算与原事实保留通过。D-01 报文无法可靠支撑角色级复核|
|AC-19|通过|B5～B6，写默认未选、缺参与无参分离，六项追溯及关联版本齐全，PASSED_CUSTOM 保留原失败|
|AC-20|通过|B6、B9、C2～4，0/1 次中断、角色熔断、响应断言、二次确认和只读导出通过|
|AC-23|不通过|B7、C1、C5 计数、修订隔离、决策分支和退出码通过。D-02 未核验构建的实跑项带源码行且标已核验|
|AC-25|通过|G5，三组 eval、逐项手算、矛盾去重与动态 SEC-01|

## 6. 缺陷、复现及退出条件

### D-01　高严重度，后端 OP-22 证据选择，前端 D1 联验

1. 白盒 demo 配两角色及 report_id，启用纯规则并核准只读计划。打开 REQ-003 的 GET /reports/export 实现缺陷，比较 OP-22 的 exchange.attempt_id 与 attempts_summary 中普通用户失败尝试。重复新建批次。
2. 四个独立默认批次均为普通用户预期 403、实际 200，10 通过、1 失败。e28b69d0、d0a8a3bc 返回普通用户报文，4d1d5aa9、034f238c 却返回通过的 admin 200，**角色错配 2/4**。另在自定义批 A 的 D1 看到预期内的 anonymous 401，未计入这四次。详情摘要仍含真实失败行。
3. 预期主报文应指向支撑原要求违规的尝试，或明确展示可按角色核对的对应报文。application/reports.py 的 attempts 按用例 ID 和序号排序，detail 取 linked[-1]，无法保证选到违规角色。复验须改变用例排序、覆盖自定义预期并按尝试 ID 对账。

### D-02　高严重度，后端动态裁决和报告，前端 P4/P6 联验

1. 以无可信构建指纹的导出副本建白盒项目，绑定两角色并执行。查看 OP-18、22、28、29 及报告证据索引。
2. 批 A 和上述四批的 build_consistency 均为 user_declared_only。动态越权发现同时返回 dynamic_httpx、api/report.py:24-25、evidence_verified=true，D1 以已核验显示，A 的 Markdown 快照亦含行号。页面有构建状态，但该动态项未区分静态候选位置和运行归因。
3. 按 AC-23，只有 verified_match 才能直接归因至源码行。非匹配构建应把实跑结论限定在目标、操作与角色，若保留静态定位则须明确其独立证据性质。复验核对明细及两种导出，覆盖匹配、仅声明、冲突。

### D-03　中严重度，前后端配置契约一致性，架构裁决

1. 白盒 strict_offline=true、disabled，base_url 为本机 demo，openapi_ref 设为同一回环服务的 /openapi.json。通过 OP-02 提交。
2. 接口实测 400 STRICT_OFFLINE_CONFLICT。低保真“离线拦截与修正”及前端 domain.ts 对非静态回环契约放行；后端 local.py 对严格离线时的 URL 型 openapi_ref 一律拒绝。以文件声明契约再调用 OP-05 运行契约探测则成功。此项为接口实测与规则核对，最后一轮浏览器补录在新建入口定位超时，不能声称已复现浏览器提交。
3. 预期前端能力提示、提交规则、后端校验及文档一致。请架构明确 URL 型回环声明契约和运行契约探测边界，再统一实现和复测。未观察到越界联网。

## 7. 边界、清理与建议

未连接真实云供应商、真实 Ollama 推理、第三方目标或真实凭证，未证实回环代理内部是否转发。未覆盖长期并发、断电、全浏览器兼容、生产部署、可信构建全链路或后续阶段功能。READY_TO_SHIP 分支为决策单测，未据此宣布教学项目可交付。两处缺证见矩阵。测试中断及定位超时单列为环境或执行限制。

2026-12-25 09:29 UTC+8 检查隔离路径关联的 Python、DevAudit、Chromium 进程及系统监听列表。未见残留自启服务，日志提取的服务、demo 与模型端口均无监听。一次中断的进程树清理命令返回非零，复查该 PID 对应服务及 63947 端口均已退出。临时脚本、日志、截图和数据库仅留在 Q/T 供追溯，仓库唯一交付为本文件。

**退出条件**为 D-01 和 D-02 修复并按批次重验，D-03 明确规则并完成前后端一致性验证，补齐 AC-15 接收方变更及 AC-16 双标签交互证据，再复跑回归门禁。当前不建议签署 M1a 正式放行。
