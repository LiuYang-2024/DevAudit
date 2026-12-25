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

---

## 8. 第二轮正式复验（2026-12-25）

**建议放行指定版本的 M1a 本地验收范围。** 最终 16 项通过，0 项不通过，0 项证据不足。首轮 D-01、D-02、D-03 均关闭，AC-15 和 AC-16 补齐证据。第 1～7 节完整保留首轮结果，本轮最终矩阵见第 12 节。教学样本仍判 `BLOCKED`，其中普通用户导出未按原要求返回 403，符合样本设置。

**隐私判定边界。** 以 OP-16 实际待发的模型与载荷是否变化为准。发生变化的两组实验均拒绝旧摘要，模型和目标接收数均为 0。另有一组只修改模型配置，当前批次仍绑定旧模型，确认后向旧模型模拟端发送 1 次。修改配置不会撤销已有批次，具体对照见第 11 节。

### 8.1 依据、版本与隔离

- 已核对共享 INDEX、BOT_CONTEXT_MAP、API_FIRST_V1.0、基线 v0.3 第 11 号清单、裁决单第五章、冻结《API接口文档》及首轮报告。本轮按裁决区分声明文件和运行契约，按 OP-10、15～17 区分配置编辑与待发快照变化。
- 北京时间 2026-12-25 09:49 开始，09:50～09:55 完成门禁和交互，09:56 完成数据复核及首次清场。工作区和项目主目录 HEAD 均为 `8b9731038e453c3c38457671c922ac3ea6792d83`。使用 `git archive HEAD` 全新导出，归档注释与指定提交一致。系统 tar 解出的 20 个中文文档名乱码，用 Python tarfile 按 UTF-8 名称从同一包补解。核对归档 153 份文件内容全部一致，含后端、前端及 fixture 共 124 份。首轮报告去除换行差异后与归档一致。
- Windows 10.0.19045，PowerShell 5.1，独立 venv，Python 3.13.11、SQLite 3.50.4、DevAudit 0.3.0a1、FastAPI 0.165.1、pytest 9.2.0、Node 26.15.0、npm 11.21.3、Vite 7.3.8、Playwright 1.66.1、Chromium Headless 159.0.8154.6，1540 × 1080。浏览器载入本次构建的 dist，服务端只连接本机教学 demo-report-app 和模型替身，凭证均现场合成。
- 本轮本地临时证据根目录记为 **Q2**，即 `%USERPROFILE%\tmp\QA003_8b973103_7b56`。首轮仅参考脚本并复制无数据的 base.py 辅助函数。独立生成库、检查点、会话、计划与日志。下表每个目录各有 `audit.db`、`calls.json`、页面 PNG 和文本，同名日志位于 Q2 根目录。端口均为 127.0.0.1，列序为工作台、教学目标、模型替身。

|目录|端口|实测用途|
|---|---|---|
|review1|64825 / 64819 / 64822|R1～R8，默认、自定义、构建状态和角色顺序|
|order1|50189 / 50183 / 50186|R9～R15，追加自然排序样本|
|p2c|64049 / 64042 / 64046|新建、编辑和运行契约探测|
|fresh1|49681 / 49675 / 49678|同项目变更模型并重建批次|
|same1|49379 / 49371 / 49376|同批 D2 留页，隔离库模拟待发内容已变更|
|control1|49914 / 49908 / 49911|原批次快照保持不变的对照|
|tabs3|65018 / 65011 / 65015|同批两个真实标签页，保留旧计划|
|tabs2|64273 / 64266 / 64270|正常事件流自动同步的对照|

### 8.2 回归门禁与评估

各命令退出码独立记录于 `codes.txt`。后端命令从 Q2/src/backend 执行，前端从 Q2/src/frontend 执行。表中日志位于 Q2。

