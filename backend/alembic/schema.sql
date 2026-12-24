PRAGMA foreign_keys=ON;

CREATE TABLE projects (
  id TEXT NOT NULL PRIMARY KEY, -- 主键
  name TEXT NOT NULL, -- 项目名
  mode TEXT NOT NULL, -- 模式
  environment TEXT NOT NULL, -- 环境
  strict_offline INTEGER NOT NULL CHECK(strict_offline IN (0,1)), -- 严格离线
  blocking_policy_json TEXT NOT NULL CHECK(json_valid(blocking_policy_json)), -- 阻塞策略
  strong_build_check INTEGER NOT NULL CHECK(strong_build_check IN (0,1)), -- 强构建
  description TEXT, -- 项目说明
  workspace_id TEXT NOT NULL, -- 工作区
  created_at TEXT NOT NULL, -- 创建
  updated_at TEXT NOT NULL, -- 更新
  CHECK(mode IN ('whitebox','blackbox','static_only')),
  CHECK(environment IN ('local','dev','staging','prod')),
  UNIQUE(workspace_id,id)
);

CREATE TABLE ai_profiles (
  id TEXT NOT NULL PRIMARY KEY, -- 主键
  workspace_id TEXT NOT NULL, -- 工作区
  label TEXT NOT NULL, -- 名称
  provider_mode TEXT NOT NULL, -- 模式
  preset_type TEXT, -- 预设
  base_url TEXT, -- 模型端点
  declared_strict_local INTEGER NOT NULL CHECK(declared_strict_local IN (0,1)), -- 本地无转发声明
  model_name TEXT, -- 模型
  allowlist_id TEXT, -- 后期白名单
  secret_ref TEXT, -- 模型引用
  secret_mask TEXT, -- 固定掩码
  timeout_sec INTEGER CHECK(timeout_sec>0), -- 超时秒
  capability_tags_json TEXT NOT NULL CHECK(json_valid(capability_tags_json)), -- 能力
  last_check_status TEXT, -- 最近自检
  last_check_at TEXT, -- 自检时间
  is_default INTEGER NOT NULL CHECK(is_default IN (0,1)), -- 默认配置
  CHECK(provider_mode IN ('disabled','byom_api')),
  CHECK(provider_mode='disabled' OR (model_name IS NOT NULL AND base_url IS NOT NULL AND preset_type IS NOT NULL)),
  CHECK(allowlist_id IS NULL),
  CHECK(secret_mask IS NULL OR secret_mask='***'),
  CHECK(last_check_status IN ('ok','failed','skipped')),
  UNIQUE(workspace_id,id)
);

CREATE TABLE project_inputs (
  id TEXT NOT NULL PRIMARY KEY, -- 主键
  project_id TEXT NOT NULL, -- 项目
  workspace_id TEXT NOT NULL, -- 工作区
  version_ref TEXT NOT NULL, -- 声明版本
  source_dir TEXT, -- 源码根
  requirements_path TEXT, -- 需求
  openapi_ref TEXT, -- 契约位置
  contract_rules_path TEXT, -- 文档规范
  manual_api_doc_path TEXT, -- 后期手工文档
  arch_doc_path TEXT, -- 架构
  linter_config_path TEXT, -- 后期规则
  test_records_path TEXT, -- 历史测试
  frontend_url TEXT, -- 后期界面
  exclude_globs_json TEXT NOT NULL CHECK(json_valid(exclude_globs_json)), -- 追加排除
  base_url TEXT, -- 目标
  allowed_methods_json TEXT NOT NULL CHECK(json_valid(allowed_methods_json)), -- 方法
  sample_vars_json TEXT NOT NULL CHECK(json_valid(sample_vars_json)), -- 精确名样本
  scoped_samples_json TEXT NOT NULL CHECK(json_valid(scoped_samples_json)), -- 操作样本
  auth_profiles_meta_json TEXT NOT NULL CHECK(json_valid(auth_profiles_meta_json)), -- 角色与引用
  ai_profile_id TEXT, -- 启用配置
  confirm_remote INTEGER NOT NULL CHECK(confirm_remote IN (0,1)), -- 非回环确认
  confirm_prod INTEGER NOT NULL CHECK(confirm_prod IN (0,1)), -- 生产确认
  probe_json TEXT CHECK(json_valid(probe_json)), -- 脱敏探测缓存
  UNIQUE(project_id),
  FOREIGN KEY(workspace_id,project_id) REFERENCES projects(workspace_id,id) ON DELETE CASCADE,
  FOREIGN KEY(workspace_id,ai_profile_id) REFERENCES ai_profiles(workspace_id,id) ON DELETE RESTRICT
);

