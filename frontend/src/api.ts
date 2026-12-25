import { index } from './search.ts'
import type * as T from './types.ts'

export interface Problem {
  code: string
  message: string
  scope?: 'ai' | 'target'
  ai_profile_id?: string | null
  roles?: string[]
  suggestion?: string
}
export class ApiError extends Error {
  status: number
  problem: Problem
  constructor(status: number, problem: Problem) {
    super(problem.message)
    this.problem = problem
    this.status = status
  }
}
const remedies: Record<string, string> = {
  MEMORY_RULE_VERSION_CONFLICT: '规则已变化，请核对最新状态后重新确认。',
  MEMORY_RULE_CONFLICT:
    '同一范围的规则已停用或决定不同。本次复核未保存，请管理已有规则或取消勾选后仅提交复核。',
  LOGIN_EXCHANGE_FAILED: '上游登录被拒绝或响应不合规，请核对声明后重新输入。',
  LOGIN_EXCHANGE_TIMEOUT: '上游登录超时，请核对目标后重新输入。',
  LOCAL_AUTH_REQUIRED: '从本机启动入口重新兑换会话。',
  ORIGIN_DENIED: '来源未授权，已停止操作。',
  NOT_FOUND: '资源不可见。',
  INVALID_INPUT: '请核对必填字段和填写格式。',
  STRICT_OFFLINE_CONFLICT: '请改用回环服务、本地文件或纯规则，然后重新保存。',
  UNSAFE_PATH_OR_SSRF_BLOCKED: '请检查授权根相对路径和服务地址，禁止敏感目录、元数据地址或跳转。',
  PROJECT_POLICY_VIOLATION: '请移除策略禁止项，确认不能越过项目策略。',
  MUTATING_CONFIRM_REQUIRED: '请返回计划重新核对并确认写操作。',
  SECRET_REAUTH_REQUIRED: '请补填缺失的会话凭证。',
  PLAN_MODIFIED: '计划已更新，请刷新批次和计划并重新核对。',
  BATCH_VERSION_CONFLICT: '版本已变化，请刷新批次和相关详情，重新确认。',
  PAYLOAD_DIGEST_MISMATCH: '接收方或内容已变化，请重新预览并手动决定。',
  STATE_CONFLICT: '当前阶段不允许此操作，请刷新状态。',
  IDEMPOTENCY_CONFLICT: '请求与已有意图冲突，请先刷新核对，再发起新操作。',
  UPSTREAM_TIMEOUT: '服务超时，请先核对状态，切勿重复提交。',
  INTERNAL_ERROR: '本机服务异常，请先刷新并核对状态。',
}
export function explain(e: unknown) {
  if (!(e instanceof ApiError)) return '未能读取本机服务响应，请检查连接并刷新核对状态。'
  const { code, message, suggestion, roles } = e.problem
  if (e.status === 404) return remedies.NOT_FOUND
  return [
    ...new Set([
      message,
      remedies[code],
      suggestion,
      roles?.length ? '缺失角色 ' + roles.join('、') : '',
    ]),
  ]
    .filter(Boolean)
    .join(' ')
}

// One instance per logical action. Keep a failed request's key until the
// caller changes intent, receives success or explicitly discards the action.
export class Intent {
  private signature?: string
  private key?: string
  for(method: string, path: string, body?: unknown) {
    const next = JSON.stringify([method, path, body], (_, v) =>
      v && typeof v === 'object' && !Array.isArray(v)
        ? Object.fromEntries(
            Object.keys(v)
              .sort()
              .map((k) => [k, v[k]]),
          )
        : v,
    )
    if (this.signature !== next || !this.key) {
      this.signature = next
      this.key = crypto.randomUUID()
    }
    return this.key
  }
  reset() {
    this.signature = undefined
    this.key = undefined
  }
}

