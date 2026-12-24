import test from 'node:test'
import assert from 'node:assert/strict'
import { api, ApiError, Intent } from '../src/api.ts'
import { submitGate } from '../src/recovery.ts'
import { observe } from '../src/progress.ts'
import {
  activeChoice,
  aligned,
  canAllow,
  canDecide,
  canEdit,
  cancellable,
  exportReason,
  readReport,
  reviewBody,
  revisionNumber,
  stepFocus,
  unknownWrites,
} from '../src/batchState.ts'
import {
  initialDraft,
  paramState,
  planInput,
  prohibited,
  resumeBody,
  selectReadonly,
} from '../src/planState.ts'
import type { BatchDetail, Case, Evidence, Plan, Status } from '../src/types.ts'

const batch: BatchDetail = {
  project_id: 'p',
  batch_id: 'b',
  mode: 'whitebox',
  version_ref: 'v1',
  environment: 'dev',
  target_base_url: 'http://localhost',
  version: 6,
  plan_revision: 1,
  plan_digest: 'digest',
  report_revision: 0,
  cancel_requested: false,
  status: 'WAITING_HUMAN',
  execution_scope: null,
  error_code: null,
  readonly_export_eligible: true,
  contract_consistency: 'verified_match',
  build_consistency: 'user_declared_only',
  counts: { pass: 0, fail_confirmed: 0, needs_human_review: 0, insufficient_evidence: 0 },
}
const ready: BatchDetail = { ...batch, status: 'REPORT_READY', report_revision: 2 }
const privacy: BatchDetail = { ...batch, status: 'WAITING_PRIVACY' }
const consent = { expected_version: 6, payload_digest: 'digest', decision: 'allow_once' as const }
const item: Case = {
  case_id: 'c1',
  role: 'reader',
  path: '/items',
  method: 'GET',
  is_mutating: false,
  selected: true,
  path_params: {},
  param_state: 'not_applicable',
  request_template: {},
  original_expected: { expected_statuses: [200] },
  custom_expected: null,
  override_reason: null,
  overridden_at: null,
  overridden_by: null,
  linked_req_version: 'v1',
  overrides_requirement_expectation: false,
  yaml_raw: 'method: GET',
}
const write: Case = { ...item, case_id: 'c2', method: 'POST', is_mutating: true, selected: false }
const plan: Plan = {
  batch_id: 'b',
  version: 6,
  plan_revision: 1,
  plan_digest: 'digest',
  readonly_export_eligible: true,
  cases: [item, write],
}
const attempt = {
  attempt_id: 'a',
  case_id: 'c2',
  attempt_no: 1,
  role: 'admin',
  is_mutating: true,
  exec_status: 'UNKNOWN_OUTCOME' as const,
  actual_status: null,
  duration_ms: null,
  error_code: null,
}
const evidence: Evidence = {
  finding_id: 'f',
  checkpoint_id: 'cp',
  req_id: null,
  title: 't',
  category: 'unverified',
  severity: 'High',
  is_blocking: false,
  verdict: 'needs_human_review',
  evidence_source: 'dynamic_httpx',
  evidence_scope: '写操作',
  location_ref: null,
  path_valid: true,
  symbol_aligned: null,
  evidence_support: 'unverified_semantic',
  evidence_verified: false,
  next_action: 'check',
  requirement: null,
  diff: null,
  code_location: null,
  exchange: null,
  attempts_summary: [attempt],
  reviews: [],
}
test('P4 六个活动阶段可取消，其他阶段与已申请批次拒绝', () => {
  for (const status of [
    'STATIC_SCANNING',
    'WAITING_PRIVACY',
    'AI_ANALYZING',
    'WAITING_HUMAN',
    'DYNAMIC_TESTING',
    'REPORT_GENERATING',
  ] as Status[])
    assert.ok(cancellable({ ...batch, status }))
  for (const status of ['DRAFT', 'READY', 'CANCELLED', 'FAILED', 'REPORT_READY'] as Status[])
    assert.ok(!cancellable({ ...batch, status }))
  assert.ok(!cancellable({ ...batch, cancel_requested: true }))
})
test('OP-20 取消标记立即锁定 D2、P5 保存、导出与两条核准路径', async (t) => {
  const b = { ...batch, cancel_requested: true }
  const pending = { ...privacy, cancel_requested: true }
  const fetch = t.mock.method(globalThis, 'fetch', () => {
    throw Error('unexpected')
  })
  assert.ok(!canDecide(pending) && !canEdit(b))
  assert.throws(() => planInput(b, plan, initialDraft(b, plan), true))
  assert.ok(exportReason(b, plan, false))
  for (const staticOnly of [true, false]) assert.equal(resumeBody(b, plan, staticOnly, true), null)
  await assert.rejects(
    submitGate(pending, consent, new Intent(), async () => true, new AbortController().signal),
    ApiError,
  )
  await assert.rejects(
    submitGate(
      b,
      { expected_version: 6, action: 'static_only_report' },
      new Intent(),
      async () => true,
      new AbortController().signal,
    ),
    ApiError,
  )
  assert.equal(fetch.mock.callCount(), 0)
})
test('OP-19 断流先回读，续接游标去重，终态不再连接', async (t) => {
  const calls: string[] = [],
    events: number[] = []
  let streams = 0
  t.mock.method(globalThis, 'fetch', async (_: string, init: RequestInit) => {
    const cursor = new Headers(init.headers).get('Last-Event-ID')
    calls.push('stream ' + cursor)
    const frame = (n: number, status = 'WAITING_HUMAN') =>
      'id: ' +
      n +
      '\nevent: ' +
      (n === 5 ? 'terminal' : 'progress') +
      '\ndata: ' +
      JSON.stringify({ batch_id: 'b', status, version: 6, message: 'status' }) +
      '\n\n'
    assert.ok(++streams <= 2)
    return new Response(cursor ? frame(4) + frame(5, 'REPORT_READY') : frame(4))
  })
  const c = new AbortController()
  await observe(
    batch,
    c.signal,
    async () => {
      calls.push('read')
      return streams === 1 ? batch : ready
    },
    (event) => {
      if (event) events.push(event.seq_id)
    },
    async () => {
      if (streams > 1) c.abort()
    },
  )
  assert.deepEqual(calls, ['stream null', 'read', 'stream 4', 'read'])
  assert.deepEqual(events, [4, 5])
})
test('OP-19 清理游标后首次快照可重置，重复快照不回退', async (t) => {
  const frame = (id: number, event: string) =>
    'id: ' +
    id +
    '\nevent: ' +
    event +
    '\ndata: ' +
    JSON.stringify({ batch_id: 'b', status: 'WAITING_PRIVACY', version: 6, message: 'status' }) +
    '\n\n'
  t.mock.method(
    globalThis,
    'fetch',
    async () =>
      new Response(
        frame(1, 'snapshot') +
          frame(2, 'progress') +
          frame(1, 'snapshot') +
          frame(2, 'progress') +
          frame(3, 'progress'),
      ),
  )
  const ids: number[] = []
  for await (const event of api.events('b', new AbortController().signal, 9)) ids.push(event.seq_id)
  assert.deepEqual(ids, [1, 2, 3])
})
test('P4 本地 J/K 在输入时停用，列表边界不越页', () => {
  assert.equal(stepFocus('j', 0, 2, true), null)
  assert.equal(stepFocus('j', -1, 2, false), 0)
  assert.equal(stepFocus('k', -1, 2, false), 1)
  assert.equal(stepFocus('k', 0, 2, false), 0)
  assert.equal(stepFocus('j', 0, 0, false), null)
})
test('D1 四类决定带报告修订，理由去空白，未知写需尝试 ID', () => {
  for (const d of ['confirm_defect', 'mark_false_positive', 'approve_exception'] as const)
    assert.deepEqual(reviewBody(ready, evidence, d, ' checked ', 'a'), {
      expected_report_revision: 2,
      decision: d,
      reason: 'checked',
    })
  assert.equal(reviewBody(ready, evidence, 'approve_exception', '  ', ''), null)
  assert.equal(reviewBody(ready, evidence, 'resolve_unknown_outcome', 'ok', ''), null)
  assert.deepEqual(reviewBody(ready, evidence, 'resolve_unknown_outcome', 'ok', 'a'), {
    expected_report_revision: 2,
    attempt_id: 'a',
    decision: 'resolve_unknown_outcome',
    reason: 'ok',
  })
})
test('D1 失败或取消仅可线下核对未处理的关联未知写，不改变终态', () => {
  for (const status of ['FAILED', 'CANCELLED'] as const) {
    const b = { ...batch, status, cancel_requested: true }
    assert.equal(reviewBody(b, evidence, 'confirm_defect', 'ok', 'a'), null)
    assert.equal(reviewBody(b, evidence, 'resolve_unknown_outcome', 'ok', 'other'), null)
    assert.deepEqual(reviewBody(b, evidence, 'resolve_unknown_outcome', ' ok ', 'a'), {
      expected_version: 6,
      decision: 'resolve_unknown_outcome',
      attempt_id: 'a',
      reason: 'ok',
    })
  }
  assert.equal(reviewBody(batch, evidence, 'resolve_unknown_outcome', 'ok', 'a'), null)
  assert.deepEqual(
    unknownWrites({
      ...evidence,
      attempts_summary: [
        { ...attempt, is_mutating: false },
        { ...attempt, attempt_id: undefined },
        { ...attempt, exec_status: 'PASSED' },
      ],
    }),
    [],
  )
  assert.deepEqual(
    unknownWrites({
      ...evidence,
      reviews: [
        {
          decision: 'resolve_unknown_outcome',
          attempt_id: 'a',
          finding_id: 'f',
          report_revision: null,
          reason: 'ok',
          reviewer: 'r',
          created_at: 'now',
        },
      ],
    }),
    [],
  )
})
test('D2 摘要、批次刷新使旧决定失效，空正文不能外发', () => {
  const choice = { decision: 'allow_once' as const, digest: 'x', epoch: 1 }
  assert.equal(activeChoice(choice, 'x', 1), 'allow_once')
  assert.equal(activeChoice(choice, 'y', 1), undefined)
  assert.equal(activeChoice(choice, 'x', 2), undefined)
  assert.equal(
    canAllow({
      payload_digest: 'x',
      receivers: [{ host: 'test', model: 'model' }],
      categories: [],
      fragments: 0,
      filtered: 0,
      payload: null,
    }),
    false,
  )
})
test('D2 全量下载仅请求 OP-16，不写授权', async (t) => {
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    assert.equal(init.method, 'GET')
    assert.equal(url, '/api/v1/batches/b/privacy-preview?include_payload=true&download=true')
    return Response.json({ ok: true })
  })
  assert.equal(await (await api.downloadPreview('b')).text(), '{"ok":true}')
})
test('D3 模型从 OP-18 或 OP-17 缺密响应定位，原键原体只续一次', async (t) => {
  for (const fromBatch of [true, false]) {
    const original = fromBatch ? { ...privacy, ai_profile_id: 'm1' } : privacy
    const keys: string[] = [],
      bodies: unknown[] = []
    const mock = t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
      if (url.endsWith('/privacy-consent')) {
        keys.push(new Headers(init.headers).get('Idempotency-Key')!)
        bodies.push(JSON.parse(String(init.body)))
        return keys.length === 1
          ? Response.json(
              {
                code: 'SECRET_REAUTH_REQUIRED',
                message: 'missing',
                scope: 'ai',
                ai_profile_id: fromBatch ? undefined : 'm1',
              },
              { status: 409 },
            )
          : Response.json({ ...original, status: 'AI_ANALYZING' })
      }
      if (url.includes('privacy-preview')) return Response.json({ payload_digest: 'digest' })
      return Response.json(original)
    })
    const result = await submitGate(
      original,
      consent,
      new Intent(),
      async (binding) => {
        assert.deepEqual(binding, { scope: 'ai', ai_profile_id: 'm1' })
        return true
      },
      new AbortController().signal,
    )
    assert.equal(result?.status, 'AI_ANALYZING')
    assert.ok(keys[0])
    assert.equal(keys[0], keys[1])
    assert.deepEqual(bodies, [consent, consent])
    mock.mock.restore()
  }
})
test('D3 绑定缺失、冲突或回退均不补模型、不重发', async (t) => {
  const refill = t.mock.fn(async () => true)
  const fetch = t.mock.method(globalThis, 'fetch', async () =>
    Response.json(
      { code: 'SECRET_REAUTH_REQUIRED', scope: 'ai', ai_profile_id: 'other' },
      { status: 409 },
    ),
  )
  for (const id of ['m1', null])
    await assert.rejects(
      submitGate(
        { ...privacy, ai_profile_id: id },
        consent,
        new Intent(),
        refill,
        new AbortController().signal,
      ),
      ApiError,
    )
  await assert.rejects(
    submitGate(
      privacy,
      { ...consent, decision: 'fallback_deterministic' },
      new Intent(),
      refill,
      new AbortController().signal,
    ),
    ApiError,
  )
  assert.equal(fetch.mock.callCount(), 3)
  assert.equal(refill.mock.callCount(), 0)
})
test('P5 两处批次、版本、修订、摘要、导出资格任一不符均禁导出', () => {
  assert.ok(aligned(batch, plan))
  for (const change of [
    { batch_id: 'other' },
    { version: 7 },
    { plan_revision: 2 },
    { plan_digest: 'changed' },
    { readonly_export_eligible: false },
  ]) {
    const p = { ...plan, ...change }
    assert.ok(!aligned(batch, p))
    assert.ok(exportReason(batch, p, false))
  }
  assert.ok(exportReason(batch, plan, true))
  assert.equal(exportReason(ready, plan, false), '')
  assert.equal(
    exportReason(
      { ...batch, readonly_export_eligible: false },
      { ...plan, readonly_export_eligible: false, export_ineligible_reason: 'reason' },
      false,
    ),
    'reason',
  )
})
test('P5 写默认不选，全选只读不提升写权限，生产禁写', () => {
  const p = {
    ...plan,
    cases: [
      { ...item, selected: false },
      { ...write, selected: true },
    ],
  }
  const drafts = initialDraft(batch, p)
  assert.deepEqual(
    drafts.map((d) => d.selected),
    [false, false],
  )
  assert.deepEqual(
    selectReadonly(batch, p.cases, drafts, true).map((d) => d.selected),
    [true, false],
  )
  const prod = { ...batch, environment: 'prod' as const }
  assert.ok(prohibited(prod, write))
  assert.equal(resumeBody(prod, p, false, true), null)
  assert.equal(resumeBody(ready, p, true, true), null)
})
test('P5 无参、缺参、未核验和服务端已核验四态区分', () => {
  const c = { ...item, path: '/items/{id}', param_state: 'missing' as const }
  const draft = initialDraft(batch, plan)[0]
  assert.equal(paramState(item, draft), 'not_applicable')
  assert.equal(paramState(c, draft), 'missing')
  assert.throws(() => planInput(batch, { ...plan, cases: [c] }, [draft], false), /路径参数/)
  const filled = { ...draft, params: { id: '1' } }
  assert.equal(paramState(c, filled), 'provided_unverified')
  assert.equal(
    paramState({ ...c, path_params: { id: '1' }, param_state: 'verified_precondition' }, filled),
    'verified_precondition',
  )
})
test('OP-25 只提交全量可编辑字段、显式批准与非空覆盖理由', () => {
  const drafts = initialDraft(batch, plan)
  drafts[0].expected = '{"expected_statuses":[403],"body_contains":["denied"]}'
  drafts[0].reason = '  '
  assert.throws(() => planInput(batch, plan, drafts, true), /原因/)
  drafts[0].reason = ' revised '
  assert.deepEqual(planInput(batch, plan, drafts, true), {
    expected_plan_revision: 1,
    confirm_readonly_export: true,
    cases: [
      {
        case_id: 'c1',
        selected: true,
        path_params: {},
        custom_expected: { expected_statuses: [403], body_contains: ['denied'] },
        override_reason: 'revised',
      },
      {
        case_id: 'c2',
        selected: false,
        path_params: {},
        custom_expected: null,
        override_reason: null,
      },
    ],
  })
  drafts[0].expected = '{"expected_statuses":[0,0]}'
  assert.throws(() => planInput(batch, plan, drafts, false), /JSON/)
  assert.throws(() => planInput(batch, plan, drafts.slice(1), true))
})
test('OP-26 动态写需二次确认，静态只传 action 与版本', () => {
  const p = { ...plan, cases: [item, { ...write, selected: true }] }
  assert.equal(resumeBody(batch, p, false, false), null)
  assert.deepEqual(resumeBody(batch, p, false, true), {
    expected_version: 6,
    action: 'run_dynamic',
    plan_digest: 'digest',
    expected_plan_revision: 1,
    confirm_mutating: true,
  })
  assert.deepEqual(resumeBody(batch, p, true, false), {
    expected_version: 6,
    action: 'static_only_report',
  })
})
test('P5 双标签修改摘要，D3 回读后拒绝沿用旧批准', async (t) => {
  let submissions = 0
  t.mock.method(globalThis, 'fetch', async (url: string) => {
    if (url.endsWith('/resume')) {
      submissions++
      return Response.json(
        { code: 'SECRET_REAUTH_REQUIRED', scope: 'target', roles: ['admin', 'admin'] },
        { status: 409 },
      )
    }
    if (url.endsWith('/test-cases')) return Response.json({ ...plan, plan_digest: 'modified' })
    return Response.json(batch)
  })
  await assert.rejects(
    submitGate(
      batch,
      resumeBody(batch, plan, false, false)!,
      new Intent(),
      async (binding) => {
        assert.deepEqual(binding, { scope: 'target', batch_id: 'b', roles: ['admin'] })
        return true
      },
      new AbortController().signal,
    ),
    (e: ApiError) => e.problem.code === 'PLAN_MODIFIED',
  )
  assert.equal(submissions, 1)
})
test('P5 旧计划与旧修订冲突只发一次，不自动打开 D3', async (t) => {
  const refill = t.mock.fn(async () => true)
  const mock = t.mock.method(globalThis, 'fetch', async () =>
    Response.json({ code: 'PLAN_MODIFIED', message: 'changed' }, { status: 409 }),
  )
  await assert.rejects(
    submitGate(
      batch,
      resumeBody(batch, plan, false, false)!,
      new Intent(),
      refill,
      new AbortController().signal,
    ),
    (e: ApiError) => e.problem.code === 'PLAN_MODIFIED',
  )
  assert.equal(mock.mock.callCount(), 1)
  assert.equal(refill.mock.callCount(), 0)
})
test('OP-27 只读取批准套件，不带执行或批准请求体', async (t) => {
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    assert.equal(url, '/api/v1/batches/b/test-cases/export')
    assert.equal(init.method, 'GET')
    assert.equal(init.body, undefined)
    assert.equal(new Headers(init.headers).get('Accept'), 'application/zip')
    return new Response('zip')
  })
  assert.equal(await (await api.downloadCases('b')).text(), 'zip')
})
test('P6 OP-28 拒绝不同批次或过期报告', async (t) => {
  const mock = t.mock.method(globalThis, 'fetch', async () =>
    Response.json({ batch_id: 'wrong', report_revision: 2 }),
  )
  await assert.rejects(readReport(ready, new AbortController().signal), ApiError)
  mock.mock.restore()
  t.mock.method(globalThis, 'fetch', async () => Response.json({ batch_id: 'b', report_revision: 3 }))
  await assert.rejects(readReport(ready, new AbortController().signal), ApiError)
})
test('P6 当前和历史修订严格匹配附件头，缺失、错版与非整数停存', async (t) => {
  assert.equal(revisionNumber('2', 2), 2)
  for (const v of ['', '3', '1.0', '-1', '0', 'NaN']) assert.equal(revisionNumber(v, 2), null)
  for (const format of ['md', 'html'] as const) {
    for (const header of ['', '2', '1.0', '1']) {
      const mock = t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
        assert.equal(url, '/api/v1/batches/b/report/export?format=' + format + '&report_revision=1')
        assert.equal(
          new Headers(init.headers).get('Accept'),
          format === 'md' ? 'text/markdown' : 'text/html',
        )
        return new Response('r1', { headers: header ? { 'X-Report-Revision': header } : {} })
      })
      const pending = api.downloadReport('b', format, 1)
      if (header === '1') assert.equal(await (await pending).blob.text(), 'r1')
      else await assert.rejects(pending, ApiError)
      mock.mock.restore()
    }
  }
})
