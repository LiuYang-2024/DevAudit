// v0.3-M3-frozen. IDs are opaque. Never serialize response objects as inputs.
export interface Paging {
  page?: number
  page_size?: number
}
export interface Page<T> {
  items: T[]
  page: number
  page_size: number
  total: number
}
export type Mode = 'whitebox' | 'blackbox' | 'static_only'
export type Environment = 'local' | 'dev' | 'staging' | 'prod'
export type Status =
  | 'DRAFT'
  | 'READY'
  | 'STATIC_SCANNING'
  | 'WAITING_PRIVACY'
  | 'AI_ANALYZING'
  | 'WAITING_HUMAN'
  | 'DYNAMIC_TESTING'
  | 'REPORT_GENERATING'
  | 'REPORT_READY'
  | 'CANCELLED'
  | 'FAILED'
export type Delivery = 'READY_TO_SHIP' | 'CONDITIONAL' | 'BLOCKED' | 'UNDETERMINED'
export type Verdict = 'pass' | 'fail_confirmed' | 'insufficient_evidence' | 'needs_human_review'
export type Counts = Record<Verdict, number>
export type Severity = 'Critical' | 'High' | 'Medium' | 'Low' | 'Info'
export type Category =
  | 'doc_missing'
  | 'impl_defect'
  | 'test_insufficient'
  | 'rule_violation'
  | 'contract_mismatch'
  | 'unverified'
export type Method = 'GET' | 'HEAD' | 'OPTIONS' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
export type AgentMode = 'local_cli_agent' | 'http_mcp_agent'
export type Provider = 'disabled' | 'byom_api' | AgentMode
export type Preset = 'openai_compatible' | 'gemini' | 'ollama' | 'custom'
export interface Policy {
  blocking_min_severity?: Severity
  blocking_category_overrides?: Partial<Record<Category, boolean>>
}
export interface ScopedSample {
  method: Method
  path: string
  param_name: string
  value: string
}
export type LoginExchange = {
  endpoint_path: string
  method: 'POST'
  content_type: 'json' | 'form'
  body_template: { account_field: string; pass_field: string }
  extract_from: 'json_path' | 'cookie' | 'header'
  extract_key: string
  inject_as: 'bearer' | 'header' | 'cookie'
  inject_name?: string
}
export type BlackboxPolicy = {
  rate_limit_rps?: number
  readonly_max_retries?: number
  max_response_bytes?: number
  timeout_sec?: number
}
export type MemoryDecision = 'mark_false_positive' | 'approve_exception'
export interface MemoryRule {
  memory_rule_id: string
  project_id: string
  checkpoint_id: string
  category: string
  operation: string | null
  req_id: string | null
  role: string | null
  decision: MemoryDecision
  reason: string
  source_review_id: string
  enabled: boolean
  version: number
  created_at: string
  updated_at: string
}
export type MemoryAction = 'disable' | 'enable' | 'delete'
export type MemoryHit = {
  finding_id: string
  memory_rule_id: string
  applied_memory_decision: MemoryDecision
  effective: boolean
}
export interface Auth {
  login_exchange?: LoginExchange
  role: string
  type: 'bearer' | 'cookie' | 'api_key_header'
  header_name?: string
  secret_ref: string
}
export interface RetrievalConfig {
  code_rag_enabled?: boolean
  graph_rag_enabled?: boolean
  top_k?: number
}
export type RetrievalMode =
  'disabled' | 'lexical_ast' | 'local_hybrid' | 'external_embedding' | (string & {})
