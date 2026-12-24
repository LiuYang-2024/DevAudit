// v0.3-M1a-frozen. IDs are opaque. Never serialize response objects as inputs.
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
export type Provider = 'disabled' | 'byom_api'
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
export interface Auth {
  role: string
  type: 'bearer' | 'cookie' | 'api_key_header'
  header_name?: string
  secret_ref: string
}
export interface Config {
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
  source_dir?: string | null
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
> & { delivery_recommendation: Delivery | null }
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
export type SecretInput = { value: string } & (
  | { scope: 'ai'; ai_profile_id?: string }
  | { scope: 'target'; project_id: string; role: string; secret_ref?: string; batch_id?: never }
  | { scope: 'target'; batch_id: string; role: string; project_id?: never; secret_ref?: never }
)
export interface Secret {
  secret_ref: string
  secret_mask: string
}
export interface ProfileInput {
  label: string
  provider_mode: Provider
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
}
export interface ExportState {
  readonly_export_eligible: boolean
  export_ineligible_reason?: string | null
}
export type BatchDetail = Batch & ExportState
type JsonObject = Record<string, unknown>
export interface Preview {
  payload_digest: string
  receivers: { host: string; model: string }[]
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
    | 'dynamic_httpx'
    | 'dynamic_schemathesis'
    | 'dynamic_playwright'
    | 'human_review'
  evidence_scope: string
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
  finding_id: string
  report_revision: number | null
  reason: string
  reviewer: string
  created_at: string
}
export type ReviewInput = { reason: string } & (
  | (Decision & { expected_report_revision: number; expected_version?: never })
  | (Resolution & { expected_version: number; expected_report_revision?: never })
)
export type ReviewResult =
  | { report_revision: number; delivery_recommendation: Delivery }
  | { report_revision: null; resolved_attempt_id: string; batch_status: 'CANCELLED' | 'FAILED' }
export interface Evidence extends Finding {
  requirement: string | null
  diff: string | null
  code_location: string | null
  exchange: JsonObject | null
  attempts_summary: Attempt[]
  reviews: Review[]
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
export interface Plan extends ExportState {
  batch_id: string
  version: number
  plan_revision: number
  plan_digest: string
  cases: Case[]
}
export interface PlanInput {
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
      confirm_mutating?: boolean
    }
)
export interface Report {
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
