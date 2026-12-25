import { loopback, readonlyMethods } from './domain.ts'
import type { Batch, Case, CaseEdit, Expected, Plan, PlanInput, Resume } from './types.ts'
import { canEdit } from './batchState.ts'

export interface Draft {
  selected: boolean
  params: Record<string, string>
  expected: string | null
  reason: string
}
export const writes = (c: Case) => c.is_mutating || !readonlyMethods.includes(c.method)
export function prohibited(b: Batch, c: Case) {
  if (b.mode === 'static_only') return '纯静态批次禁止动态请求'
  if (b.environment === 'prod' && writes(c)) return '生产环境只允许只读请求'
  return ''
}
export function initialDraft(b: Batch, plan: Plan): Draft[] {
  return plan.cases.map((c) => ({
    selected:
      c.selected && !(canEdit(b) && (prohibited(b, c) || (writes(c) && plan.plan_revision === 1))),
    params: c.path_params,
    expected: c.custom_expected ? JSON.stringify(c.custom_expected, null, 2) : null,
    reason: c.override_reason ?? '',
  }))
}
export function selectReadonly(b: Batch, cases: Case[], draft: Draft[], checked: boolean) {
  return draft.map((d, i) =>
    writes(cases[i]) || prohibited(b, cases[i]) ? d : { ...d, selected: checked },
  )
}
export function paramNames(c: Case) {
  return [
    ...new Set([
      ...Object.keys(c.path_params),
      ...Array.from(c.path.matchAll(/\{([^{}:]+)(?::[^{}]+)?\}/g), (m) => m[1]),
    ]),
  ]
}
export function paramState(c: Case, d: Draft): Case['param_state'] {
  const names = paramNames(c)
  if (!names.length) return c.param_state
  if (names.some((name) => !Object.hasOwn(d.params, name) || !d.params[name].trim()))
    return 'missing'
  if (names.every((name) => c.path_params[name] === d.params[name])) return c.param_state
  return 'provided_unverified'
}
const nonempty = (x: unknown) => typeof x === 'string' && !!x.trim()
function parseExpected(text: string): Expected | null {
  try {
    const v = JSON.parse(text)
    const statuses = v.expected_statuses
    if (
      !Array.isArray(statuses) ||
      !statuses.length ||
      !statuses.every((n) => Number.isInteger(n) && n >= 100 && n <= 599) ||
      new Set(statuses).size !== statuses.length
    )
      return null
    for (const [k, val] of Object.entries(v)) {
      switch (k) {
        case 'expected_statuses':
          break
        case 'content_type':
          if (!nonempty(val)) return null
          break
        case 'body_contains':
        case 'body_not_contains':
          if (!Array.isArray(val) || !val.every(nonempty)) return null
          break
        case 'json_path':
          if (
            !val ||
            typeof val !== 'object' ||
            Array.isArray(val) ||
            Object.entries(val).some(
              ([path, value]) => !path.trim() || (value !== null && typeof value === 'object'),
            )
          )
            return null
          break
        default:
          return null
      }
    }
    return v
  } catch {
    return null
  }
}
export function fuzzScope(b: Batch, p: Plan, draft: Pick<Draft, 'selected'>[] = p.cases) {
  const f = p.fuzz
  const reason =
    b.mode === 'static_only'
      ? '纯静态批次不可用'
      : b.environment !== 'local' || !loopback(b.target_base_url ?? '')
        ? '仅内置隔离靶场或 local 回环目标可用'
        : !f?.available
          ? f?.reason || '服务未开放只读边界检测'
          : !Number.isSafeInteger(f.max_requests) || f.max_requests < 1 || f.max_requests > 20
            ? '额外请求预算须为 1 至 20 次'
            : ''
  const rows = p.cases.map((c, i) => ({
    item: c,
    reason: writes(c) ? '排除写操作或非只读方法' : !draft[i]?.selected ? '未勾选' : reason,
  }))
  const ids = rows.filter((r) => !r.reason).map((r) => r.item.case_id)
  return {
    rows,
    ids,
    reason: reason || (!ids.length ? '没有已选的 GET / HEAD / OPTIONS 只读请求' : ''),
  }
}
export function validFuzz(b: Batch, p: Plan) {
  if (!p.fuzz?.enabled) return true
  const scope = fuzzScope(b, p)
  const ids = p.fuzz.case_ids
  return (
    !scope.reason &&
    ids.length > 0 &&
    ids.every((id) => scope.ids.includes(id)) &&
    new Set(ids).size === ids.length
  )
}
export function e2eScope(b: Batch, p: Plan) {
  const e = p.e2e
  if (!e) {
    return {
      available: false,
      targetUrl: null as string | null,
      probes: [] as NonNullable<Plan['e2e']>['probes'],
      reason: '本批未配置前端 E2E 探测',
    }
  }
  const reason =
    b.mode === 'static_only'
      ? '纯静态批次不可用'
      : !e.available
        ? e.reason || '未检测到 playwright 或 Chromium 内核，已自动跳过 E2E。'
        : !e.probes.length
          ? '本批未配置前端 E2E 探测'
          : ''
  return {
    available: e.available && b.mode !== 'static_only',
    targetUrl: e.target_url ?? b.target_base_url,
    probes: e.probes,
    reason,
  }
}
export function validE2E(b: Batch, p: Plan) {
  if (!p.e2e?.enabled) return true
  const scope = e2eScope(b, p)
  if (scope.reason) return false
  const selected = p.e2e.probes.filter((pr) => pr.selected)
  if (!selected.length) return false
  if (selected.some((pr) => pr.is_mutating)) return false
  if (b.environment === 'prod' && selected.some((pr) => pr.kind === 'login_check')) return false
  return true
}
export function planInput(
  b: Batch,
  p: Plan,
  drafts: Draft[],
  confirm: boolean,
  fuzzEnabled = false,
  e2eEnabled = false,
  e2eProbeIds?: string[],
): PlanInput {
  if (fuzzEnabled && fuzzScope(b, p, drafts).reason) throw Error(fuzzScope(b, p, drafts).reason)
  let cleanE2EIds: string[] | undefined
  if (p.e2e) {
    const scope = e2eScope(b, p)
    const ids =
      e2eProbeIds ?? p.e2e.probes.filter((pr) => pr.selected).map((pr) => pr.probe_id)
    if (e2eEnabled) {
      if (scope.reason) throw Error(scope.reason)
      if (!ids.length) throw Error('启用 E2E 探测请至少勾选 1 个探针。')
      if (new Set(ids).size !== ids.length) throw Error('E2E 探针列表存在重复项。')
      for (const pid of ids) {
        const probe = p.e2e.probes.find((pr) => pr.probe_id === pid)
        if (!probe) throw Error('存在未知的 E2E 探针：' + pid)
        if (probe.is_mutating) throw Error('E2E 探测禁止包含写探针：' + pid)
        if (b.environment === 'prod' && probe.kind === 'login_check')
          throw Error('生产环境禁止勾选受控登录主流程探针。')
      }
      cleanE2EIds = ids
    } else {
      cleanE2EIds = []
    }
  }
  if (
    !canEdit(b) ||
    p.batch_id !== b.batch_id ||
    p.version !== b.version ||
    p.plan_revision !== b.plan_revision ||
    p.plan_digest !== b.plan_digest ||
    drafts.length !== p.cases.length ||
    new Set(p.cases.map((c) => c.case_id)).size !== p.cases.length
  )
    throw Error('计划已变化或用例重复，请刷新。')
  const cases = p.cases.map((c, i): CaseEdit => {
    const d = drafts[i]
    if (d.selected && prohibited(b, c)) throw Error(prohibited(b, c))
    const custom_expected = d.expected === null ? null : parseExpected(d.expected)
    if (d.expected !== null && !custom_expected)
      throw new FieldError(i, 'custom', '请检查预期 JSON，状态码须为 100 至 599 的非重复整数列表。')
    if (custom_expected && !d.reason.trim()) throw new FieldError(i, 'reason', '请填写修改原因。')
    if (d.selected && paramState(c, d) === 'missing')
      throw new FieldError(i, 'param', '请补齐路径参数或取消选择。')
    return {
      case_id: c.case_id,
      selected: d.selected,
      path_params: Object.fromEntries(Object.entries(d.params).filter(([, value]) => value.trim())),
      custom_expected,
      override_reason: custom_expected ? d.reason.trim() : null,
    }
  })
  return {
    ...(p.fuzz ? { fuzz_enabled: fuzzEnabled } : {}),
    ...(p.e2e ? { e2e_enabled: e2eEnabled, e2e_probe_ids: cleanE2EIds ?? [] } : {}),
    expected_plan_revision: p.plan_revision,
    cases,
    confirm_readonly_export: confirm,
  }
}
export class FieldError extends Error {
  index: number
  field: string
  constructor(index: number, field: string, message: string) {
    super(message)
    this.index = index
    this.field = field
  }
}
export function resumeBody(
  b: Batch,
  p: Plan,
  staticOnly: boolean,
  confirmed: boolean,
  confirmFuzz = false,
  confirmE2E = false,
): Resume | null {
  if (!canEdit(b)) return null
  if (staticOnly) return { action: 'static_only_report', expected_version: b.version }
  const selected = p.cases.filter((c) => c.selected)
  const mutating = selected.some(writes)
  if (
    confirmFuzz !== !!p.fuzz?.enabled ||
    confirmE2E !== !!p.e2e?.enabled ||
    !validFuzz(b, p) ||
    !validE2E(b, p) ||
    !b.target_base_url ||
    p.batch_id !== b.batch_id ||
    p.version !== b.version ||
    p.plan_revision !== b.plan_revision ||
    p.plan_digest !== b.plan_digest ||
    (!selected.length && !p.e2e?.enabled) ||
    selected.some((c) => prohibited(b, c) || c.param_state === 'missing') ||
    (mutating && !confirmed)
  )
    return null
  return {
    action: 'run_dynamic',
    expected_version: b.version,
    expected_plan_revision: p.plan_revision,
    plan_digest: p.plan_digest,
    ...(p.fuzz ? { confirm_fuzz: confirmFuzz } : {}),
    ...(p.e2e ? { confirm_e2e: confirmE2E } : {}),
    confirm_mutating: mutating && confirmed,
  }
}