export interface RetrievalConfigSnapshot {
  code_rag_enabled: boolean
  graph_rag_enabled: boolean
  top_k: number
  retrieval_mode?: RetrievalMode
}
export interface E2ERoute {
  path: string
  label?: string
  requires_auth?: boolean
  role?: string
  expected_text?: string
}
export interface E2ELoginFlow {
  login_path: string
  account_label?: string
  role: string
  username_selector: string
  pass_field_selector: string
  submit_selector: string
  success_path_prefix?: string
}
export interface E2EConfig {
  enabled?: boolean
  routes?: E2ERoute[]
  login_flow?: E2ELoginFlow | null
  capture_screenshots?: boolean
  timeout_sec?: number
}
export interface CrossVerifyConfig {
  enabled?: boolean
  independent_prompt?: boolean
  max_candidates?: number
}
export interface M3ConfigSnapshot {
  linter_enabled: boolean
  e2e_enabled: boolean
  cross_verify_enabled: boolean
}
export interface AIUsage {
  total_calls: number
  cross_verify_calls: number
  prompt_tokens: number | null
  completion_tokens: number | null
  total_tokens: number | null
  token_source: 'provider_usage' | 'unavailable' | (string & {})
}
export interface Config {
  blackbox_policy?: BlackboxPolicy
  name: string
  version_ref: string
  mode: Mode
  environment?: Environment
  description?: string
  strict_offline?: boolean
  confirm_prod?: boolean
  confirm_remote?: boolean
  strong_build_check?: boolean
  blocking_policy?: Policy
  retrieval_config?: RetrievalConfig
  linter_config_path?: string | null
  linter_enabled?: boolean
  frontend_url?: string | null
  e2e_config?: E2EConfig
  cross_verify_config?: CrossVerifyConfig
  source_dir?: string | null
  manual_api_doc_path?: string | null
  requirements_path?: string | null
  openapi_ref?: string | null
  contract_rules_path?: string | null
  arch_doc_path?: string | null
  test_records_path?: string | null
  exclude_globs?: string[]
  base_url?: string
  allowed_methods?: Method[]
  sample_vars?: Record<string, string>
  scoped_samples?: ScopedSample[]
  auth_profiles?: Auth[]
  ai_provider_mode?: Provider
  ai_profile_id?: string | null
}
export interface Project {
  project_id: string
  routing?: Routing
  config: Config
  warnings: string[]
}
export interface ProjectQuery extends Paging {
  mode?: Mode
  status?: Status
  q?: string
}
export interface ProjectRow {
  project_id: string
  name: string
  mode: Mode
  version_ref: string
  environment: Environment
  strict_offline: boolean
  latest_batch: Latest | null
}
export type Latest = Pick<
  Batch,
  'batch_id' | 'version_ref' | 'status' | 'version' | 'report_revision' | 'counts'
> & { delivery_recommendation: Delivery | null; graph_ready?: boolean }
export type ProbeSource = 'auto' | 'declared_openapi' | 'runtime_openapi'
export interface ContractProbe {
  operations: number
  duration_ms: number
  digest: string
  probed_slots?: string[]
}
export interface RuntimeProbe {
  reachable: boolean
  duration_ms: number
  build_ref: string | null
}
export type SecretInput =
  | {
      scope: 'login_exchange'
      project_id: string
      role: string
      value: { account_input: string; pass_input: string }
    }
  | ({ value: string } & (
      | { scope: 'ai'; ai_profile_id?: string }
      | { scope: 'target'; project_id: string; role: string; secret_ref?: string; batch_id?: never }
      | { scope: 'target'; batch_id: string; role: string; project_id?: never; secret_ref?: never }
    ))