CREATE TABLE audit_batches (
  id TEXT NOT NULL PRIMARY KEY, -- 主键
  project_id TEXT NOT NULL, -- 项目
  version_ref TEXT NOT NULL, -- 声明版本
  status TEXT NOT NULL, -- 阶段
  version INTEGER NOT NULL CHECK(version>0), -- 乐观锁
  plan_revision INTEGER NOT NULL CHECK(plan_revision>=0), -- 计划修订
  plan_digest TEXT CHECK(length(plan_digest)=64 AND plan_digest NOT GLOB '*[^0-9a-f]*'), -- 计划摘要
  report_revision INTEGER NOT NULL CHECK(report_revision>=0), -- 报告修订
  execution_scope TEXT, -- 实际范围
  strict_offline_snapshot INTEGER NOT NULL CHECK(strict_offline_snapshot IN (0,1)), -- 离线冻结
  input_snapshot_json TEXT NOT NULL CHECK(json_valid(input_snapshot_json)), -- 输入冻结
  build_manifest_json TEXT NOT NULL CHECK(json_valid(build_manifest_json)), -- 原构建与契约
  experiment_snapshot_json TEXT NOT NULL CHECK(json_valid(experiment_snapshot_json)), -- 实验
  delivery_recommendation TEXT, -- 交付建议
  delivery_reason_json TEXT NOT NULL CHECK(json_valid(delivery_reason_json)), -- 理由
  stage_timings_json TEXT NOT NULL CHECK(json_valid(stage_timings_json)), -- 分段毫秒
  langgraph_thread_id TEXT NOT NULL, -- 编排定位
  started_at TEXT NOT NULL, -- 启动
  finished_at TEXT, -- 完成
  error_summary TEXT, -- 安全错误
  cancel_requested INTEGER NOT NULL CHECK(cancel_requested IN (0,1)), -- 取消标记
  preview_json TEXT CHECK(json_valid(preview_json)), -- 当前待发清单
  payload_digest TEXT CHECK(length(payload_digest)=64 AND payload_digest NOT GLOB '*[^0-9a-f]*'), -- 当前载荷摘要
  scan_index_json TEXT CHECK(json_valid(scan_index_json)), -- 脱敏事实索引
  runtime_json TEXT CHECK(json_valid(runtime_json)), -- 运行证据
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE RESTRICT,
  UNIQUE(project_id,id),
  UNIQUE(langgraph_thread_id),
  CHECK(status IN ('DRAFT','READY','STATIC_SCANNING','WAITING_PRIVACY','AI_ANALYZING','WAITING_HUMAN','DYNAMIC_TESTING','REPORT_GENERATING','REPORT_READY','CANCELLED','FAILED')),
  CHECK(execution_scope IN ('static_only','dynamic')),
  CHECK(delivery_recommendation IN ('READY_TO_SHIP','CONDITIONAL','BLOCKED','UNDETERMINED')),
  CHECK(status<>'REPORT_READY' OR (report_revision>0 AND delivery_recommendation IS NOT NULL)),
  CHECK(plan_revision=0 OR plan_digest IS NOT NULL)
);