|命令|退出码|结果与证据|
|---|---|---|
|`python -m pip install --disable-pip-version-check --retries 1 -e . playwright`、`python -m pip check`|0、0|依赖一致，pip.log、check.log|
|`lint-imports --no-cache`|0|83 文件、195 依赖，3 kept、0 broken，检查 .importlinter 无忽略规则，lint.log|
|`pytest -v -s --basetemp <Q2/pytest>`|0|收集 136，136 通过、0 失败、0 跳过，102.87 秒。唯一告警为 FastAPI telemetry/_api.py 第 10 行导入已弃用的 opentelemetry._logs，pytest.log|
|`npm.cmd ci --offline --no-audit --no-fund`|0|90 个包，esbuild@0.28.2 的 postinstall 未被 allowScripts 覆盖，未调整授权，ci.log|
|`npx.cmd tsc --noEmit`、`npm.cmd run build`|0、0|类型通过，54 模块，tsc.log、build.log|
|`npm.cmd run scan`、`npm.cmd test`|0、0|3 个文本资源、6 个本地 woff2、0 外部引用。47/47 通过，失败、取消、跳过、待办均为 0，含离线第 5 项，scan.log、node.log|

`test_dynamic_review_evidence` 的 4 种构建状态 × 2 种用例 ID 顺序 × 2 种预期共 16 例全部通过，覆盖修复后数据与模拟旧库只读投影。`test_primary_attempt_priority_and_stable_ties`、`test_unselected_role_does_not_show_another_roles_success`、`test_dynamic_location_requires_the_gold_operation_and_observed_role` 均通过。以上计入 136 项。

逐次执行 `devaudit eval --suite demo-report-app --experiment <实验> --database <Q2/eval.db>`。同名日志与 eval_runs 三条记录的 run_id 一一对应，核验见 verify.log。

|实验 / run 前缀|退出码|CP-02 结论与定位|正向 4 项 / SEC-01|目标 / 模型请求|AI 一次合规 / 额外发现|
|---|---|---|---|---|---|
|E0-static / 08aaaf5f|0|待复核，api/report.py 第 24～25 行|2 项待复核、2 项通过 / 不适用|静态未计数|不适用 / 0|
|E0 / ae9602b3|0|确认失败，导出操作与 normal_user|4/4 / 通过|33 / 0|不适用 / 0|
|E1 / e4ee8639|0|确认失败，导出操作与 normal_user|4/4 / 通过|33 / 3|100% / 1|

三组 CP-01 文档缺项确认失败、CP-03 历史缺证、CP-10 范围外误判 0。覆盖率、结论与定位准确率均 100%，FPR、漏报率、重复率、合成泄露均为 0。两个动态实验各含 3 轮，每轮 11 个 GET，10 通过、1 个教学断言失败。独立移除 CP-01 定位后，CP-01～03 结论 3/3、定位 2/3，完整定位 6/7。矛盾去重用例通过。CLI 子进程实测 CONDITIONAL、BLOCKED、UNDETERMINED、严格离线冲突分别退出 0、1、2、3，WAITING_HUMAN 停止退出 2。

## 9. D-01 与 D-02 逐批复核

### 9.1 D-01（高，关闭）与 AC-17

每批独立建项目、绑定两角色并提供 report_id，用 OP-21 先锁定 `REQ-003:access:GET /reports/export` 的原发现 ID。保存执行前 OP-22。自定义组通过 OP-25 将普通用户预期改为 200 并填写理由。OP-26 核准只读计划，报告就绪后在 Chromium 工作台点击同一发现，再点“脱敏实跑报文”。用实际页面请求的 OP-22 响应对照页面可滚动 JSON、OP-24 原预期和库中按用例查到的执行尝试。

**15 批一致 15/15（100%），默认 8/8，自定义 7/7，错配 0。** 各批 11 个只读 GET，共 165 次，模型 0 次。普通用户原预期 403、实际 200、`original_passed=false`。默认为 ASSERTION_FAILED，自定义为 PASSED_CUSTOM 且 `passed=true`，原发现始终 fail_confirmed。另两次关联尝试分别为符合预期的 anonymous 401、admin 200。没有将它们选为主报文。