export interface Secret {
  secret_ref: string
  secret_mask: string
}
export interface ProfileInput {
  label: string
  provider_mode: Provider
  allowlist_id?: string | null
  preset_type?: Preset
  base_url?: string
  model_name?: string
  declared_strict_local?: boolean
  secret_ref?: string | null
  timeout_sec?: number
  is_default?: boolean
}
export interface Profile extends Omit<ProfileInput, 'secret_ref'> {
  id: string
  secret_mask: string | null
  last_check_status: SelfCheck['status'] | null
  last_check_at: string | null
  capability_tags: string[]
}
export interface SelfCheck {
  status: 'ok' | 'failed' | 'skipped'
  latency_ms: number
  json_valid: boolean | null
  capability_tags: string[]
  error_code: string | null
}
export type ContractConsistency = 'verified_match' | 'unverifiable' | 'mismatch_detected'
export type BuildConsistency = ContractConsistency | 'user_declared_only'
export interface Batch {
  blackbox_policy?: BlackboxPolicy
  login_exchange_roles?: string[]
  routing?: Routing
  missing_ai_profile_ids?: string[]
  batch_id: string
  project_id: string
  version_ref: string
  mode: Mode
  environment: Environment
  target_base_url: string | null
  ai_profile_id?: string | null
  execution_scope: 'static_only' | 'dynamic' | null
  cancel_requested: boolean
  status: Status
  version: number
  plan_revision: number
  plan_digest: string | null
  report_revision: number
  build_consistency: BuildConsistency
  contract_consistency: ContractConsistency
  counts: Counts
  error_code: string | null
  missing_roles?: string[]
  retrieval_config?: RetrievalConfigSnapshot
  graph_ready?: boolean
  m3_config?: M3ConfigSnapshot
  e2e_available?: boolean
  ai_usage?: AIUsage | null
}
export interface ExportState {
  readonly_export_eligible: boolean
  export_ineligible_reason?: string | null
}
export type BatchDetail = Batch & ExportState
type JsonObject = Record<string, unknown>
export interface Preview {
  payload_digest: string
  receivers: { host: string; model: string; nodes?: NodeName[]; ai_profile_id?: string }[]
  categories: string[]
  fragments: number
  filtered: number
  payload: Page<JsonObject> | null
}
export interface Consent {
  expected_version: number
  payload_digest: string
  decision: 'allow_once' | 'fallback_deterministic'
}
export interface BatchEvent {
  seq_id: number
  event: 'snapshot' | 'stage' | 'progress' | 'warning' | 'terminal'
  batch_id: string
  status: Status
  version: number
  message: string
}
export interface Finding {
  memory_rule_id?: string | null
  applied_memory_decision?: MemoryDecision | null
  role?: string | null
  finding_id: string
  checkpoint_id: string
  req_id: string | null
  title: string
  category: Category
  severity: Severity
  is_blocking: boolean
  verdict: Verdict
  evidence_source:
    | 'deterministic_ast'
    | 'deterministic_openapi'
    | 'deterministic_md_diff'
    | 'deterministic_linter'
    | 'code_rag'
    | 'graph_rag'
    | 'llm_proposal'
    | 'cross_verify'
    | 'dynamic_httpx'
    | 'dynamic_schemathesis'
    | 'dynamic_playwright'
    | 'human_review'
  evidence_scope: string
  path?: string | null
  endpoint_path?: string | null
  api_path?: string | null
  location_ref: string | null
  path_valid: boolean
  symbol_aligned: boolean | null
  evidence_support: 'supported_by_fact' | 'contradicted_by_fact' | 'unverified_semantic'
  evidence_verified: boolean
  next_action: string
}
export type ExecStatus =
  | 'PENDING'
  | 'DISPATCHING'
  | 'PASSED'
  | 'PASSED_CUSTOM'
  | 'ASSERTION_FAILED'
  | 'NETWORK_ERROR'
  | 'CIRCUIT_BROKEN'
  | 'CANCELLED'
  | 'SKIPPED_MISSING_CRED'
  | 'SKIPPED_MISSING_PARAM'
  | 'UNKNOWN_OUTCOME'
export interface Attempt {
  runner?: 'httpx' | 'schemathesis' | 'playwright'
  attempt_id?: string
  case_id: string
  attempt_no: number
  role: string
  is_mutating: boolean
  exec_status: ExecStatus
  actual_status: number | null
  duration_ms: number | null
  error_code: string | null
}
type Resolution = { decision: 'resolve_unknown_outcome'; attempt_id: string }
type Decision =
  | Resolution
  | {
      decision: 'confirm_defect' | 'mark_false_positive' | 'approve_exception'
      attempt_id?: string | null
    }
export type Review = Decision & {
  promote_to_memory?: boolean
  finding_id: string
  report_revision: number | null
  reason: string
  reviewer: string
  created_at: string
}
export type ReviewInput = { reason: string } & (
  | (Decision & {
      promote_to_memory?: boolean
      expected_report_revision: number
      expected_version?: never
    })
  | (Resolution & { expected_version: number; expected_report_revision?: never })
)
export type ReviewResult =
  | { report_revision: number; memory_rule_id?: string; delivery_recommendation: Delivery }
  | { report_revision: null; resolved_attempt_id: string; batch_status: 'CANCELLED' | 'FAILED' }
