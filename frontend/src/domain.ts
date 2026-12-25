import type {
  Agent,
  Config,
  Method,
  Profile,
  ProfileInput,
  Provider,
  Mode,
  Delivery,
  Status,
  SelfCheck,
  Category,
  RetrievalConfig,
  E2EConfig,
  E2ELoginFlow,
  E2ERoute,
  CrossVerifyConfig,
} from './types.ts'
export const modes: Record<Mode, string> = {
  whitebox: '白盒',
  blackbox: '黑盒',
  static_only: '纯静态',
}
export const statuses: Record<Status, string> = {
  DRAFT: '草稿',
  READY: '就绪',
  STATIC_SCANNING: '静态扫描中',
  WAITING_PRIVACY: '待隐私确认',
  AI_ANALYZING: '模型分析中',
  WAITING_HUMAN: '待人工确认',
  DYNAMIC_TESTING: '接口验证中',
  REPORT_GENERATING: '生成报告中',
  REPORT_READY: '报告就绪',
  CANCELLED: '已取消',
  FAILED: '失败',
}
const badges: Record<Delivery, [string, string]> = {
  READY_TO_SHIP: ['pass', '可交付'],
  CONDITIONAL: ['review', '有条件交付'],
  UNDETERMINED: ['missing', '暂无法判断'],
  BLOCKED: ['fail', '暂不建议交付'],
}
export function delivery(key: string | null) {
  return key && Object.hasOwn(badges, key) ? badges[key as Delivery] : badges.UNDETERMINED
}
export const categories: Record<Category, string> = {
  doc_missing: '文档缺失',
  impl_defect: '实现缺陷',
  test_insufficient: '测试不足',
  rule_violation: '规则违规',
  contract_mismatch: '契约冲突',
  unverified: '待核实',
}
export const readonlyMethods: Method[] = ['GET', 'HEAD', 'OPTIONS']
export const methods: Method[] = [...readonlyMethods, 'POST', 'PUT', 'PATCH', 'DELETE']
export const defaultRetrievalConfig: Required<RetrievalConfig> = {
  code_rag_enabled: false,
  graph_rag_enabled: false,
  top_k: 5,
}
export function normalizeRetrieval(rc?: RetrievalConfig): Required<RetrievalConfig> {
  const top = rc?.top_k
  return {
    code_rag_enabled: !!rc?.code_rag_enabled,
    graph_rag_enabled: !!rc?.graph_rag_enabled,
    top_k: typeof top === 'number' && Number.isSafeInteger(top) && top >= 1 && top <= 20 ? top : 5,
  }
}
export function supportsCodeRag(c: Pick<Config, 'mode' | 'source_dir'>) {
  return c.mode !== 'blackbox' && !!c.source_dir?.trim()
}
export function supportsLinter(c: Pick<Config, 'mode' | 'source_dir'>) {
  return c.mode !== 'blackbox' && !!c.source_dir?.trim()
}
export function supportsE2E(c: Pick<Config, 'mode'>) {
  return c.mode !== 'static_only'
}
export function supportsCrossVerify(c: Pick<Config, 'ai_provider_mode'>) {
  return !!c.ai_provider_mode && c.ai_provider_mode !== 'disabled'
}
export const defaultE2EConfig: Required<E2EConfig> = {
  enabled: false,
  routes: [],
  login_flow: null,
  capture_screenshots: true,
  timeout_sec: 15,
}
export const defaultE2ELoginFlow: E2ELoginFlow = {
  login_path: '/ui/login',
  account_label: '',
  role: 'normal_user',
  username_selector: '#login-user',
  pass_field_selector: '#login-pass',
  submit_selector: '#login-submit',
  success_path_prefix: '/ui/reports',
}
export const defaultCrossVerifyConfig: Required<CrossVerifyConfig> = {
  enabled: false,
  independent_prompt: true,
  max_candidates: 16,
}
export function normalizeE2E(ec?: E2EConfig): Required<E2EConfig> {
  const timeout = ec?.timeout_sec
  const routes: E2ERoute[] = Array.isArray(ec?.routes)
    ? ec.routes.map((r) => ({
        path: r.path ?? '',
        label: r.label ?? '',
        requires_auth: r.requires_auth ?? (!!r.role && r.role !== 'anonymous'),
        role: r.role ?? 'anonymous',
        expected_text: r.expected_text ?? '',
      }))
    : []
  const lf = ec?.login_flow
  const login_flow: E2ELoginFlow | null = lf
    ? {
        login_path: lf.login_path ?? '',
        account_label: lf.account_label ?? '',
        role: lf.role ?? '',
        username_selector: lf.username_selector ?? '',
        pass_field_selector: lf.pass_field_selector ?? '',
        submit_selector: lf.submit_selector ?? '',
        success_path_prefix: lf.success_path_prefix ?? '',
      }
    : null
  return {
    enabled: !!ec?.enabled,
    routes,
    login_flow,
    capture_screenshots: ec?.capture_screenshots ?? true,
    timeout_sec:
      typeof timeout === 'number' && Number.isSafeInteger(timeout) && timeout >= 5 && timeout <= 60
        ? timeout
        : 15,
  }
}
export function normalizeCrossVerify(cv?: CrossVerifyConfig): Required<CrossVerifyConfig> {
  const max = cv?.max_candidates
  return {
    enabled: !!cv?.enabled,
    independent_prompt: cv?.independent_prompt ?? true,
    max_candidates:
      typeof max === 'number' && Number.isSafeInteger(max) && max >= 1 && max <= 32 ? max : 16,
  }
}
export function validRelativePath(raw: string) {
  return !!raw.trim() && !/^(?:[\\/]|[a-z]+:)|(?:^|[\\/])\.\.(?:[\\/]|$)/i.test(raw.trim())
}
export function draft(c: Config = { name: '', version_ref: '', mode: 'whitebox' }): Config {
  return {
    environment: 'local',
    strict_offline: false,
    strong_build_check: false,
    ai_provider_mode: 'disabled',
    ai_profile_id: null,
    ...(c.mode === 'static_only' ? {} : { allowed_methods: readonlyMethods }),
    ...c,
    blocking_policy: {
      blocking_min_severity: 'High',
      blocking_category_overrides: {},
      ...c.blocking_policy,
    },
    retrieval_config: normalizeRetrieval(c.retrieval_config),
    linter_enabled: !!c.linter_enabled,
    e2e_config: normalizeE2E(c.e2e_config),
    cross_verify_config: normalizeCrossVerify(c.cross_verify_config),
  }
}