const session = new AbortController()
export const authSignal = session.signal
authSignal.addEventListener('abort', () => index.clear(true))
export function workspaceChanged() {
  session.abort(
    new ApiError(401, { code: 'LOCAL_AUTH_REQUIRED', message: '工作区已切换，请重新读取。' }),
  )
}
interface Options {
  method?: 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  intent?: Intent
  query?: object
  signal?: AbortSignal
  accept?: string
  lastId?: number
}
async function request(path: string, options: Options = {}) {
  authSignal.throwIfAborted()
  const {
    method = 'GET',
    body,
    query,
    signal,
    accept = 'application/json',
    lastId,
    intent,
  } = options
  const params = new URLSearchParams()
  for (const [key, val] of Object.entries(query ?? {}))
    if (val !== undefined && val !== '') params.set(key, String(val))
  const headers = new Headers({ Accept: accept })
  if (method !== 'GET') headers.set('Content-Type', 'application/json')
  if (intent) headers.set('Idempotency-Key', intent.for(method, path, body))
  if (lastId !== undefined) headers.set('Last-Event-ID', String(lastId))
  const response = await fetch('/api/v1' + path + (params.size ? '?' + params : ''), {
    method,
    headers,
    body: JSON.stringify(body),
    credentials: 'same-origin',
    mode: 'same-origin',
    redirect: 'error',
    cache: 'no-store',
    signal: signal ? AbortSignal.any([authSignal, signal]) : authSignal,
  })
  if (!response.ok) {
    const status = response.status
    const resource = path.match(/^\/(projects|batches|findings)\/([\w-]+)(?:\/graph)?$/)
    if (status === 404 && resource)
      index.remove(resource[1] as 'projects' | 'batches' | 'findings', resource[2])
    if (status === 401 || status === 403) {
      const code = status === 401 ? 'LOCAL_AUTH_REQUIRED' : 'ORIGIN_DENIED'
      const error = new ApiError(status, { code, message: remedies[code] })
      session.abort(error)
      throw error
    }
    const problem = (await response.json().catch(() => null)) as Problem | null
    if (
      path.endsWith('/login-exchange') ||
      (path === '/secrets/session' && (body as T.SecretInput).scope === 'login_exchange')
    ) {
      const code =
        status === 502
          ? 'LOGIN_EXCHANGE_FAILED'
          : status === 504
            ? 'LOGIN_EXCHANGE_TIMEOUT'
            : (problem?.code ?? '')
      throw new ApiError(status, {
        code: Object.hasOwn(remedies, code) ? code : 'INVALID_INPUT',
        message: status === 409 ? '换取会话已变化，请重新确认并输入。' : '登录换取未完成。',
      })
    }
    throw new ApiError(
      status,
      problem?.code ? problem : { code: 'HTTP_ERROR', message: '本机请求失败 (' + status + ')' },
    )
  }
  authSignal.throwIfAborted()
  return response
}
async function json<R>(path: string, options: Options = {}): Promise<R> {
  const result = (await (await request(path, options)).json()) as R
  authSignal.throwIfAborted()
  options.signal?.throwIfAborted()
  options.intent?.reset()
  return result
}
function id(value: string) {
  if (!/^[A-Za-z0-9_-]+$/.test(value))
    throw new ApiError(400, { code: 'INVALID_INPUT', message: '资源标识无效' })
  return value
}
const project = (p: string) => '/projects/' + id(p)
const batch = (b: string) => '/batches/' + id(b)
const model = (m: string) => '/ai-profiles/' + id(m)
const finding = (f: string) => '/findings/' + id(f)
const post = <R>(path: string, body?: unknown, intent?: Intent) =>
  json<R>(path, { method: 'POST', body, intent })