export interface RetrievedChunk {
  chunk_id: string
  file_path: string
  symbol_name?: string | null
  chunk_kind?: string | null
  start_line: number
  end_line: number
  score: number
  match_mode?: string
  summary: string | null
  purged?: boolean
}
export interface LinterIgnoredImport {
  contract_id?: string
  contract_name?: string
  source_module?: string
  target_module?: string
  file?: string
  file_path?: string
  line?: number
}
export interface LinterEvidence {
  contract_id?: string
  contract_name?: string
  contract_type?: string
  contracts_count?: number
  source_module?: string
  target_module?: string
  chain?: string[]
  import_chain?: string[]
  file?: string
  file_path?: string
  line?: number
  location_ref?: string
  statement?: string
  reason?: string
  message?: string
  ignored_imports_count?: number
  ignored_imports?: (string | LinterIgnoredImport)[]
}
export interface E2EFailedRequest {
  method: string
  path: string
  status: number | null
}
export interface E2EScreenshot {
  artifact_id: string
  route_path: string
  preview_url: string
  sha256: string
  width: number
  height: number
  redacted: boolean
  purged: boolean
}
export interface E2EEvidence {
  probe_id: string
  kind: string
  route_path: string
  role: string
  defect_types: string[]
  console_errors: string[]
  page_errors: string[]
  failed_requests: E2EFailedRequest[]
  screenshots: E2EScreenshot[]
  purged: boolean
}
export type CrossVerifyStatus = 'consensus' | 'challenged' | 'supplemented' | 'conflict'
export interface CrossVerifyCitation {
  kind?: string
  operation?: string
  file?: string
  line?: number
  quote?: string
}
export interface CrossVerifyOpinion {
  node_type: string
  model: string
  stance: 'agree' | 'challenge' | 'supplement' | (string & {})
  category?: Category | string
  severity?: Severity | string
  evidence_verified: boolean
  rationale: string
  citations?: CrossVerifyCitation[]
}
export interface CrossVerifySummary {
  status: CrossVerifyStatus | (string & {})
  conflict_detected: boolean
  opinions: CrossVerifyOpinion[]
}
export interface Evidence extends Finding {
  memory_eligible?: boolean
  locations?: Location[]
  requirement: string | null
  diff: string | null
  code_location: string | null
  exchange: JsonObject | null
  attempts_summary: Attempt[]
  reviews: Review[]
  retrieved_chunks?: RetrievedChunk[]
  graph_node_id?: string | null
  linter_evidence?: LinterEvidence | null
  e2e_evidence?: E2EEvidence | null
  cross_verify?: CrossVerifySummary | null
}
export interface Expected {
  expected_statuses: number[]
  content_type?: string
  json_path?: Record<string, string | number | boolean | null>
  body_contains?: string[]
  body_not_contains?: string[]
}
export interface CaseEdit {
  case_id: string
  selected: boolean
  path_params: Record<string, string>
  custom_expected: Expected | null
  override_reason: string | null
}
export interface Case extends CaseEdit {
  method: Method
  path: string
  role: string
  is_mutating: boolean
  param_state: 'not_applicable' | 'missing' | 'provided_unverified' | 'verified_precondition'
  request_template: JsonObject
  original_expected: Expected
  overridden_at: string | null
  overridden_by: string | null
  linked_req_version: string
  overrides_requirement_expectation: boolean
  yaml_raw: string
}
export interface E2EProbe {
  probe_id: string
  kind: 'login_check' | 'route_render' | (string & {})
  label: string
  path: string
  role: string
  is_mutating: boolean
  selected: boolean
}
export interface E2EPlanSummary {
  available: boolean
  enabled: boolean
  target_url: string | null
  max_probes: number
  e2e_digest: string | null
  reason: string | null
  probes: E2EProbe[]
}
export interface Plan extends ExportState {
  fuzz?: Fuzz
  e2e?: E2EPlanSummary
  batch_id: string
  version: number
  plan_revision: number
  plan_digest: string
  cases: Case[]
}
export interface PlanInput {
  fuzz_enabled?: boolean
  e2e_enabled?: boolean
  e2e_probe_ids?: string[]
  expected_plan_revision: number
  cases: CaseEdit[]
  confirm_readonly_export?: boolean
}
export type Resume = { expected_version: number } & (
  | { action: 'static_only_report' }
  | {
      action: 'run_dynamic'
      expected_plan_revision: number
      plan_digest: string
      confirm_fuzz?: boolean
      confirm_e2e?: boolean
      confirm_mutating?: boolean
    }
)
export interface Report {
  mode?: Mode
  observation_boundary?: string | null
  memory_hits?: MemoryHit[]
  batch_id: string
  report_revision: number
  delivery_recommendation: Delivery
  delivery_reasons: string[]
  build_consistency: BuildConsistency
  contract_consistency: ContractConsistency
  execution_scope: 'static_only' | 'dynamic'
  strict_offline: boolean
  requirements: number
  checkpoints: number
  findings: number
  cases: number
  counts: Counts
  by_status: Partial<Record<ExecStatus, number>>
  case_attempts_summary: Attempt[]
  untested: string[]
  exceptions: Review[]
  entries: Finding[]
}