CREATE TABLE privacy_consents (
  id TEXT NOT NULL PRIMARY KEY, -- 主键
  project_id TEXT NOT NULL, -- 项目
  batch_id TEXT NOT NULL, -- 批次
  payload_digest TEXT NOT NULL CHECK(length(payload_digest)=64 AND payload_digest NOT GLOB '*[^0-9a-f]*'), -- 内容摘要
  receivers_json TEXT NOT NULL CHECK(json_valid(receivers_json)), -- 接收端与模型
  decision TEXT NOT NULL, -- 决定
  sanitized_preview_summary_json TEXT NOT NULL CHECK(json_valid(sanitized_preview_summary_json)), -- 类别和计数
  created_at TEXT NOT NULL, -- 决定时间
  batch_version INTEGER NOT NULL CHECK(batch_version>0), -- 受理版本
  FOREIGN KEY(project_id,batch_id) REFERENCES audit_batches(project_id,id) ON DELETE CASCADE,
  UNIQUE(batch_id,batch_version),
  CHECK(decision IN ('allow_once','fallback_deterministic'))
);

CREATE TABLE ai_dispatches (
  id TEXT NOT NULL PRIMARY KEY, -- 主键
  consent_id TEXT NOT NULL, -- 外发授权
  part_no INTEGER NOT NULL CHECK(part_no>0), -- 请求序号
  state TEXT NOT NULL, -- 派发阶段
  updated_at TEXT NOT NULL, -- 变更时间
  FOREIGN KEY(consent_id) REFERENCES privacy_consents(id) ON DELETE CASCADE,
  UNIQUE(consent_id,part_no),
  CHECK(state IN ('PENDING','DISPATCHING','DONE','UNKNOWN_OUTCOME','CANCELLED'))
);

CREATE TABLE approval_records (
  id TEXT NOT NULL PRIMARY KEY, -- 主键
  batch_id TEXT NOT NULL, -- 批次
  plan_revision INTEGER NOT NULL CHECK(plan_revision>=0), -- 计划版本
  plan_digest TEXT CHECK(length(plan_digest)=64 AND plan_digest NOT GLOB '*[^0-9a-f]*'), -- 计划摘要
  action TEXT NOT NULL, -- 授权动作
  environment TEXT NOT NULL, -- 环境
  target_base_url TEXT, -- 目标
  approved_case_ids_json TEXT NOT NULL CHECK(json_valid(approved_case_ids_json)), -- 批准集合
  confirm_mutating INTEGER NOT NULL CHECK(confirm_mutating IN (0,1)), -- 写确认
  approved_at TEXT NOT NULL, -- 批准时间
  FOREIGN KEY(batch_id) REFERENCES audit_batches(id) ON DELETE CASCADE,
  UNIQUE(batch_id,plan_revision,action),
  UNIQUE(batch_id,id),
  CHECK(action IN ('run_dynamic','static_only_report','readonly_export')),
  CHECK(action='run_dynamic' OR confirm_mutating=0),
  CHECK(action='static_only_report' OR plan_digest IS NOT NULL)
);

CREATE TABLE findings (
  id TEXT NOT NULL PRIMARY KEY, -- 主键
  batch_id TEXT NOT NULL, -- 批次
  checkpoint_id TEXT NOT NULL, -- 检查点
  req_id TEXT, -- 需求
  title TEXT NOT NULL, -- 标题
  category TEXT NOT NULL, -- 类别
  severity TEXT NOT NULL, -- 等级
  is_blocking INTEGER NOT NULL CHECK(is_blocking IN (0,1)), -- 阻塞
  verdict TEXT NOT NULL, -- 原始结论
  evidence_source TEXT NOT NULL, -- 证据源
  evidence_scope TEXT NOT NULL, -- 证明范围
  location_ref TEXT, -- 位置
  path_valid INTEGER NOT NULL CHECK(path_valid IN (0,1)), -- 位置有效
  symbol_aligned INTEGER CHECK(symbol_aligned IN (0,1)), -- 符号对齐
  evidence_support TEXT NOT NULL, -- 支持度
  evidence_verified INTEGER NOT NULL CHECK(evidence_verified IN (0,1)), -- 引用核验
  evidence_payload_json TEXT NOT NULL CHECK(json_valid(evidence_payload_json)), -- 证据详情
  next_action TEXT NOT NULL, -- 后续建议
  created_at TEXT NOT NULL, -- 生成
  FOREIGN KEY(batch_id) REFERENCES audit_batches(id) ON DELETE CASCADE,
  CHECK(category IN ('doc_missing','impl_defect','test_insufficient','rule_violation','contract_mismatch','unverified')),
  CHECK(severity IN ('Critical','High','Medium','Low','Info')),
  CHECK(verdict IN ('pass','fail_confirmed','insufficient_evidence','needs_human_review')),
  CHECK(evidence_support IN ('supported_by_fact','contradicted_by_fact','unverified_semantic')),
  CHECK(evidence_verified=0 OR (path_valid=1 AND COALESCE(symbol_aligned,1)=1 AND evidence_support<>'contradicted_by_fact')),
  CHECK(evidence_source<>'llm_proposal' OR verdict IN ('needs_human_review','insufficient_evidence'))
);