表中 ID 只显示前 8 位，程序按全值比较。正、反分别表示凭证配置顺序为管理员在前、普通用户在前。实际尝试按用例 ID 排序，X 为 anonymous，N 为 normal_user，A 为 admin。R2 与 R12、R13 与 R15 各出现一对完全相反的尝试顺序。每行分母为该批需要核对的 1 条既有违规发现。

|编号|批次|发现|构建状态|预期 / 配置顺序|尝试顺序|违规尝试 ID = 主报文 ID|一致数|
|---|---|---|---|---|---|---|---|
|R1|6ddb678b|74cf1c70|user_declared_only|默认 / 正|XNA|3b231267 = 3b231267|1/1|
|R2|cdda03b2|e592d326|user_declared_only|默认 / 反|NXA|4a5df459 = 4a5df459|1/1|
|R3|95c9eb47|cee6f031|user_declared_only|自定义 / 正|XNA|7331a0f6 = 7331a0f6|1/1|
|R4|65db57ca|bfe9b10f|user_declared_only|自定义 / 反|NAX|d1162ac8 = d1162ac8|1/1|
|R5|4c0fd216|8b252169|mismatch_detected|默认 / 反|NXA|9141bf04 = 9141bf04|1/1|
|R6|7e91f9c8|5ac78952|unverifiable|自定义 / 正|ANX|3f891f90 = 3f891f90|1/1|
|R7|07367685|5e3a7096|verified_match|默认 / 正|NXA|cf817c5b = cf817c5b|1/1|
|R8|862e2ab5|0402a3bf|verified_match|自定义 / 反|XAN|e8e4c60a = e8e4c60a|1/1|
|R9|eb09de12|d83f16ba|user_declared_only|默认 / 反|NAX|fb11e923 = fb11e923|1/1|
|R10|8740934d|9ac262e8|user_declared_only|默认 / 反|XNA|a741f489 = a741f489|1/1|
|R11|dc1282d7|e6115a30|user_declared_only|默认 / 反|XNA|c9e5567f = c9e5567f|1/1|
|R12|388a9ad1|4b10735f|user_declared_only|默认 / 反|AXN|5b1d4273 = 5b1d4273|1/1|
|R13|9675f37f|c2a0a4dd|user_declared_only|自定义 / 反|NXA|d16e22c0 = d16e22c0|1/1|
|R14|7a9140ee|1dbf1e34|user_declared_only|自定义 / 反|NXA|2e4aedd8 = 2e4aedd8|1/1|
|R15|e8b56ff2|cc0d3f76|user_declared_only|自定义 / 反|AXN|865ecf08 = 865ecf08|1/1|

- **界面可见**。代码位置页显示定位、来源、证据范围与符号状态。关联尝试表可核对角色、尝试 ID、结果和 HTTP 码。切到“脱敏实跑报文”可滚动查看 attempt_id、role、请求路径、response.status 和 assertions 中的原预期、原判定及自定义判定。未把只出现在 JSON 中的字段当成表格列。
- **网络和数据库**。每批将 OP-22 的 exchange 与报文面板 JSON 全量比较，再与 attempts_summary、execution_attempts.id、assertion_details_json 及 findings 载荷中的 primary_attempt_id 交叉核对。主尝试指针来自库内，完整计划由接口读取。各目录有 checks.json。以 R1 为例，R1-ast.json、R1-plan.json、R1-18.json、R1-21.json、R1-22.json、R1-28.json、R1-db.json、R1-code.png、R1-D1.png、R1-exchange.png、R1-D1.txt 可逐批复查。追加排序实验保留全部批次。

### 9.2 D-02（高，关闭）与 AC-23