export type SampleRow = { name: string; value: string }
export function samples(c: Config) {
  return Object.entries(c.sample_vars ?? {}).map(([name, value]) => ({ name, value }))
}
export function serialize(c: Config, rows = samples(c)): Config {
  // Keep every non-empty path byte-for-byte, including ./ and Unicode aliases.
  const result = { ...c }
  if (c.mode !== 'blackbox') delete result.blackbox_policy
  for (const key of [
    'description',
    'openapi_ref',
    'requirements_path',
    'source_dir',
    'contract_rules_path',
    'arch_doc_path',
    'test_records_path',
  ] as const) {
    if (!result[key]?.trim()) delete result[key]
  }
  if (c.mode === 'blackbox') {
    delete result.source_dir
    delete result.linter_config_path
    if (result.linter_enabled !== undefined) result.linter_enabled = false
  }
  if (c.mode === 'static_only') {
    delete result.base_url
    delete result.frontend_url
    delete result.allowed_methods
    delete result.sample_vars
    delete result.scoped_samples
    delete result.auth_profiles
  } else {
    result.sample_vars = Object.fromEntries(rows.map((r) => [r.name, r.value]))
    if (c.environment === 'prod')
      result.allowed_methods = (c.allowed_methods ?? readonlyMethods).filter((m) =>
        readonlyMethods.includes(m),
      )
  }
  if (c.environment !== 'prod') delete result.confirm_prod
  if (!result.base_url || loopback(result.base_url)) delete result.confirm_remote
  if (!c.ai_provider_mode || c.ai_provider_mode === 'disabled') result.ai_profile_id = null
  if (c.retrieval_config) {
    const rc = normalizeRetrieval(c.retrieval_config)
    result.retrieval_config = {
      ...rc,
      code_rag_enabled: rc.code_rag_enabled && supportsCodeRag(result),
    }
  }
  if (c.linter_enabled !== undefined) {
    result.linter_enabled = !!c.linter_enabled && supportsLinter(result)
  }
  if (c.e2e_config) {
    const ec = normalizeE2E(c.e2e_config)
    result.e2e_config = {
      ...ec,
      enabled: ec.enabled && supportsE2E(result),
      login_flow: supportsE2E(result) && result.environment !== 'prod' ? ec.login_flow : null,
    }
  }
  if (c.cross_verify_config) {
    const cv = normalizeCrossVerify(c.cross_verify_config)
    result.cross_verify_config = {
      ...cv,
      enabled: cv.enabled && supportsCrossVerify(result),
    }
  }
  return result
}
export function validRoot(raw = '') {
  if (!/^https?:\/\/[^/?#@\\\s]+(?:\/[^?#\\\s]*)?$/i.test(raw)) return false
  try {
    const url = new URL(raw)
    return (
      !!url.hostname &&
      !url.username &&
      !url.password &&
      !['169.254.169.254', 'metadata.google.internal', '[fd00:ec2::254]'].includes(url.hostname)
    )
  } catch {
    return false
  }
}
// Browser-side allowlist only. DNS pinning and redirect checks belong to the service.
export function loopback(raw = '') {
  return validRoot(raw) && /^https?:\/\/(127\.0\.0\.1|localhost|\[::1\])(:\d+)?(\/|$)/i.test(raw)
}
export const networkRef = (value?: string | null) =>
  /^(?:[a-z][\w+.-]*:\/|[\\/]{2})/i.test(value?.trim() ?? '')
export function allowsOpenapiUrl(c: Pick<Config, 'mode' | 'strict_offline'>) {
  return c.mode !== 'static_only' && !c.strict_offline
}
export function localModel(profile?: ProfileInput) {
  return (
    profile?.provider_mode === 'byom_api' &&
    loopback(profile.base_url) &&
    profile.declared_strict_local === true
  )
}
type ModelChoice = Omit<Config, 'ai_provider_mode'> & {
  ai_provider_mode?: Provider | 'proxy'
}
export type Issue = { field: string; message: string; step: number }
export function conflicts(c: ModelChoice, profile?: ProfileInput): Issue[] {
  const list: Issue[] = []
  const offline = c.strict_offline
  if (offline && c.ai_provider_mode && c.ai_provider_mode !== 'disabled') {
    if (c.ai_provider_mode !== 'byom_api' || !localModel(profile))
      list.push({
        field: 'ai_profile_id',
        step: 2,
        message:
          '严格离线禁用云服务、代理、CLI 和 MCP。请在模型设置声明纯本机回环且无云转发，或切换纯规则。',
      })
  }
  if (offline && c.mode !== 'static_only' && c.base_url && !loopback(c.base_url))
    list.push({
      field: 'base_url',
      step: 1,
      message: '目标地址仅允许 127.0.0.1、[::1] 或只解析到回环的 localhost。',
    })
  if (offline && c.mode !== 'static_only' && c.frontend_url?.trim() && !loopback(c.frontend_url))
    list.push({
      field: 'frontend_url',
      step: 1,
      message: '前端 E2E 探测地址仅允许 127.0.0.1、[::1] 或只解析到回环的 localhost。',
    })
  if (networkRef(c.openapi_ref) && !allowsOpenapiUrl(c))
    list.push({
      field: 'openapi_ref',
      step: 1,
      message:
        c.mode === 'static_only'
          ? '纯静态声明契约仅允许本地文件。'
          : '严格离线时，OpenAPI 声明契约请改用本地文件路径，不能填回环 URL。白盒和黑盒可通过回环目标根地址（base_url）探测运行契约（OP-05）。',
    })
  return list
}
export function applyCorrections(c: Config, issues: Issue[]) {
  const next = { ...c }
  for (const i of issues) {
    if (i.field === 'ai_profile_id') {
      next.ai_provider_mode = 'disabled'
      next.ai_profile_id = null
    }
    if (i.field === 'base_url') {
      next.base_url = ''
      next.confirm_remote = false
    }
    if (i.field === 'frontend_url') next.frontend_url = null
    if (i.field === 'openapi_ref') next.openapi_ref = ''
  }
  return next
}
export function validate(c: Config, rows: SampleRow[], profiles: Profile[]): Issue[] {
  const model = profiles.find(
    (m) => m.id === c.ai_profile_id && m.provider_mode === c.ai_provider_mode,
  )
  const errors = conflicts(c, model)
  function add(field: string, message: string, step = 1) {
    errors.push({ field, message, step })
  }
  if (!c.name.trim()) add('name', '请输入项目名称', 0)
  if (!c.version_ref.trim()) add('version_ref', '请填写声明版本', 0)
  if (c.environment === 'prod' && !c.confirm_prod)
    add('confirm_prod', '生产环境须二次确认，强制只读', 0)
  const manual = c.manual_api_doc_path
  if (manual != null && !validRelativePath(manual))
    add('manual_api_doc_path', '请使用授权根内的相对路径，移除文档请点击清空。')
  if (
    c.mode !== 'blackbox' &&
    c.linter_config_path != null &&
    !validRelativePath(c.linter_config_path)
  )
    add(
      'linter_config_path',
      '请使用授权根内的相对路径（如 ./.importlinter），移除配置请点击清空。',
    )
  if (c.mode === 'whitebox' && !c.source_dir?.trim()) add('source_dir', '白盒需要源码目录')
  if (
    (c.mode === 'blackbox' || (c.mode === 'static_only' && !c.source_dir?.trim())) &&
    !c.openapi_ref?.trim()
  )
    add('openapi_ref', '请提供 OpenAPI 或适用的源码目录')
  if (allowsOpenapiUrl(c) && networkRef(c.openapi_ref) && !validRoot(c.openapi_ref!))
    add('openapi_ref', '契约地址需为安全的 HTTP(S) 地址')
  if (c.mode !== 'static_only') {
    if (!validRoot(c.base_url)) add('base_url', '请输入 HTTP(S) 服务根地址，不能含凭据、查询或片段')
    else if (!loopback(c.base_url) && !c.confirm_remote) add('confirm_remote', '请确认非回环目标')
    if (c.frontend_url != null) {
      if (!c.frontend_url.trim())
        add('frontend_url', '请输入合法回环 HTTP(S) 前端地址，留空复用 base_url 请点击清空。')
      else if (!loopback(c.frontend_url) && !errors.some((e) => e.field === 'frontend_url'))
        add(
          'frontend_url',
          '前端 E2E 探测地址仅允许合法回环 HTTP(S) 地址（如 http://127.0.0.1:8000）。',
        )
    }
    if (!c.allowed_methods?.length) add('allowed_methods', '请至少选择一种允许方法')
    const names = new Set<string>()
    rows.forEach(({ name, value }, i) => {
      if (!name.trim() || !value.trim() || names.has(name))
        add('sample' + i, '全局样本第 ' + (i + 1) + ' 行缺值或重名，请改用限定接口')
      names.add(name)
    })
    const scoped = new Set<string>()
    c.scoped_samples?.forEach(({ method, path, param_name, value }, i) => {
      const key = JSON.stringify([method, path, param_name])
      if (!path.startsWith('/') || !param_name.trim() || !value.trim() || scoped.has(key))
        add('scope' + i, '限定样本第 ' + (i + 1) + ' 行路径、参数或值无效，或绑定重复')
      scoped.add(key)
    })
  }
  if (c.ai_provider_mode && c.ai_provider_mode !== 'disabled' && !model)
    add('ai_profile_id', '请选择有效模型配置或纯规则', 2)
  if (c.retrieval_config?.code_rag_enabled && !supportsCodeRag(c))
    add('code_rag_enabled', '黑盒或无源码目录不支持代码分块，请关闭 Code RAG 或补充源码目录', 2)
  if (c.retrieval_config?.top_k !== undefined) {
    const k = c.retrieval_config.top_k
    if (!Number.isSafeInteger(k) || k < 1 || k > 20)
      add('top_k', 'Top-K 召回上限须为 1–20 的整数', 2)
  }
  if (c.linter_enabled) {
    if (!supportsLinter(c))
      add('linter_enabled', '黑盒或无源码目录不支持目标项目分层检查，请关闭或补充源码目录', 2)
    else if (!c.linter_config_path?.trim())
      add('linter_config_path', '启用目标项目分层检查需在步骤 2 指定 .importlinter 路径', 1)
  }
  if (c.e2e_config?.enabled) {
    if (!supportsE2E(c)) add('e2e_enabled', '纯静态模式不支持 Playwright 前端 E2E 探测', 2)
    if (c.e2e_config.timeout_sec !== undefined) {
      const t = c.e2e_config.timeout_sec
      if (!Number.isSafeInteger(t) || t < 5 || t > 60)
        add('e2e_timeout_sec', 'E2E 超时须为 5–60 秒的整数', 2)
    }
    const routes = c.e2e_config.routes ?? []
    if (routes.length > 8) add('e2e_routes', '核心只读路由最多配置 8 条', 2)
    routes.forEach((r, i) => {
      if (!r.path.trim().startsWith('/'))
        add('e2e_route_' + i, 'E2E 路由第 ' + (i + 1) + ' 行路径须以 / 开头', 2)
    })
    const lf = c.e2e_config.login_flow
    if (lf) {
      if (c.environment === 'prod')
        add('e2e_login_enabled', '生产环境自动禁用受控登录主流程验证', 2)
      else {
        if (!lf.login_path.trim().startsWith('/')) add('e2e_login_path', '登录路径须以 / 开头', 2)
        if (!lf.role.trim() || lf.role.trim() === 'anonymous')
          add('e2e_login_role', '受控登录角色不能为空或 anonymous', 2)
        if (!lf.username_selector.trim()) add('e2e_username_selector', '请填写账号输入框选择器', 2)
        if (!lf.pass_field_selector.trim())
          add('e2e_pass_field_selector', '请填写密文输入框选择器', 2)
        if (!lf.submit_selector.trim()) add('e2e_submit_selector', '请填写登录提交按钮选择器', 2)
        if (lf.success_path_prefix?.trim() && !lf.success_path_prefix.trim().startsWith('/'))
          add('e2e_success_path_prefix', '登录成功前缀须以 / 开头', 2)
      }
    }
  }
  if (c.cross_verify_config?.enabled) {
    if (!supportsCrossVerify(c))
      add('cross_verify_enabled', '当前模型为纯规则（disabled），无法启用多 Agent 交叉验证', 2)
    if (c.cross_verify_config.max_candidates !== undefined) {
      const m = c.cross_verify_config.max_candidates
      if (!Number.isSafeInteger(m) || m < 1 || m > 32)
        add('cross_verify_max_candidates', '交叉复核候选上限须为 1–32 的整数', 2)
    }
  }
  return errors.sort((a, b) => a.step - b.step)
}

export function capabilities(c: Config, hasBuild: boolean, hasSamples: boolean) {
  const white = c.mode === 'whitebox',
    staticOnly = c.mode === 'static_only'
  const can: string[] = [],
    gaps: string[] = [],
    untested: string[] = []
  let uncertain = false,
    conditional = false
  if (c.mode !== 'blackbox' && c.source_dir) can.push('源码 AST 与路由骨架')
  if (c.openapi_ref) {
    if (allowsOpenapiUrl(c) || !networkRef(c.openapi_ref)) can.push('接口契约核对')
  } else if (white) {
    gaps.push('缺 OpenAPI，模型与文档约束待核')
    conditional = true
  }
  if (!c.requirements_path) {
    gaps.push('缺需求，业务及权限符合性证据不足')
    uncertain = true
  }
  if (!c.contract_rules_path) gaps.push('缺契约规范，规则依据不足')
  if (!c.manual_api_doc_path?.trim()) untested.push('手工 MD 未启用，不影响其他检查')
  else if (
    (c.mode !== 'blackbox' && c.source_dir?.trim()) ||
    (c.openapi_ref?.trim() && (allowsOpenapiUrl(c) || !networkRef(c.openapi_ref)))
  )
    can.push('MD ↔ OpenAPI / 源码差异比对 · ' + c.manual_api_doc_path)
  else gaps.push('手工 MD 等待 OpenAPI 或源码')
  if (c.ai_provider_mode !== 'disabled' && c.ai_profile_id) can.push('模型辅助分析（须授权）')
  else untested.push('跳过 AI 语义分析与用例生成')
  if (c.retrieval_config?.code_rag_enabled && supportsCodeRag(c)) can.push('Code RAG（词法/AST）')
  if (c.retrieval_config?.graph_rag_enabled) can.push('GraphRAG 断链追踪')
  if (c.linter_enabled && supportsLinter(c) && c.linter_config_path?.trim())
    can.push('目标分层检查 · ' + c.linter_config_path)
  if (c.e2e_config?.enabled && supportsE2E(c)) {
    const rc = c.e2e_config.routes?.length ?? 0
    const hasLogin = !!c.e2e_config.login_flow && c.environment !== 'prod'
    can.push(
      'Playwright 前端 E2E 探测（' +
        rc +
        ' 条路由' +
        (hasLogin ? ' + 受控登录' : '') +
        ' · 须 P5 核准）',
    )
  }
  if (c.cross_verify_config?.enabled && supportsCrossVerify(c))
    can.push('多 Agent 交叉复核（独立盲审 · 仅候选参考，不作终裁）')
  if (staticOnly) {
    untested.push('纯静态零动态，未验证运行表现')
    conditional = true
  } else {
    if (white && !hasBuild) {
      gaps.push('未取得构建指纹，声明版本不能归因源码行')
      conditional = true
    }
    if (c.strong_build_check) gaps.push('强构建核验已开启，未匹配将影响交付')
    if (c.mode === 'blackbox') {
      untested.push('黑盒无源码定位')
      conditional = true
    }
    if (c.strict_offline) {
      can.push('人工核准后仅验证回环目标，外部出站为零')
      if (c.ai_provider_mode === 'disabled') {
        can.push('可实跑确定性用例')
        conditional = true
      }
    } else can.push('人工核准后可执行接口验证')
    if ((c.auth_profiles?.length ?? 0) < 2) {
      untested.push(
        '未配置角色默认不选（SKIPPED_MISSING_CRED），不阻断已配角色。关键权限未测时暂无法判断',
      )
      conditional = true
    }
    if (!hasSamples) {
      untested.push('需要路径参数的用例缺样本，未测')
      conditional = true
    }
  }
  const ceiling = uncertain
    ? '暂无法判断'
    : conditional
      ? '有条件交付 · 关键缺证时暂无法判断'
      : '全通过、构建与契约双匹配且含动态验证才可能可交付'
  return { can, gaps, untested, ceiling }
}

export function profileForm(profile?: Profile): ProfileInput {
  if (!profile) return { provider_mode: 'disabled', label: '', is_default: false }
  const {
    provider_mode,
    label,
    is_default,
    preset_type,
    base_url,
    model_name,
    timeout_sec,
    declared_strict_local,
  } = profile
  return {
    provider_mode,
    label,
    is_default,
    model_name,
    timeout_sec,
    ...(agentMode(provider_mode)
      ? { allowlist_id: profile.allowlist_id }
      : { preset_type, base_url, declared_strict_local }),
  }
}
export function agentMode(mode: Provider) {
  return mode === 'local_cli_agent' || mode === 'http_mcp_agent'
}
export function available(a: Agent) {
  return (
    agentMode(a.provider_mode) &&
    /^[\w-]+$/.test(a.allowlist_id) &&
    a.availability === 'available' &&
    a.models.some((m) => !!m.trim())
  )
}
export function requiresSecret(a?: Agent) {
  return (
    a?.provider_mode === 'http_mcp_agent' &&
    (a.requires_secret ??
      a.requires_secret_ref ??
      a.secret_required ??
      a.requires_auth ??
      a.auth_required) === true
  )
}
export function approved(input: ProfileInput, entry?: Agent) {
  return (
    !!entry &&
    available(entry) &&
    entry.allowlist_id === input.allowlist_id &&
    entry.provider_mode === input.provider_mode &&
    !!input.model_name?.trim() &&
    entry.models.includes(input.model_name)
  )
}
export function compatible(profile: ProfileInput, offline: boolean) {
  return !offline || profile.provider_mode === 'disabled' || localModel(profile)
}
export function agentInput(input: ProfileInput, entry?: Agent) {
  if (!approved(input, entry)) throw Error('请先核准本机目录和模型。')
  const allowed = { ...input }
  if (!requiresSecret(entry)) delete allowed.secret_ref
  return profileBody(allowed)
}
export function profileBody(input: ProfileInput): ProfileInput
export function profileBody(
  input: ProfileInput,
  original: Profile | undefined,
): Partial<ProfileInput>
export function profileBody(input: ProfileInput, original?: Profile): Partial<ProfileInput> {
  const { label, provider_mode, is_default } = input
  const {
    allowlist_id,
    model_name,
    timeout_sec,
    secret_ref,
    base_url,
    preset_type,
    declared_strict_local,
  } = input
  const common = { label, provider_mode, is_default }
  const data =
    provider_mode === 'disabled'
      ? common
      : agentMode(provider_mode)
        ? {
            ...common,
            allowlist_id,
            model_name,
            timeout_sec,
            ...(provider_mode === 'http_mcp_agent' && secret_ref ? { secret_ref } : {}),
          }
        : {
            ...common,
            model_name,
            timeout_sec,
            secret_ref,
            base_url,
            preset_type,
            declared_strict_local,
          }
  if (!original || original.provider_mode !== provider_mode) return data
  return Object.fromEntries(
    Object.entries(data).filter(
      ([key, val]) =>
        val !== undefined && (key === 'secret_ref' || original[key as keyof Profile] !== val),
    ),
  )
}
export function passed(check: SelfCheck) {
  return (
    check.status === 'ok' &&
    check.json_valid === true &&
    check.error_code === null &&
    Number.isFinite(check.latency_ms) &&
    check.latency_ms >= 0 &&
    Array.isArray(check.capability_tags)
  )
}