export const api = {
  // OP-01..07
  projects: (query: T.ProjectQuery = {}, signal?: AbortSignal) =>
    json<T.Page<T.ProjectRow>>('/projects', { query, signal }).then((page) => {
      if (!signal?.aborted && !authSignal.aborted) index.projects(page.items)
      return page
    }),
  createProject: (body: T.Config, intent: Intent, signal?: AbortSignal) =>
    json<T.Project>('/projects', { method: 'POST', body, intent, signal }),
  project: (p: string, signal?: AbortSignal) => json<T.Project>(project(p), { signal }),
  saveProject: (p: string, body: T.Config, signal?: AbortSignal) =>
    json<T.Project>(project(p) + '/inputs', { method: 'PUT', body, signal }),
  probeOpenapi: (p: string, source: T.ProbeSource = 'auto') =>
    post<T.ContractProbe>(project(p) + '/probe-openapi', { source }),
  probeRuntime: (p: string) => post<T.RuntimeProbe>(project(p) + '/probe-runtime'),
  secret: (body: T.SecretInput, signal?: AbortSignal) =>
    json<T.Secret>('/secrets/session', { method: 'POST', body, signal }),
  memoryRules: (p: string, query: T.Paging = {}, signal?: AbortSignal) =>
    json<T.Page<T.MemoryRule>>(project(p) + '/memory-rules', { query, signal }),
  updateMemoryRule: (
    p: string,
    r: string,
    body: { action: T.MemoryAction; expected_version: number },
    intent: Intent,
    signal?: AbortSignal,
  ) =>
    json<{ memory_rule_id: string; enabled: boolean; deleted: boolean; version: number }>(
      project(p) + '/memory-rules/' + id(r),
      { method: 'POST', body, intent, signal },
    ),
  loginExchange: (
    p: string,
    body: { role: string; login_ref: string; login_exchange: T.LoginExchange },
    intent: Intent,
    signal?: AbortSignal,
  ) => json<T.Secret>(project(p) + '/login-exchange', { method: 'POST', body, intent, signal }),
  // OP-08..14
  detectLocal: (signal?: AbortSignal) => json<T.Catalog>('/ai-profiles/detect-local', { signal }),
  saveRouting: (body: T.RoutingInput) => json<T.Routing>('/ai-routing', { method: 'PUT', body }),
  profiles: (query: T.Paging = {}, signal?: AbortSignal) =>
    json<T.Page<T.Profile>>('/ai-profiles', { query, signal }),
  createProfile: (body: T.ProfileInput, intent: Intent) =>
    post<T.Profile>('/ai-profiles', body, intent),
  updateProfile: (m: string, body: Partial<T.ProfileInput>) =>
    json<T.Profile>(model(m), { method: 'PATCH', body }),
  deleteProfile: (m: string) => json<{ deleted: boolean }>(model(m), { method: 'DELETE' }),
  check: (m: string, body: { project_id?: string; strict_offline?: boolean } = {}) =>
    post<T.SelfCheck>(model(m) + '/self-check', body),
  // OP-15..20
  start: (p: string, intent: Intent) => post<T.Batch>(project(p) + '/batches', undefined, intent),
  preview: (
    b: string,
    query: T.Paging & { include_payload?: boolean } = {},
    signal?: AbortSignal,
  ) => json<T.Preview>(batch(b) + '/privacy-preview', { query, signal }),
  downloadPreview: async (b: string) =>
    (
      await request(batch(b) + '/privacy-preview', {
        query: { include_payload: true, download: true },
      })
    ).blob(),
  consent: (b: string, body: T.Consent, intent: Intent) =>
    post<T.Batch>(batch(b) + '/privacy-consent', body, intent),
  batch: (b: string, signal?: AbortSignal) =>
    json<T.BatchDetail>(batch(b), { signal }).then((row) => {
      if (!signal?.aborted && !authSignal.aborted && row.batch_id === b) index.batch(row)
      return row
    }),
  events,
  cancel: (b: string, expected_version: number, intent: Intent) =>
    post<Pick<T.Batch, 'batch_id' | 'cancel_requested' | 'version'>>(
      batch(b) + '/cancel',
      { expected_version },
      intent,
    ),
  // OP-21..29
  findings: (b: string, query: T.Paging = {}, signal?: AbortSignal) =>
    json<T.Page<T.Finding>>(batch(b) + '/findings', { query, signal }).then((page) => {
      if (!signal?.aborted && !authSignal.aborted) index.findings(b, page)
      return page
    }),
  evidence: (f: string, signal?: AbortSignal) => json<T.Evidence>(finding(f), { signal }),
  review: (f: string, body: T.ReviewInput, intent: Intent, signal?: AbortSignal) =>
    json<T.ReviewResult>(finding(f) + '/review', { method: 'POST', body, intent, signal }),
  plan: (b: string, signal?: AbortSignal) => json<T.Plan>(batch(b) + '/test-cases', { signal }),
  savePlan: (b: string, body: T.PlanInput, intent: Intent) =>
    json<T.Batch>(batch(b) + '/test-cases', { method: 'PUT', body, intent }),
  resume: (b: string, body: T.Resume, intent: Intent) =>
    post<T.Batch>(batch(b) + '/resume', body, intent),
  downloadCases: async (b: string) =>
    (await request(batch(b) + '/test-cases/export', { accept: 'application/zip' })).blob(),
  e2eArtifact: async (b: string, a: string, signal?: AbortSignal) => {
    const response = await request(batch(b) + '/e2e-artifacts/' + id(a), {
      accept: 'image/png',
      signal,
    })
    const blob = await response.blob()
    authSignal.throwIfAborted()
    signal?.throwIfAborted()
    return blob
  },
  report: (b: string, signal?: AbortSignal) => json<T.Report>(batch(b) + '/report', { signal }),
  graph: (b: string, query: T.GraphQuery = {}, signal?: AbortSignal) => {
    const clean: T.GraphQuery = {}
    if (query.kind) clean.kind = query.kind
    if (query.only_broken !== undefined) clean.only_broken = query.only_broken
    if (query.req_id?.trim()) clean.req_id = query.req_id.trim()
    return json<T.BatchGraph>(batch(b) + '/graph', { query: clean, signal }).then((result) => {
      if (!signal?.aborted && !authSignal.aborted && result.batch_id === b)
        index.graphStatus(b, result.graph_ready)
      return result
    })
  },
  batches: (p: string, query: T.Paging = {}, signal?: AbortSignal) =>
    json<T.Page<T.Side>>(project(p) + '/batches', { query, signal }),
  compare: (p: string, query: T.CompareQuery, signal?: AbortSignal) => {
    const {
      base_batch_id: base,
      target_batch_id: target,
      base_revision: a,
      target_revision: b,
    } = query
    if (
      id(base) === id(target) ||
      (a === undefined) !== (b === undefined) ||
      [a, b].some((v) => v !== undefined && (!Number.isSafeInteger(v) || v < 1))
    )
      throw new ApiError(400, {
        code: 'INVALID_INPUT',
        message: '请选择两个不同批次，续页需同时指定双方修订。',
      })
    return json<T.Comparison>(project(p) + '/compare', { query, signal })
  },
  startRun: (body: T.RunInput, intent: Intent) => post<T.Accepted>('/eval/runs', body, intent),
  runs: (
    query: T.Paging & { experiment?: T.Experiment; run_id?: string } = {},
    signal?: AbortSignal,
  ) => json<T.Page<T.Run>>('/eval/runs', { query, signal }),
  async downloadReport(
    b: string,
    format: 'html' | 'md',
    report_revision?: number,
    signal?: AbortSignal,
  ) {
    const response = await request(batch(b) + '/report/export', {
      query: { format, report_revision },
      signal,
      accept: format === 'html' ? 'text/html' : 'text/markdown',
    })
    const raw = response.headers.get('X-Report-Revision') ?? ''
    const revision = Number(raw)
    if (
      !/^[1-9]\d*$/.test(raw) ||
      !Number.isSafeInteger(revision) ||
      revision < 1 ||
      (report_revision !== undefined && revision !== report_revision)
    )
      throw new ApiError(409, {
        code: 'BATCH_VERSION_CONFLICT',
        message: '报告修订号不符，已暂停下载。',
      })
    const blob = await response.blob()
    authSignal.throwIfAborted()
    signal?.throwIfAborted()
    return {
      revision,
      blob,
      disposition: response.headers.get('Content-Disposition'),
    }
  },
}