|检查面|结果|
|---|---|
|独立静态证据|15 批执行前同一发现均为 deterministic_ast，代码位置 api/report.py:24-25，样例 R1 为“源码声明，未实跑”、needs_human_review。静态 E0-static 也保留该区间。|
|非匹配构建|11 批自然产生 user_declared_only，另各 1 批 mismatch_detected、unverifiable。13/13 批 OP-21 和 OP-22 的主项 location_ref 为 `GET /reports/export [role=normal_user]`，symbol_aligned 为 null。OP-21 的 Finding 无 code_location 字段，OP-22 明确返回 null。evidence_scope 包含实际构建状态、未核验及仅归因于运行操作与角色的限制。|
|页面与全量动态项|D1 显示“符号 不适用”、代码证据不可用及上述限制，仍有“引用已核验”标识，指向实跑引用。13 批共 65 条动态报告项按操作与角色定位，均未带源码行，逐项 OP-22 的代码位置为空。|
|匹配构建|R7、R8 均返回 api/report.py:24-25，symbol_aligned=true，D1 显示“符号 对齐”。两批 OP-22 的 code_location 及两种报告均保留该行号。|
|报告验证|逐批取 OP-28 和 OP-29 r1 的 HTML、Markdown，30 份附件均 200，X-Report-Revision 均为 1。解码 HTML 的 pre 和 Markdown 内嵌 JSON 后逐份等于 OP-28。26 份非匹配附件均无上述行号，4 份匹配附件均有。R1 需求、检查项、发现、用例为 10 / 8 / 8 / 14，契约 unverifiable，范围 dynamic。详见各批 `-28.json` 与 `-29.html`、`-29.md`。|

R5～R8 在 WAITING_HUMAN 阶段仅修改隔离库 build_manifest_json 的 build_consistency，以控制归因分支。其他 11 批未改库。没有注入发现、报文、执行或报告结果。另由 test_independent_build 核验声明、不可验证、冲突、干净且一致等状态计算。以上未验证真实构建供应链。

## 10. D-03（中，关闭）与 AC-02

p2c 在白盒、`strict_offline=true`、disabled、回环 base_url 下实测。先在新建页输入 HTTP 和 HTTPS 回环地址，再改本地文件创建项目 8e32582f，进入编辑页重复两种 URL，最后保存并点击运行探测。

|操作|结果|
|---|---|
|P2 新建和编辑|输入 `http://127.0.0.1:64042/openapi.json` 或同端口 HTTPS，材料页即时提示使用本地文件并说明 OP-05。新建末步“创建项目”和编辑页“保存配置”均禁用，4/4。仍可切换步骤。页面未发出对应非法保存请求。|
|直接 HTTP 交叉验证|OP-02 POST 和 OP-04 PUT 分别提交两种协议，4/4 返回 `400 STRICT_OFFLINE_CONFLICT`，建议“改用本机文件与 disabled”。非法创建后列表为空，非法更新后仍是原文件。拦截阶段目标和模型各 0 次。|
|本地修正与运行契约|输入 openapi.yaml 后浏览器 OP-02 返回 201，编辑 OP-04 返回 200。回读为规范化路径 `./openapi.yaml`。OP-05 发送 `source=runtime_openapi`，200，8 操作，58 ms，仅写 runtime_openapi_probe，摘要前缀 648454ea61b6。目标仅收到一次匿名 GET /openapi.json，模型 0 次。|

证据见 p2c.log、p2c/calls.json、create0/1、edit0/1、probe 对应的 PNG 和文本。仅验证严格离线对声明地址的拒绝，不依赖 HTTPS 目标实际提供 TLS。

## 11. 首轮缺证补验

### 11.1 AC-15　模型变化与旧确认

三组均先停在 WAITING_PRIVACY，浏览器打开 D2 并核对 OP-16，18 片段、模型 qa-alpha、版本 2。经 OP-10 PATCH 将同一配置模型名真实改为 qa-beta，返回 200。用下载的全量脱敏包比对，fresh1 与 same1 中两个模型的业务载荷除模型名外相同。下面用摘要前 12 位索引，提交时使用原始完整摘要与新幂等键。