export interface Agent {
  allowlist_id: string
  provider_mode: AgentMode
  label: string
  availability: 'available' | 'missing' | 'blocked'
  models: string[]
  source?: string
  base_url?: string | null
  endpoint?: string | null
  requires_secret_ref?: boolean
  requires_auth?: boolean
  secret_required?: boolean
  requires_secret?: boolean
  auth_required?: boolean
}
export interface Catalog {
  items: Agent[]
  warnings: string[]
}
export type NodeName = 'embedding' | 'alignment' | 'test_gen' | 'cross_verify'
export type Routes = Record<NodeName, string | null>
export interface Routing {
  revision: number
  routes: Routes
  effective: Routes
  active_nodes: NodeName[]
}
export interface RoutingInput {
  project_id: string
  expected_revision: number
  routes: Routes
}
export interface Location {
  kind: 'md' | 'openapi' | 'ast'
  ref: string
  start?: number
  end?: number
  field?: string
}
export interface Fuzz {
  available: boolean
  enabled: boolean
  case_ids: string[]
  max_requests: number
  sample_digest: string | null
  reason: string | null
}
export type Side = Pick<
  Report,
  | 'batch_id'
  | 'report_revision'
  | 'build_consistency'
  | 'contract_consistency'
  | 'execution_scope'
  | 'delivery_recommendation'
> & { version_ref: string; status?: 'REPORT_READY' }
export type Kind =
  'new_issue' | 'fixed_verified' | 'regressed' | 'evidence_upgraded' | 'untested_in_target'
export interface Change {
  kind: Kind
  checkpoint_id: string
  base_finding_id: string | null
  target_finding_id: string | null
  attempt_ids: string[]
  reason: string
}
export type CompareQuery = Paging & {
  base_batch_id: string
  target_batch_id: string
  kind?: Kind
} & (
    | { base_revision: number; target_revision: number }
    | { base_revision?: never; target_revision?: never }
  )
export interface Comparison {
  base: Side
  target: Side
  counts: Record<Kind, number>
  changes: Page<Change>
}
export type GraphNodeKind =
  'requirement' | 'openapi_op' | 'code_route' | 'code_symbol' | 'test_case' | 'finding'
export type GraphEdgeRelation =
  'DECLARES_OP' | 'IMPLEMENTS_OP' | 'DEPENDS_ON' | 'TESTED_BY' | 'EVIDENCES' | 'RETRIEVED_FOR'
export type GraphEdgeOrigin = 'deterministic' | 'retrieved'
export type BrokenLinkType =
  | 'req_unmapped'
  | 'op_unimplemented'
  | 'route_undocumented'
  | 'restricted_untested'
  | 'route_untested'
  | 'finding_unverified'
