import { api, ApiError, Intent } from './api.ts'
import type { Batch, Consent, Resume } from './types.ts'
import type { Recovery } from './Secrets.tsx'

// Only recover a rejected preflight. Never resubmit an already approved batch.
// The caller supplies the frozen model binding, never the project's current one.
export async function submitGate(
  batch: Batch,
  body: Consent | Resume,
  intent: Intent,
  refill: (binding: Recovery) => Promise<boolean>,
  signal: AbortSignal,
  aiProfileId?: string,
) {
  const id = batch.batch_id
  const privacy = 'decision' in body
  const submit = () => (privacy ? api.consent(id, body, intent) : api.resume(id, body, intent))
  const conflict = () =>
    new ApiError(409, { code: 'BATCH_VERSION_CONFLICT', message: '批次已变化，请重新核对。' })
  const state = privacy ? 'WAITING_PRIVACY' : 'WAITING_HUMAN'
  if (batch.status !== state || batch.cancel_requested || batch.version !== body.expected_version)
    throw conflict()
  signal.throwIfAborted()
  try {
    return await submit()
  } catch (e) {
    if (!(e instanceof ApiError) || e.status !== 409 || e.problem.code !== 'SECRET_REAUTH_REQUIRED')
      throw e
    signal.throwIfAborted()
    let binding: Recovery
    if (privacy && body.decision === 'allow_once' && e.problem.scope === 'ai' && aiProfileId)
      binding = { scope: 'ai', ai_profile_id: aiProfileId }
    else if (
      !privacy &&
      body.action === 'run_dynamic' &&
      e.problem.scope === 'target' &&
      e.problem.roles?.length
    )
      binding = { scope: 'target', batch_id: id, roles: [...new Set(e.problem.roles)] }
    else throw e
    if (!(await refill(binding))) return null
    signal.throwIfAborted()
    const latest = await api.batch(id, signal)
    if (
      latest.status !== state ||
      latest.cancel_requested ||
      latest.version !== body.expected_version ||
      latest.batch_id !== id ||
      latest.project_id !== batch.project_id ||
      latest.version_ref !== batch.version_ref ||
      latest.mode !== batch.mode ||
      latest.environment !== batch.environment ||
      latest.target_base_url !== batch.target_base_url
    )
      throw conflict()
    if (privacy) {
      const preview = await api.preview(id, { include_payload: true, page: 1 }, signal)
      if (preview.payload_digest !== body.payload_digest)
        throw new ApiError(409, { code: 'PAYLOAD_DIGEST_MISMATCH', message: '预览已变化。' })
    } else if (body.action === 'run_dynamic') {
      const plan = await api.plan(id, signal)
      if (
        plan.batch_id !== id ||
        plan.version !== latest.version ||
        plan.plan_revision !== body.expected_plan_revision ||
        plan.plan_digest !== body.plan_digest ||
        latest.plan_revision !== plan.plan_revision ||
        latest.plan_digest !== plan.plan_digest
      )
        throw new ApiError(409, { code: 'PLAN_MODIFIED', message: '计划已变化。' })
    }
    signal.throwIfAborted()
    return submit()
  }
}