|场景|操作与结果|
|---|---|
|fresh1，全程公开接口|原批 e481a032 的摘要 9b2f44c87eea。配置改名后取消原批，待 CANCELLED 后在原项目另建 7ac2b931。OP-16 显示 qa-beta、摘要 902bd8ef028e。向新批 OP-17 提交其有效版本及旧摘要，allow_once 返回 `409 PAYLOAD_DIGEST_MISMATCH`。新批仍 WAITING_PRIVACY v2。|
|same1，同批次受控变更|在 895fd7ca 的 D2 勾选“仅允许本批”，保留页面和原摘要 665dfb245a73。通过更新后的模型配置在独立项目生成参照批 e962cb3d 的真实待发包。仅在隔离库给原批换入该预览及其服务端生成的摘要，并同步输入与实验快照中的模型名，保持批次 ID、状态和版本不变。重新 OP-16 确认原批的内容变为 qa-beta、摘要 b15490f874a8。直接点击留页的确认按钮，浏览器 OP-17 原样发送旧摘要，返回 `409 PAYLOAD_DIGEST_MISMATCH`。页面提示重新预览，展示新模型和新摘要，批次仍 WAITING_PRIVACY v2。|
|control1，冻结对照|ec697a96 仅执行 OP-10 配置变更，原批 OP-16 整包未变，仍为 qa-alpha、摘要 328ddba34205。原页确认仍有效，OP-17 返回 202，至 WAITING_HUMAN。授权与派发各 1 条，模拟端只收到 qa-alpha 1 次，qa-beta 0 次，目标 0 次。|

两组摘要失效试验均查得 privacy_consents、ai_dispatches、approval_records、execution_attempts 各 0 条，模型和目标请求均为 0。未替换客户端摘要或伪造错误字符串。证据见三个同名日志与库、D2-original.png、原始脱敏 JSON 和 same1/D2-refreshed.png。**公开 OP-10 不追改已冻结的待发包**，没有公开接口在同批次替换该包。因此同批失效试验明确使用隔离库构造状态，不能将其解读为只修改配置就会令原批确认失效。

### 11.2 AC-16　同批双标签页的旧计划

- tabs3 批 f5e942e5，同一个 Chromium 会话的 A、B 两个真实 P5 标签页分别读取 OP-24，内容相同，v2、r1、摘要 ff692d433daa。仅延迟 B 页的一条 OP-19 事件流建立请求，保留旧页，未改写 OP-18、24、25、26 请求或响应。
- A 取消勾选 admin 的只读导出用例 f2bed3db，点击保存，OP-25 返回 200，v3、r2、摘要 e699ee916459。B 直接点击“执行接口验证”，浏览器 OP-26 请求带 v2、r1 和原摘要，返回 `409 PLAN_MODIFIED`。释放事件流后页面显示“计划已更新，请重新核对。旧确认已清除。”
- 回读 OP-24 与 A 保存后读取的完整计划相等，取消勾选仍生效。OP-18 和数据库均为 WAITING_HUMAN v3、r2，approval_records 和 execution_attempts 各 0 条，目标和模型各 0 请求。见 tabs3.log、compare.json、A-r1、B-r1、A-r2、B-stale、B-conflict 截图及文本。
- 对照 tabs2 批 e0092f7b 未延迟事件。B 自动重取 OP-18 和 OP-24，实际发送 v3、r2，OP-26 返回 202，执行 10 个 GET，1 条批准，REPORT_READY。该次脚本按旧版预期断言而退出 1，实为新版正常执行，不计入旧版拒绝证据。

## 12. 第二轮最终验收矩阵

“沿用”表示手工场景引用第 1～7 节首轮证据，本轮全量自动化仍已重跑。“复验”表示本轮另做独立核验，未重做的分支单独标明。

