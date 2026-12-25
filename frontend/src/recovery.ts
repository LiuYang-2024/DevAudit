import { disclosed } from './routing.ts'
import { api, ApiError, Intent } from './api.ts'
import type { Batch, Consent, Resume } from './types.ts'
import type { Recovery } from './Secrets.tsx'

// Only recover a rejected preflight. Never resubmit an already approved batch.
// OP-18 and OP-17 may each identify the original model. Never consult OP-03.
export async function submitGate(
  batch: Batch,
  body: Consent | Resume,
  intent: Intent,
  refill: (binding: Recovery) => Promise<boolean>,
  signal: AbortSignal,
  aiProfileId?: string | null,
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
    let bindings: Recovery[]
    if (privacy && body.decision === 'allow_once' && e.problem.scope === 'ai') {
      if (batch.routing || batch.missing_ai_profile_ids?.length) {
        const missing = new Set(batch.missing_ai_profile_ids ?? [])
        if (e.problem.ai_profile_id) missing.add(e.problem.ai_profile_id)
        if (
          !missing.size ||
          [...missing].some(
            (m) => !m || (batch.routing && !Object.values(batch.routing.effective).includes(m)),
          )
        )
          throw conflict()
        bindings = [...missing].map((ai_profile_id) => ({ scope: 'ai', ai_profile_id }))
      } else {
        const ids = [batch.ai_profile_id, e.problem.ai_profile_id, aiProfileId].filter(
          (id) => id !== undefined,
        )
        const model = ids[0]
        if (!model || ids.some((id) => id !== model))
          throw new ApiError(409, {
            code: 'BATCH_VERSION_CONFLICT',
            message: '冻结模型绑定缺失或不一致，已停止补填。',
          })
        bindings = [{ scope: 'ai', ai_profile_id: model }]
      }
    } else if (
      !privacy &&
      body.action === 'run_dynamic' &&
      e.problem.scope === 'target' &&
      e.problem.roles?.length
    )
      bindings = [{ scope: 'target', batch_id: id, roles: [...new Set(e.problem.roles)] }]
    else throw e
    for (const binding of bindings) {
      signal.throwIfAborted()
      if (!(await refill(binding))) return null
    }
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
      if (
        latest.missing_ai_profile_ids?.length ||
        latest.routing?.revision !== batch.routing?.revision ||
        (!batch.routing &&
          !batch.missing_ai_profile_ids?.length &&
          bindings[0].scope === 'ai' &&
          latest.ai_profile_id !== undefined &&
          latest.ai_profile_id !== bindings[0].ai_profile_id)
      )
        throw conflict()
      const preview = await api.preview(id, { include_payload: true, page: 1 }, signal)
      if (
        preview.payload_digest !== body.payload_digest ||
        (batch.routing && !disclosed(preview, latest))
      )
        throw new ApiError(409, { code: 'PAYLOAD_DIGEST_MISMATCH', message: '预览已变化。' })
    } else if (body.action === 'run_dynamic') {
      const plan = await api.plan(id, signal)
      if (
        !!plan.fuzz?.enabled !== !!body.confirm_fuzz ||
        !!plan.e2e?.enabled !== !!body.confirm_e2e ||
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
