import { disclosed } from './routing.ts'
import type {
  Batch,
  BatchDetail,
  Consent,
  Evidence,
  Plan,
  Preview,
  Review,
  ReviewInput,
  Status,
  Verdict,
} from './types.ts'
import { api, ApiError, authSignal } from './api.ts'

export const verdicts: Record<Verdict, [string, string]> = {
  fail_confirmed: ['fail', '确认不通过'],
  needs_human_review: ['review', '待人工复核'],
  insufficient_evidence: ['missing', '证据不足'],
  pass: ['pass', '通过'],
}
export const decisions = {
  confirm_defect: '确认为真缺陷',
  mark_false_positive: '标记误报',
  approve_exception: '批准豁免',
  resolve_unknown_outcome: '核对未知写结果',
}
export const terminal = (status: Status) => ['REPORT_READY', 'CANCELLED', 'FAILED'].includes(status)
export const cancellable = (b: Batch) =>
  !b.cancel_requested &&
  [
    'STATIC_SCANNING',
    'WAITING_PRIVACY',
    'AI_ANALYZING',
    'WAITING_HUMAN',
    'DYNAMIC_TESTING',
    'REPORT_GENERATING',
  ].includes(b.status)
export const canDecide = (b: Batch) => b.status === 'WAITING_PRIVACY' && !b.cancel_requested
export const canEdit = (b: Batch) => b.status === 'WAITING_HUMAN' && !b.cancel_requested
export function canAllow(preview: Preview, b?: Batch) {
  return !!(disclosed(preview, b) && preview.payload?.items.length && preview.payload_digest)
}
export type Choice = { digest: string; decision: Consent['decision']; epoch: number }
export function activeChoice(
  choice: Choice | undefined,
  digest: string | undefined,
  epoch: number,
) {
  return digest && choice?.digest === digest && choice.epoch === epoch ? choice.decision : undefined
}
export function aligned(b: BatchDetail, p: Plan) {
  return (
    b.batch_id === p.batch_id &&
    b.version === p.version &&
    b.plan_revision === p.plan_revision &&
    !!p.plan_digest &&
    b.plan_digest === p.plan_digest &&
    b.readonly_export_eligible === p.readonly_export_eligible
  )
}
export function exportReason(b: BatchDetail, p: Plan, dirty: boolean) {
  if (b.cancel_requested || !['WAITING_HUMAN', 'REPORT_READY'].includes(b.status))
    return '当前阶段不允许导出'
  if (!aligned(b, p)) return '计划信息不一致，请刷新'
  if (dirty) return '请先保存计划'
  if (!p.readonly_export_eligible)
    return p.export_ineligible_reason || b.export_ineligible_reason || '当前计划没有获批的只读用例'
  return ''
}
export function unknownWrites(e: Evidence) {
  return e.attempts_summary.filter(
    (a) =>
      a.is_mutating &&
      a.exec_status === 'UNKNOWN_OUTCOME' &&
      !!a.attempt_id &&
      !e.reviews.some(
        (r) =>
          r.finding_id === e.finding_id &&
          r.decision === 'resolve_unknown_outcome' &&
          r.attempt_id === a.attempt_id,
      ),
  )
}
export function canPromote(b: Batch, e: Evidence, d?: Review['decision']) {
  return (
    b.status === 'REPORT_READY' &&
    b.report_revision > 0 &&
    e.memory_eligible === true &&
    (d === 'approve_exception' || d === 'mark_false_positive')
  )
}
export function reviewBody(
  b: Batch,
  e: Evidence,
  decision: Review['decision'],
  text: string,
  attempt_id: string,
  promote = false,
): ReviewInput | null {
  const reason = text.trim()
  if (!reason) return null
  const ready = b.status === 'REPORT_READY' && b.report_revision > 0
  if (decision === 'resolve_unknown_outcome') {
    if (!unknownWrites(e).some((a) => a.attempt_id === attempt_id)) return null
    if (b.status === 'FAILED' || b.status === 'CANCELLED')
      return { decision, attempt_id, reason, expected_version: b.version }
    if (ready) return { decision, attempt_id, reason, expected_report_revision: b.report_revision }
  } else if (ready)
    return {
      decision,
      reason,
      expected_report_revision: b.report_revision,
      ...(canPromote(b, e, decision) ? { promote_to_memory: promote } : {}),
    }
  return null
}
export function stepFocus(key: string, index: number, count: number, editing: boolean) {
  if (editing || !count || !['j', 'k'].includes(key)) return null
  return key === 'j'
    ? Math.min(index + 1, count - 1)
    : index < 0
      ? count - 1
      : Math.max(index - 1, 0)
}
export function revisionNumber(input: string, latest: number) {
  const n = Number(input)
  return /^[1-9]\d*$/.test(input) && Number.isSafeInteger(n) && n <= latest ? n : null
}
export function saveFile(blob: Blob, name: string) {
  authSignal.throwIfAborted()
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  a.click()
  URL.revokeObjectURL(a.href)
}
export async function readReport(b: Batch, signal: AbortSignal) {
  const r = await api.report(b.batch_id, signal)
  if (r.batch_id !== b.batch_id || r.report_revision !== b.report_revision)
    throw new ApiError(409, { code: 'BATCH_VERSION_CONFLICT', message: '报告修订与批次不一致。' })
  return r
}
