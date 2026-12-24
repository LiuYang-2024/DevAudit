import test from 'node:test'
import assert from 'node:assert/strict'
import { api, ApiError, Intent } from '../src/api.ts'
import { submitGate } from '../src/recovery.ts'
import type { Batch, Resume } from '../src/types.ts'

test('同意图重试复用键，改体、换资源或主动开启新意图换键', () => {
  const k = new Intent()
  const a = k.for('POST', '/p', { a: 1, b: 2 })
  assert.equal(a, k.for('POST', '/p', { b: 2, a: 1 }))
  const b = k.for('POST', '/p', { a: 2 })
  assert.notEqual(a, b)
  const c = k.for('POST', '/q', { a: 2 })
  assert.notEqual(c, b)
  k.reset()
  assert.notEqual(c, k.for('POST', '/q', { a: 2 }))
})
test('K 操作写头、同源 Cookie、无体启动、预检失败复用、成功刷新', async (t) => {
  const keys: string[] = []
  t.mock.method(globalThis, 'fetch', async (url: string, options: RequestInit) => {
    assert.equal(url, '/api/v1/projects/p/batches')
    assert.equal(options.credentials, 'same-origin')
    assert.equal(options.body, undefined)
    const headers = new Headers(options.headers)
    assert.ok(!headers.has('Authorization'))
    keys.push(headers.get('Idempotency-Key')!)
    return keys.length === 1
      ? Response.json({ code: 'STATE_CONFLICT', message: 'busy' }, { status: 409 })
      : Response.json({})
  })
  const k = new Intent()
  await assert.rejects(api.start('p', k), ApiError)
  await api.start('p', k)
  await api.start('p', k)
  assert.ok(keys[0])
  assert.equal(keys[0], keys[1])
  assert.notEqual(keys[1], keys[2])
})
test('OP-05 三种来源独立；OP-07 新增、原绑定与批次作用域分离', async (t) => {
  const bodies: unknown[] = []
  t.mock.method(globalThis, 'fetch', async (_: string, init: RequestInit) => {
    bodies.push(JSON.parse(String(init.body)))
    return Response.json({})
  })
  await api.probeOpenapi('p')
  await api.probeOpenapi('p', 'declared_openapi')
  await api.probeOpenapi('p', 'runtime_openapi')
  await api.secret({ scope: 'ai', value: 'sample' })
  await api.secret({ scope: 'ai', ai_profile_id: 'm1', value: 'sample' })
  await api.secret({ scope: 'target', batch_id: 'b', role: 'admin', value: 'sample' })
  assert.deepEqual(bodies, [
    { source: 'auto' },
    { source: 'declared_openapi' },
    { source: 'runtime_openapi' },
    { scope: 'ai', value: 'sample' },
    { scope: 'ai', ai_profile_id: 'm1', value: 'sample' },
    { scope: 'target', batch_id: 'b', role: 'admin', value: 'sample' },
  ])
})
const batch: Batch = {
  project_id: 'p',
  batch_id: 'b',
  version: 2,
  version_ref: 'v1',
  mode: 'whitebox',
  environment: 'dev',
  target_base_url: 'http://localhost',
  status: 'WAITING_HUMAN',
  execution_scope: null,
  cancel_requested: false,
  plan_revision: 1,
  plan_digest: 'digest',
  report_revision: 0,
  contract_consistency: 'unverifiable',
  build_consistency: 'unverifiable',
  error_code: null,
  counts: { pass: 0, fail_confirmed: 0, needs_human_review: 0, insufficient_evidence: 0 },
}
const run: Resume = {
  expected_version: 2,
  action: 'run_dynamic',
  expected_plan_revision: 1,
  plan_digest: 'digest',
}
test('D3 补角色后核对 18/24，原键只续提一次，不循环', async (t) => {
  const keys: string[] = [],
    paths: string[] = []
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    paths.push(url)
    if (url.endsWith('/resume')) {
      keys.push(new Headers(init.headers).get('Idempotency-Key')!)
      return Response.json(
        { code: 'SECRET_REAUTH_REQUIRED', message: 'missing', scope: 'target', roles: ['admin'] },
        { status: 409 },
      )
    }
    return Response.json(batch)
  })
  await assert.rejects(
    submitGate(
      batch,
      run,
      new Intent(),
      async (binding) => {
        assert.deepEqual(binding, { scope: 'target', batch_id: 'b', roles: ['admin'] })
        return true
      },
      new AbortController().signal,
    ),
    ApiError,
  )
  assert.deepEqual(
    paths.map((p) => p.split('/').pop()),
    ['resume', 'b', 'test-cases', 'resume'],
  )
  assert.equal(keys[0], keys[1])
})
test('D3 补密后目标或取消状态变化不再提交', async (t) => {
  let calls = 0
  t.mock.method(globalThis, 'fetch', async () =>
    ++calls === 1
      ? Response.json(
          { code: 'SECRET_REAUTH_REQUIRED', message: 'missing', scope: 'target', roles: ['r'] },
          { status: 409 },
        )
      : Response.json({ ...batch, cancel_requested: true }),
  )
  await assert.rejects(
    submitGate(batch, run, new Intent(), async () => true, new AbortController().signal),
    ApiError,
  )
  assert.equal(calls, 2)
})
test('OP-19 按批次过滤与去重并核对 Last-Event-ID', async (t) => {
  t.mock.method(globalThis, 'fetch', async (_: string, init: RequestInit) => {
    assert.equal(new Headers(init.headers).get('Last-Event-ID'), '3')
    return new Response(
      [
        ['x', 4],
        ['b', 3],
        ['b', 4],
        ['b', 4],
        ['b', 5],
      ]
        .map(
          ([b, n]) =>
            'id: ' +
            n +
            '\r\nevent: stage\r\ndata: ' +
            JSON.stringify({ batch_id: b, status: 'WAITING_HUMAN' }) +
            '\r\n\r\n',
        )
        .join(''),
    )
  })
  const ids: number[] = []
  for await (const item of api.events('b', new AbortController().signal, 3)) ids.push(item.seq_id)
  assert.deepEqual(ids, [4, 5])
})
test('OP-29 拒绝错误报告快照', async (t) => {
  t.mock.method(
    globalThis,
    'fetch',
    async () => new Response('report', { headers: { 'X-Report-Revision': '2' } }),
  )
  await assert.rejects(api.downloadReport('b', 'md', 1), ApiError)
  assert.equal((await api.downloadReport('b', 'md')).revision, 2)
})
test('OP-17 缺模型凭证时仅使用明确绑定，摘要变化拒绝续提', async (t) => {
  let submitted = 0
  const waiting = { ...batch, status: 'WAITING_PRIVACY' as const }
  t.mock.method(globalThis, 'fetch', async (url: string) => {
    if (url.endsWith('/privacy-consent')) {
      submitted++
      return Response.json(
        { code: 'SECRET_REAUTH_REQUIRED', message: 'missing', scope: 'ai' },
        { status: 409 },
      )
    }
    if (url.includes('/privacy-preview')) return Response.json({ payload_digest: 'changed' })
    return Response.json(waiting)
  })
  await assert.rejects(
    submitGate(
      waiting,
      { decision: 'allow_once', expected_version: 2, payload_digest: 'before' },
      new Intent(),
      async (binding) => {
        assert.deepEqual(binding, { scope: 'ai', ai_profile_id: 'm1' })
        return true
      },
      new AbortController().signal,
      'm1',
    ),
    (e: ApiError) => e.problem.code === 'PAYLOAD_DIGEST_MISMATCH',
  )
  assert.equal(submitted, 1)
})
test('OP-23 两类复核使用不同版本字段，OP-24 导出资格平铺', async (t) => {
  const bodies: object[] = []
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    if (url.endsWith('/test-cases'))
      return Response.json({
        batch_id: 'b1',
        version: 4,
        plan_revision: 2,
        plan_digest: 'd',
        cases: [],
        readonly_export_eligible: false,
        export_ineligible_reason: '未批准',
      })
    assert.ok(new Headers(init.headers).has('Idempotency-Key'))
    bodies.push(JSON.parse(String(init.body)))
    return Response.json({})
  })
  await api.review(
    'f1',
    { decision: 'approve_exception', reason: 'demo', expected_report_revision: 2 },
    new Intent(),
  )
  await api.review(
    'f2',
    { decision: 'resolve_unknown_outcome', attempt_id: 'a', reason: 'checked', expected_version: 4 },
    new Intent(),
  )
  assert.deepEqual(bodies, [
    { decision: 'approve_exception', reason: 'demo', expected_report_revision: 2 },
    { decision: 'resolve_unknown_outcome', attempt_id: 'a', reason: 'checked', expected_version: 4 },
  ])
  const plan = await api.plan('b1')
  assert.equal(plan.version, 4)
  assert.equal(plan.readonly_export_eligible, false)
  assert.equal(plan.export_ineligible_reason, '未批准')
})
test('401 终止同会话在途和后续请求', async (t) => {
  let calls = 0
  t.mock.method(globalThis, 'fetch', async (_: string, opts: RequestInit) => {
    calls++
    if (calls === 1)
      return new Promise((_, reject) =>
        opts.signal?.addEventListener('abort', () => reject(opts.signal?.reason)),
      )
    return Response.json({ code: 'LOCAL_AUTH_REQUIRED', message: '登录' }, { status: 401 })
  })
  const pending = api.projects()
  await assert.rejects(api.profiles(), ApiError)
  await assert.rejects(pending, ApiError)
  await assert.rejects(api.start('p', new Intent()), ApiError)
  assert.equal(calls, 2)
})
