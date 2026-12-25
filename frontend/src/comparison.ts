import type { Change, Report, Side, Kind, Comparison } from './types.ts'
import { api, ApiError } from './api.ts'
import { readReport } from './batchState.ts'

export const changes: Record<Kind, string> = {
  new_issue: '新增问题',
  fixed_verified: '已修复（新批次验证通过）',
  regressed: '回归失败',
  evidence_upgraded: '证据补齐',
  untested_in_target: '本次未测',
}
export const kinds = Object.keys(changes) as Kind[]
export function consistent(change: Change, target: Report) {
  if (change.kind !== 'fixed_verified') return true
  return (
    target.execution_scope === 'dynamic' &&
    change.attempt_ids.length > 0 &&
    change.attempt_ids.every((id) =>
      target.case_attempts_summary.some((a) => a.attempt_id === id && a.exec_status === 'PASSED'),
    )
  )
}
function mismatch() {
  return new ApiError(409, {
    code: 'BATCH_VERSION_CONFLICT',
    message: '对比报告已变化，请核对双方当前版本。',
  })
}
async function summary(project: string, side: Side, signal: AbortSignal) {
  const b = await api.batch(side.batch_id, signal)
  if (
    b.project_id !== project ||
    b.status !== 'REPORT_READY' ||
    b.batch_id !== side.batch_id ||
    b.report_revision !== side.report_revision
  )
    throw mismatch()
  const report = await readReport(b, signal)
  return { report, batch: b }
}
export function revisions(data: Comparison) {
  return { base_revision: data.base.report_revision, target_revision: data.target.report_revision }
}
export async function comparePage(
  project: string,
  base: string,
  target: string,
  page: number,
  signal: AbortSignal,
  kind?: Kind,
  previous?: Comparison,
) {
  const pair = previous ? revisions(previous) : {}
  const data = await api.compare(
    project,
    { base_batch_id: base, target_batch_id: target, page, page_size: 20, kind, ...pair },
    signal,
  )
  if (
    data.base.batch_id !== base ||
    data.target.batch_id !== target ||
    (previous &&
      (previous.base.report_revision !== data.base.report_revision ||
        previous.target.report_revision !== data.target.report_revision))
  )
    throw mismatch()
  return data
}
export async function compareReports(
  project: string,
  base: string,
  target: string,
  signal: AbortSignal,
) {
  const data = await comparePage(project, base, target, 1, signal)
  const [left, right] = await Promise.all([
    summary(project, data.base, signal),
    summary(project, data.target, signal),
  ])
  return { left, right, data }
}
export type Pair = Awaited<ReturnType<typeof compareReports>>