export interface GraphNode {
  id: string
  kind: GraphNodeKind
  label: string
  req_id: string | null
  location_ref: string | null
  snippet: string | null
  has_broken_link: boolean
  finding_id: string | null
  meta?: JsonObject
}
export interface GraphEdge {
  id: string
  source: string
  target: string
  relation: GraphEdgeRelation | (string & {})
  origin: GraphEdgeOrigin
  score: number | null
  chunk_id: string | null
}
export interface BrokenLink {
  id: string
  type: BrokenLinkType | (string & {})
  source_node_id: string
  target_node_id: string | null
  req_id: string | null
  reason: string
  recommended_action: string
  related_finding_ids: string[]
  candidate_chunk_ids: string[]
}
export interface GraphStats {
  nodes_by_kind: Record<GraphNodeKind, number>
  edges_by_origin: Record<GraphEdgeOrigin, number>
  broken_by_type: Record<string, number>
}
export interface GraphQuery {
  kind?: GraphNodeKind
  only_broken?: boolean
  req_id?: string
}
export interface BatchGraph {
  batch_id: string
  graph_ready: boolean
  purged: boolean
  reason: string | null
  retrieval_config?: RetrievalConfigSnapshot | null
  nodes: GraphNode[]
  edges: GraphEdge[]
  broken_links: BrokenLink[]
  stats: GraphStats
}
export type Experiment = 'E0-static' | 'E0' | 'E1' | 'E1b' | 'E2' | 'E3' | 'E4'
export type M2Metric =
  | 'cross_file_recall_at_k'
  | 'broken_link_precision'
  | 'broken_link_recall'
  | 'rag_fp_suppression_rate'
export type M2Breakdown = Partial<Record<M2Metric, { numerator: number; denominator: number }>>
export type M2Metrics = Partial<Record<M2Metric, number | null>>
export type M3Metric =
  | 'layer_violation_recall'
  | 'e2e_defect_capture_rate'
  | 'cross_verify_conflict_recall'
  | 'cross_verify_cap_compliance_rate'
export type M3Breakdown = Partial<Record<M3Metric, { numerator: number; denominator: number }>>
export type M3Metrics = Partial<Record<M3Metric, number | null>>
export interface CostComparison {
  total_ai_calls: number | null
  alignment_calls?: number | null
  cross_verify_calls: number | null
  prompt_tokens: number | null
  completion_tokens: number | null
  total_tokens: number | null
  token_source?: 'provider_usage' | 'unavailable' | (string & {}) | null
  tokens_per_extra_finding: number | null
}
export interface RunInput {
  suite: 'demo-report-app'
  experiment: Experiment
  ai_profile_id?: string
  strict_offline?: boolean
}
export interface Accepted {
  run_id: string
  batch_id: string
  status: Status
}
export type Metric =
  | 'checkpoint_coverage'
  | 'verdict_accuracy'
  | 'fpr'
  | 'fnr'
  | 'positive_pass_rate'
  | 'category_accuracy'
  | 'location_accuracy'
  | 'ai_schema_pass_rate'
  | 'duplicate_rate'
  | 'out_of_scope_misjudgments'
  | 'extra_findings_count'
export type Breakdown = Partial<Record<Metric, { numerator: number; denominator: number }>>
export type Metrics = Partial<Record<Metric, number | null>> & {
  breakdown?: Breakdown
  security_details?: JsonObject
  stage_durations_ms?: Record<string, number>
}
export interface Run {
  run_id: string
  batch_id: string | null
  status: Status | null
  suite: string
  experiment: Experiment
  created_at: string
  comparable: boolean
  reason: string | null
  metrics: Metrics | null
  common_metrics?: Metrics | null
  breakdown?: Breakdown
  common_breakdown?: Breakdown
  m2_metrics?: M2Metrics | null
  m2_breakdown?: M2Breakdown | null
  m3_metrics?: M3Metrics | null
  m3_breakdown?: M3Breakdown | null
  cost_comparison?: CostComparison | null
  security_pass: boolean | null
  security_details?: JsonObject
  stage_durations_ms?: Record<string, number>
  experiment_snapshot_json: JsonObject & {
    dataset_version?: string | null
    scoring_version?: string | null
    rule_version?: string | null
    scope?: string | null
    execution_scope?: string | null
    applicable?: string[]
    applicable_checkpoints?: string[]
    routing?: Routing
    retrieval_config?: RetrievalConfigSnapshot | null
  }
}