// Caller reconciles OP-18 on disconnect before opening a fresh stream.
async function* events(
  b: string,
  signal: AbortSignal,
  lastId?: number,
): AsyncGenerator<T.BatchEvent> {
  const response = await request(batch(b) + '/events', {
    accept: 'text/event-stream',
    signal,
    lastId,
  })
  if (!response.body) throw Error('SSE')
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = '',
    cursor = lastId ?? -1,
    first = true
  try {
    while (true) {
      const chunk = await reader.read()
      if (chunk.done) break
      buffer += chunk.value
      const frames = buffer.split(/\r?\n\r?\n/)
      buffer = frames.pop()!
      for (const frame of frames) {
        const seq = frame.match(/^id: *(\d+)\s*$/m)
        const event = frame.match(
          /^event: *(snapshot|stage|progress|warning|terminal)\s*$/m,
        )?.[1] as T.BatchEvent['event'] | undefined
        if (!seq || !event) continue
        const seq_id = Number(seq[1])
        // A new stream may reset a purged cursor once. Never rewind midstream.
        if (!Number.isSafeInteger(seq_id) || (seq_id <= cursor && !(first && event === 'snapshot')))
          continue
        const data = JSON.parse(
          frame
            .split(/\r?\n/)
            .filter((line) => line.startsWith('data:'))
            .map((line) => line.slice(5))
            .join('\n'),
        )
        if (data.batch_id !== b) continue
        first = false
        cursor = seq_id
        yield { ...data, event, seq_id }
        if (event === 'terminal' || ['REPORT_READY', 'FAILED', 'CANCELLED'].includes(data.status))
          return
      }
    }
  } finally {
    await reader.cancel()
  }
}

export async function collect<Row>(
  load: (q: T.Paging, signal: AbortSignal) => Promise<T.Page<Row>>,
  signal: AbortSignal,
) {
  const rows: Row[] = []
  for (let page = 1; ; page++) {
    signal.throwIfAborted()
    const result = await load({ page, page_size: 20 }, signal)
    rows.push(...result.items)
    if (!result.items.length || rows.length >= result.total) return rows
  }
}