CREATE TABLE human_reviews (
  id TEXT NOT NULL PRIMARY KEY, -- 主键
  finding_id TEXT NOT NULL, -- 发现
  attempt_id TEXT, -- 关联未知写尝试（resolve_unknown_outcome 必填）
  decision TEXT NOT NULL, -- 裁决
  reason TEXT NOT NULL, -- 理由
  reviewer TEXT NOT NULL, -- 会话主体
  promote_to_memory INTEGER NOT NULL CHECK(promote_to_memory IN (0,1)), -- 后期记忆
  created_at TEXT NOT NULL, -- 复核时间
  report_revision INTEGER CHECK(report_revision IS NULL OR report_revision>0), -- 生效修订（CANCELLED/FAILED 未知写核对为 NULL）
  FOREIGN KEY(finding_id) REFERENCES findings(id) ON DELETE CASCADE,
  CHECK(decision IN ('confirm_defect','mark_false_positive','approve_exception','resolve_unknown_outcome')),
  CHECK(length(trim(reason))>0),
  CHECK(promote_to_memory=0),
  CHECK(decision<>'resolve_unknown_outcome' OR attempt_id IS NOT NULL),
  CHECK(report_revision IS NOT NULL OR decision='resolve_unknown_outcome')
);

CREATE TABLE test_cases (
  id TEXT NOT NULL PRIMARY KEY, -- 主键
  batch_id TEXT NOT NULL, -- 批次
  source_ref TEXT NOT NULL, -- 来源检查点
  linked_req_version TEXT NOT NULL, -- 原需求版本
  method TEXT NOT NULL, -- 方法
  path TEXT NOT NULL, -- 相对路由
  role TEXT NOT NULL, -- 目标角色
  path_params_json TEXT NOT NULL CHECK(json_valid(path_params_json)), -- 路径实参
  param_state TEXT NOT NULL, -- 样本状态
  is_mutating INTEGER NOT NULL CHECK(is_mutating IN (0,1)), -- 写风险
  selected INTEGER NOT NULL CHECK(selected IN (0,1)), -- 勾选
  request_template_json TEXT NOT NULL CHECK(json_valid(request_template_json)), -- 请求模板
  original_expected_json TEXT NOT NULL CHECK(json_valid(original_expected_json)), -- 原预期
  custom_expected_json TEXT CHECK(json_valid(custom_expected_json)), -- 自定义预期
  overrides_requirement_expectation INTEGER NOT NULL CHECK(overrides_requirement_expectation IN (0,1)), -- 已覆盖
  override_reason TEXT, -- 理由
  overridden_at TEXT, -- 修改时间
  overridden_by TEXT, -- 修改人
  origin TEXT NOT NULL, -- 候选来源
  yaml_raw TEXT NOT NULL, -- 脱敏展示
  FOREIGN KEY(batch_id) REFERENCES audit_batches(id) ON DELETE CASCADE,
  UNIQUE(batch_id,id),
  CHECK(method IN ('GET','HEAD','OPTIONS','POST','PUT','PATCH','DELETE')),
  CHECK(method IN ('GET','HEAD','OPTIONS') OR is_mutating=1),
  CHECK(param_state IN ('not_applicable','missing','provided_unverified','verified_precondition')),
  CHECK((overrides_requirement_expectation=1 AND custom_expected_json IS NOT NULL AND override_reason IS NOT NULL AND length(trim(override_reason))>0 AND overridden_at IS NOT NULL AND overridden_by IS NOT NULL) OR (overrides_requirement_expectation=0 AND custom_expected_json IS NULL AND override_reason IS NULL AND overridden_at IS NULL AND overridden_by IS NULL))
);