|编号|最终裁定|证据来源及范围|
|---|---|---|
|ENG-01|通过|复验，8.2 三项分层契约，0 broken|
|AC-01|通过|沿用 B0～B2、C5。本轮 test_browser_http_and_revision_isolation 复核会话、跨源拒绝、项目及修订|
|AC-02|通过|复验，第 10 节关闭 D-03。沿用 B2、C4～5 的敏感目录、合法模式、阻塞策略与冻结|
|AC-03|通过|复验，OP-05 仅运行槽，test_independent_probes_and_cache_invalidation 通过。沿用 B2、C4 的跳转与元数据拦截|
|AC-04|通过|沿用 B2、C5。本轮角色隔离、精确样本、合成标记自动化通过，另见第 13 节|
|AC-05|通过|沿用 B3、B9、C1 的列表、增删与内存检查。本轮 OP-10 变更、test_models_and_reauth 通过|
|AC-06|通过|沿用 B3、C4 的非法 JSON。三协议 test_model_probe_self_check 通过，本轮 15 批纯规则模型 0 次|
|AC-09|通过|复验，执行前 AST 与样本文件一致性见第 8、9 节。沿用首轮第 5 节 AC-09 的依赖链与中间件核查|
|AC-10|通过|复验，CP-01 和 test_no_rules_no_contract_failure。沿用首轮第 5 节 AC-10 的 security 继承与 4XX 判断|
|AC-15|通过|补验，11.1 两组真实不同待发包均拒旧摘要。沿用 B9、C3、C5，重跑 D3、SSE、取消竞态|
|AC-16|通过|补验，11.2 同批双页 409。沿用 B6、B8、C5 的独立动态与静态批次、补密与重放，恢复测试通过|
|AC-17|通过|复验，9.1 关闭 D-01，15/15。沿用 B7、C5 的空理由、复核与建议重算，修订隔离测试通过|
|AC-19|通过|复验，7 批 PASSED_CUSTOM 均保留原失败，OP-24 可见覆盖理由、人员、时间与版本。沿用 B5 的写默认与缺参|
|AC-20|通过|沿用 B6、B9、C2～4 的双中断 0/1 次、导出与写确认。重跑 401、响应断言、导出套件及 CANCELLED / FAILED 恢复，均无意外重发|
|AC-23|通过|复验，9.2 关闭 D-02，30 份导出一致，CLI 与四档决策回归通过。沿用 B7、C1、C5 的历史修订与豁免|
|AC-25|通过|复验，8.2 三实验、独立手算、定位反例、矛盾去重及动态 SEC-01|

## 13. 执行限制、清场与放行范围

- 中间执行记录保留。p2a 默认寻找未安装的 Chromium 1260，改用本机已有 1255 可执行文件。p2b 把规范化的相对路径与输入字面值比较导致断言失败。tabs1 把 OP-25 的 Batch 当成完整计划读取，后改用 OP-24。三次均退出 1，分别由新库 p2c、tabs3 完整复跑。tabs2 见 11.2。上述执行偏差不抵销或掩盖正式门禁结果。
- review1、order1 分别对 202、180 份库文件、服务输出及采集内容检查各 6 个合成标记，均 0 命中。p2c、fresh1、same1、control1、tabs3 各自 6 个标记亦为 0 命中。pytest 的 4 组进程泄露检查均为 0。仅对实际扫描面负责。各正式浏览器轮次未捕获页面运行异常或跨源资源请求。
- 09:56:59 UTC+8 按同名日志核对自启服务 11 个 PID 均有停止记录，检查本轮目录关联进程及记录的 33 个 TCP 端口，残留进程 0、监听 0，详见 cleanup.txt。临时文件仅留 Q2 本机追溯。未修改产品代码、原始样本或冻结文档，未提交或推送。唯一交付为本文件的第二轮增补。
- 本次未覆盖真实云端、真实密钥、生产目标、外部代理转发、构建供应链、跨浏览器兼容、长时并发、物理断电及 M1b 以后功能。没有完整重复首轮所有手工路径。按冻结契约和第五章裁决，首轮三项缺陷与两项证据缺口均已闭合，建议仅对上述 SHA 的 M1a 本地范围放行。生产部署和教学目标自身的交付结论不在本建议范围内。