CREATE TABLE execution_attempts (
  id TEXT NOT NULL PRIMARY KEY, -- 主键
  batch_id TEXT NOT NULL, -- 批次
  test_case_id TEXT NOT NULL, -- 用例
  approval_id TEXT, -- 动态批准
  attempt_no INTEGER NOT NULL CHECK(attempt_no>0), -- 尝试序号
  runner TEXT NOT NULL, -- 执行器
  role TEXT NOT NULL, -- 角色
  is_mutating INTEGER NOT NULL CHECK(is_mutating IN (0,1)), -- 写风险
  exec_status TEXT NOT NULL, -- 执行状态
  actual_status INTEGER CHECK(actual_status>=0), -- HTTP码
  duration_ms INTEGER CHECK(duration_ms>=0), -- 耗时
  sanitized_request_json TEXT CHECK(json_valid(sanitized_request_json)), -- 脱敏请求
  sanitized_response_json TEXT CHECK(json_valid(sanitized_response_json)), -- 脱敏响应
  assertion_details_json TEXT CHECK(json_valid(assertion_details_json)), -- 断言明细
  error_code TEXT, -- 错误码
  error_message TEXT, -- 安全提示
  dispatched_at TEXT, -- 派发时间
  finished_at TEXT, -- 结束时间
  FOREIGN KEY(batch_id,test_case_id) REFERENCES test_cases(batch_id,id) ON DELETE CASCADE,
  FOREIGN KEY(batch_id,approval_id) REFERENCES approval_records(batch_id,id) ON DELETE CASCADE,
  UNIQUE(test_case_id,attempt_no),
  CHECK(exec_status IN ('PENDING','DISPATCHING','PASSED','PASSED_CUSTOM','ASSERTION_FAILED','NETWORK_ERROR','CIRCUIT_BROKEN','CANCELLED','SKIPPED_MISSING_CRED','SKIPPED_MISSING_PARAM','UNKNOWN_OUTCOME')),
  CHECK(actual_status BETWEEN 100 AND 599),
  CHECK(approval_id IS NOT NULL OR exec_status IN ('SKIPPED_MISSING_CRED','SKIPPED_MISSING_PARAM')),
  CHECK(exec_status NOT IN ('DISPATCHING','UNKNOWN_OUTCOME') OR dispatched_at IS NOT NULL)
);

CREATE TABLE batch_events (
  seq_id INTEGER PRIMARY KEY AUTOINCREMENT, -- 全局游标
  batch_id TEXT NOT NULL, -- 批次
  event_type TEXT NOT NULL, -- 事件类型
  payload_json TEXT NOT NULL CHECK(json_valid(payload_json)), -- 安全消息
  created_at TEXT NOT NULL, -- 时间
  FOREIGN KEY(batch_id) REFERENCES audit_batches(id) ON DELETE CASCADE,
  CHECK(event_type IN ('snapshot','stage','progress','warning','terminal'))
);

CREATE TABLE report_snapshots (
  id TEXT NOT NULL PRIMARY KEY, -- 主键
  batch_id TEXT NOT NULL, -- 批次
  report_revision INTEGER NOT NULL CHECK(report_revision>0), -- 报告版本
  report_json TEXT NOT NULL CHECK(json_valid(report_json)), -- 完整快照
  created_at TEXT NOT NULL, -- 发布时间
  FOREIGN KEY(batch_id) REFERENCES audit_batches(id) ON DELETE CASCADE,
  UNIQUE(batch_id,report_revision)
);

CREATE TABLE idempotency_keys (
  id TEXT NOT NULL PRIMARY KEY, -- 主键
  workspace_id TEXT NOT NULL, -- 工作区
  key TEXT NOT NULL, -- 请求键
  op_id TEXT NOT NULL, -- 操作
  resource_id TEXT NOT NULL, -- 资源或集合
  batch_id TEXT, -- 回收归属
  request_digest TEXT NOT NULL CHECK(length(request_digest)=64 AND request_digest NOT GLOB '*[^0-9a-f]*'), -- 请求摘要
  response_status INTEGER NOT NULL CHECK(response_status>0), -- 成功码
  response_body_json TEXT NOT NULL CHECK(json_valid(response_body_json)), -- 脱敏响应
  created_at TEXT NOT NULL, -- 受理时间
  FOREIGN KEY(batch_id) REFERENCES audit_batches(id) ON DELETE CASCADE,
  UNIQUE(workspace_id,op_id,resource_id,key),
  CHECK(response_status BETWEEN 200 AND 299)
);

CREATE TABLE eval_runs (
  id TEXT NOT NULL PRIMARY KEY, -- 主键
  workspace_id TEXT NOT NULL, -- 工作区
  suite_name TEXT NOT NULL, -- 靶场
  experiment_snapshot_json TEXT NOT NULL CHECK(json_valid(experiment_snapshot_json)), -- 实验
  checkpoint_coverage REAL CHECK(checkpoint_coverage BETWEEN 0 AND 1), -- 覆盖率
  verdict_accuracy REAL CHECK(verdict_accuracy BETWEEN 0 AND 1), -- 判定准确率
  fpr REAL CHECK(fpr BETWEEN 0 AND 1), -- 误报率
  fnr REAL CHECK(fnr BETWEEN 0 AND 1), -- 漏报率
  positive_pass_rate REAL CHECK(positive_pass_rate BETWEEN 0 AND 1), -- 正向率
  category_accuracy REAL CHECK(category_accuracy BETWEEN 0 AND 1), -- 类别准确率
  location_accuracy REAL CHECK(location_accuracy BETWEEN 0 AND 1), -- 定位准确率
  out_of_scope_misjudgments INTEGER NOT NULL CHECK(out_of_scope_misjudgments>=0), -- 范围外误判数
  ai_schema_pass_rate REAL CHECK(ai_schema_pass_rate BETWEEN 0 AND 1), -- 一次合规率
  duplicate_rate REAL CHECK(duplicate_rate BETWEEN 0 AND 1), -- 重复率
  extra_findings_count INTEGER NOT NULL CHECK(extra_findings_count>=0), -- 多余报警数
  details_json TEXT NOT NULL CHECK(json_valid(details_json)), -- 分子分母与安全结果
  created_at TEXT NOT NULL, -- 时间
  CHECK(suite_name='demo-report-app')
);

CREATE INDEX ix_projects_workspace ON projects(workspace_id,created_at,id);
CREATE UNIQUE INDEX ux_default_model ON ai_profiles(workspace_id) WHERE is_default=1;
CREATE INDEX ix_input_model ON project_inputs(workspace_id,ai_profile_id);
CREATE INDEX ix_batch_latest ON audit_batches(project_id,started_at DESC,id);
CREATE UNIQUE INDEX ux_one_active_batch_per_project ON audit_batches(project_id) WHERE status NOT IN ('REPORT_READY','CANCELLED','FAILED');
CREATE INDEX ix_recovery ON audit_batches(status,cancel_requested);
CREATE INDEX ix_consent_scope ON privacy_consents(project_id,batch_id,payload_digest);
CREATE INDEX ix_evidence ON findings(batch_id,checkpoint_id,verdict);
CREATE UNIQUE INDEX ux_review_report_rev ON human_reviews(finding_id,report_revision) WHERE report_revision IS NOT NULL;
CREATE INDEX ix_review_attempt ON human_reviews(attempt_id,decision);
CREATE INDEX ix_cases_selected ON test_cases(batch_id,selected,role);
CREATE INDEX ix_pending ON execution_attempts(batch_id,exec_status,role,attempt_no);
CREATE INDEX ix_event_replay ON batch_events(batch_id,seq_id);
CREATE INDEX ix_key_purge ON idempotency_keys(batch_id);
CREATE INDEX ix_eval_history ON eval_runs(workspace_id,suite_name,created_at);