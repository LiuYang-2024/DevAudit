import { test } from 'node:test'
import assert from 'node:assert/strict'
import { api, ApiError, Intent } from '../src/api.ts'
import {
  agentInput,
  approved,
  capabilities,
  compatible,
  conflicts,
  profileBody,
  profileForm,
  requiresSecret,
  serialize,
  validate,
} from '../src/domain.ts'
import { canAllow } from '../src/batchState.ts'
import { submitGate } from '../src/recovery.ts'
import { emptyRoutes, nodes } from '../src/routing.ts'
import { fuzzScope, initialDraft, planInput, resumeBody } from '../src/planState.ts'
import { comparePage, consistent, kinds } from '../src/comparison.ts'
import { canCompare, cohort, displayMetric, runApplicable, runInput, runScope } from '../src/evaluation.ts'
import { SearchIndex, shortcut, index } from '../src/search.ts'
import type {
  Agent,
  Batch,
  Case,
  Change,
  Comparison,
  Config,
  Finding,
  Page,
  Plan,
  Preview,
  Profile,
  ProjectRow,
  Report,
  Routing,
  Run,
} from '../src/types.ts'

const cli: Profile = {
  id: 'm',
  label: 'local',
  provider_mode: 'local_cli_agent',
  allowlist_id: 'gemini',
  model_name: 'demo',
  is_default: true,
  secret_mask: null,
  capability_tags: [],
  last_check_at: null,
  last_check_status: null,
}
const entry: Agent = {
  label: 'local',
  availability: 'available',
  allowlist_id: 'gemini',
  provider_mode: 'local_cli_agent',
  models: ['demo'],
}
const config: Config = {
  name: 'demo',
  version_ref: 'v',
  mode: 'static_only',
  source_dir: './src',
  manual_api_doc_path: './手册/api.md',
  ai_profile_id: 'm',
  ai_provider_mode: 'local_cli_agent',
}
const routes = { ...emptyRoutes, alignment: 'm', test_gen: 'm2' }
const routing: Routing = {
  revision: 1,
  routes,
  effective: routes,
  active_nodes: ['alignment', 'test_gen'],
}
const batch = {
  batch_id: 'b',
  project_id: 'p',
  status: 'WAITING_HUMAN',
  environment: 'local',
  target_base_url: 'http://127.0.0.1:8888',
  version: 1,
  plan_revision: 1,
  plan_digest: 'digest',
  mode: 'whitebox',
  routing,
} as Batch
const preview: Preview = {
  receivers: [
    { host: 'cli:gemini', model: 'demo', nodes: ['alignment'], ai_profile_id: 'm' },
    { host: 'local', model: 'demo2', nodes: ['test_gen'], ai_profile_id: 'm2' },
  ],
  categories: [],
  filtered: 0,
  fragments: 1,
  payload_digest: 'digest',
  payload: { items: [{}], page: 1, page_size: 20, total: 1 },
}

test('P2 原样保存手工文档别名和 Agent 绑定，显式 null 清空，拒绝越界路径', () => {
  assert.equal(serialize(config).manual_api_doc_path, './手册/api.md')
  assert.equal(serialize(config).ai_profile_id, 'm')
  assert.equal(serialize({ ...config, manual_api_doc_path: null }).manual_api_doc_path, null)
  assert.ok(
    validate({ ...config, manual_api_doc_path: '../secret' }, [], [cli]).some(
      (e) => e.field === 'manual_api_doc_path',
    ),
  )
  assert.ok(capabilities(config, false, false).can.some((v) => v.includes('MD')))
  assert.ok(
    capabilities({ ...config, source_dir: null }, false, false).gaps.some((v) =>
      v.includes('等待'),
    ),
  )
})
test('OP-12 显式只读检测，目录须可用且匹配模式、ID 和模型', async (t) => {
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    assert.equal(url, '/api/v1/ai-profiles/detect-local')
    assert.equal(init.method, 'GET')
    assert.equal(init.body, undefined)
    return Response.json({ items: [entry], warnings: [] })
  })
  assert.ok(approved(cli, (await api.detectLocal()).items[0]))
  assert.ok(!approved({ ...cli, model_name: 'other' }, entry))
  assert.ok(!approved(cli, { ...entry, availability: 'blocked' }))
  assert.ok(!approved({ ...cli, allowlist_id: 'bad command' }, entry))
  assert.ok(!approved(cli, { ...entry, provider_mode: 'http_mcp_agent' }))
})
test('Agent 严格离线拒绝两种模式，切换纯规则清理失效分支', () => {
  for (const provider_mode of ['local_cli_agent', 'http_mcp_agent'] as const) {
    const m = { ...cli, provider_mode, base_url: 'http://localhost', declared_strict_local: true }
    assert.ok(!compatible(m, true))
    assert.ok(
      conflicts({ ...config, ai_provider_mode: provider_mode, strict_offline: true }, m).some(
        (i) => i.field === 'ai_profile_id',
      ),
    )
    assert.equal(serialize({ ...config, ai_provider_mode: 'disabled' }).ai_profile_id, null)
  }
})
test('防 RCE 仅序列化 Agent 白名单字段，CLI 禁凭证，HTTP 仅目录要求时授权', () => {
  const unsafe = {
    ...profileForm(cli),
    base_url: 'http://host',
    preset_type: 'custom' as const,
    command: 'arbitrary',
    args: ['x'],
    secret_ref: 'ref',
    declared_strict_local: true,
  }
  assert.deepEqual(JSON.parse(JSON.stringify(profileBody(unsafe))), {
    provider_mode: 'local_cli_agent',
    allowlist_id: 'gemini',
    model_name: 'demo',
    label: 'local',
    is_default: true,
  })
  assert.ok(!requiresSecret({ ...entry, requires_secret: true }))
  assert.ok(requiresSecret({ ...entry, provider_mode: 'http_mcp_agent', requires_secret: true }))
  assert.ok(!requiresSecret({ ...entry, provider_mode: 'http_mcp_agent' }))
  const http = { ...entry, provider_mode: 'http_mcp_agent' as const }
  const input = { ...unsafe, provider_mode: http.provider_mode }
  assert.equal(agentInput(input, http).secret_ref, undefined)
  assert.equal(agentInput(input, { ...http, requires_secret: true }).secret_ref, 'ref')
  assert.throws(() => agentInput(input, { ...http, models: [] }))
  assert.throws(() => agentInput(input, { ...http, allowlist_id: 'other' }))
  assert.deepEqual(profileBody({ ...profileForm(cli), label: 'new' }, cli), { label: 'new' })
})
test('MD-03 OP-12 透出 requires_secret 与脱敏 base_url，需鉴权 http_mcp_agent 可闭环保存 201', async (t) => {
  const mcpAuth: Agent = {
    allowlist_id: 'mcp_auth',
    provider_mode: 'http_mcp_agent',
    label: 'Auth MCP',
    availability: 'available',
    models: ['mcp-v1'],
    requires_secret: true,
    base_url: 'http://127.0.0.1:18769/v1/proposals',
  }
  const cliPreset: Agent = {
    ...entry,
    requires_secret: false,
    base_url: null,
  }
  const requests: { url: string; method?: string; body?: unknown }[] = []
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    requests.push({
      url,
      method: init.method,
      body: init.body ? JSON.parse(String(init.body)) : undefined,
    })
    if (url === '/api/v1/ai-profiles/detect-local') {
      return Response.json({ items: [cliPreset, mcpAuth], warnings: [] })
    }
    if (url === '/api/v1/secrets/session') {
      return Response.json({ secret_ref: 'session:mcp-key', secret_mask: '***' })
    }
    if (url === '/api/v1/ai-profiles') {
      return Response.json(
        {
          id: 'p-mcp',
          label: 'Auth MCP',
          provider_mode: 'http_mcp_agent',
          allowlist_id: 'mcp_auth',
          base_url: 'http://127.0.0.1:18769/v1/proposals',
          model_name: 'mcp-v1',
          secret_mask: '***',
          last_check_status: null,
          last_check_at: null,
          capability_tags: [],
        },
        { status: 201 },
      )
    }
    throw new Error('unexpected url: ' + url)
  })
  const detected = await api.detectLocal()
  const detectedCli = detected.items[0]
  const detectedMcp = detected.items[1]
  assert.equal(requiresSecret(detectedCli), false)
  assert.equal(detectedCli.base_url, null)
  assert.equal(requiresSecret(detectedMcp), true)
  assert.equal(detectedMcp.base_url, 'http://127.0.0.1:18769/v1/proposals')

  const secret = await api.secret({ scope: 'ai', value: 'sk-mcp-test' })
  const payload = agentInput(
    {
      label: 'Auth MCP',
      provider_mode: 'http_mcp_agent',
      allowlist_id: 'mcp_auth',
      model_name: 'mcp-v1',
      secret_ref: secret.secret_ref,
      base_url: 'http://evil.invalid',
    },
    detectedMcp,
  )
  assert.equal(payload.secret_ref, 'session:mcp-key')
  assert.equal('base_url' in payload, false)
  const created = await api.createProfile(payload, new Intent())
  assert.equal(created.id, 'p-mcp')
  assert.equal(created.secret_mask, '***')
  assert.deepEqual(requests[2].body, {
    label: 'Auth MCP',
    provider_mode: 'http_mcp_agent',
    allowlist_id: 'mcp_auth',
    model_name: 'mcp-v1',
    secret_ref: 'session:mcp-key',
  })
})
test('OP-14 四键独立继承，版本冲突不自动覆盖', async (t) => {
  const mock = t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    assert.equal(url, '/api/v1/ai-routing')
    assert.equal(init.method, 'PUT')
    const data = JSON.parse(String(init.body))
    assert.deepEqual(Object.keys(data.routes), nodes)
    assert.equal(data.expected_revision, 1)
    assert.equal(data.routes.alignment, null)
    assert.equal(data.routes.test_gen, 'm2')
    return Response.json({ code: 'STATE_CONFLICT', message: 'stale' }, { status: 409 })
  })
  await assert.rejects(
    api.saveRouting({
      project_id: 'p',
      expected_revision: 1,
      routes: { ...routes, alignment: null },
    }),
    ApiError,
  )
  assert.equal(mock.mock.callCount(), 1)
})
test('D2 缺任一接收方、节点、绑定或正文均不能放行', () => {
  assert.ok(canAllow(preview, batch))
  for (const receivers of [
    preview.receivers.slice(1),
    [{ host: 'x', model: 'y' }],
    preview.receivers.map((r) => ({ ...r, ai_profile_id: 'wrong' })),
  ])
    assert.ok(!canAllow({ ...preview, receivers }, batch))
  assert.ok(!canAllow({ ...preview, payload: null }, batch))
})
test('D3 对缺失模型逐个按冻结绑定补填，重读批次和预览只续一次', async (t) => {
  const b = { ...batch, status: 'WAITING_PRIVACY' as const, missing_ai_profile_ids: ['m', 'm2'] }
  const ids: string[] = []
  let submits = 0
  t.mock.method(globalThis, 'fetch', async (url: string) => {
    if (url.endsWith('/privacy-consent') && ++submits === 1)
      return Response.json(
        { code: 'SECRET_REAUTH_REQUIRED', scope: 'ai', ai_profile_id: 'm2' },
        { status: 409 },
      )
    if (url.includes('privacy-preview')) return Response.json(preview)
    return Response.json({ ...b, missing_ai_profile_ids: [] })
  })
  await submitGate(
    b,
    { decision: 'allow_once', expected_version: 1, payload_digest: 'digest' },
    new Intent(),
    async (binding) => {
      if (binding.scope === 'ai') ids.push(binding.ai_profile_id)
      return true
    },
    new AbortController().signal,
  )
  assert.deepEqual(ids, ['m', 'm2'])
  assert.equal(submits, 2)
})
const cases = (['GET', 'HEAD', 'OPTIONS', 'POST', 'PUT', 'PATCH', 'DELETE', 'GET'] as const).map(
  (method, i) =>
    ({
      case_id: 'c' + i,
      method,
      is_mutating: i === 7,
      path: '/items',
      selected: true,
      path_params: {},
      param_state: 'not_applicable',
      custom_expected: null,
      override_reason: null,
    }) as Case,
)
const plan: Plan = {
  batch_id: 'b',
  version: 1,
  plan_revision: 1,
  plan_digest: 'digest',
  readonly_export_eligible: true,
  cases,
  fuzz: {
    available: true,
    enabled: false,
    max_requests: 20,
    reason: null,
    case_ids: [],
    sample_digest: null,
  },
}
test('OP-25 只读交集排除写请求，开关默认关，选择和硬预算限制', () => {
  const draft = initialDraft(batch, plan)
  assert.deepEqual(fuzzScope(batch, plan).ids, ['c0', 'c1', 'c2'])
  assert.equal(planInput(batch, plan, draft, false).fuzz_enabled, false)
  assert.equal(planInput(batch, plan, draft, false, true).fuzz_enabled, true)
  assert.equal(planInput(batch, plan, draft, false, true).cases.length, 8)
  for (const b of [
    { ...batch, mode: 'static_only' as const },
    { ...batch, environment: 'dev' as const },
    { ...batch, target_base_url: 'http://server' },
  ])
    assert.throws(() => planInput(b, plan, draft, false, true))
  assert.throws(() =>
    planInput(batch, { ...plan, fuzz: { ...plan.fuzz!, max_requests: 21 } }, draft, false, true),
  )
  assert.throws(() =>
    planInput(
      batch,
      plan,
      draft.map((d) => ({ ...d, selected: false })),
      false,
      true,
    ),
  )
})
test('OP-26 写确认和边界确认独立，服务端范围含写时拒绝，静态不带开关', () => {
  const p = {
    ...plan,
    fuzz: { ...plan.fuzz!, enabled: true, case_ids: ['c0'], sample_digest: 'hash' },
  }
  assert.equal(resumeBody(batch, p, false, true, false), null)
  assert.equal(resumeBody(batch, p, false, false, true), null)
  assert.deepEqual(resumeBody(batch, p, false, true, true), {
    action: 'run_dynamic',
    plan_digest: 'digest',
    expected_version: 1,
    expected_plan_revision: 1,
    confirm_mutating: true,
    confirm_fuzz: true,
  })
  assert.equal(
    resumeBody(batch, { ...p, fuzz: { ...p.fuzz, case_ids: ['c3'] } }, false, true, true),
    null,
  )
  assert.deepEqual(resumeBody(batch, p, true, true, true), {
    action: 'static_only_report',
    expected_version: 1,
  })
})
test('OP-34 同项目列表，OP-30 成对修订锁定续页，409 停止', async (t) => {
  const previous = {
    base: { batch_id: 'base', report_revision: 2 },
    target: { batch_id: 'target', report_revision: 4 },
  } as Comparison
  t.mock.method(globalThis, 'fetch', async (url: string) => {
    if (url.includes('/batches?')) {
      assert.equal(url, '/api/v1/projects/p/batches?page=1')
      return Response.json({ items: [] })
    }
    const u = new URL(url, 'http://localhost')
    assert.equal(u.pathname, '/api/v1/projects/p/compare')
    assert.deepEqual(Object.fromEntries(u.searchParams), {
      base_batch_id: 'base',
      target_batch_id: 'target',
      base_revision: '2',
      target_revision: '4',
      page: '2',
      page_size: '20',
      kind: 'untested_in_target',
    })
    return Response.json({ code: 'BATCH_VERSION_CONFLICT', message: 'stale' }, { status: 409 })
  })
  await api.batches('p', { page: 1 })
  assert.throws(() => api.compare('p', { base_batch_id: 'base', target_batch_id: 'base' }))
  await assert.rejects(
    comparePage(
      'p',
      'base',
      'target',
      2,
      new AbortController().signal,
      'untested_in_target',
      previous,
    ),
    (e: ApiError) => e.status === 409,
  )
})
test('OP-30 五类独立，未测和自定义通过不可标已修复', () => {
  assert.equal(new Set(kinds).size, 5)
  const change = { kind: 'fixed_verified', attempt_ids: ['a'] } as Change
  const report = {
    execution_scope: 'dynamic',
    case_attempts_summary: [{ attempt_id: 'a', exec_status: 'PASSED' }],
  } as Report
  assert.ok(consistent(change, report))
  assert.ok(!consistent(change, { ...report, execution_scope: 'static_only' }))
  assert.ok(!consistent(change, { ...report, case_attempts_summary: [] }))
  report.case_attempts_summary[0].exec_status = 'PASSED_CUSTOM'
  assert.ok(!consistent(change, report))
})
test('OP-32 四档模型与离线限制，202 关联批次，幂等头', async (t) => {
  assert.equal(runInput('E1', false, 'm', [cli]), null)
  assert.equal(runInput('E1b', true, 'm', [cli]), null)
  assert.equal(runInput('E1b', false, '', [cli])?.ai_profile_id, undefined)
  assert.ok(
    runInput('E1', true, 'm', [
      {
        ...cli,
        provider_mode: 'byom_api',
        base_url: 'http://localhost',
        declared_strict_local: true,
      },
    ]),
  )
  for (const m of ['E0-static', 'E0'] as const)
    assert.equal(runInput(m, false, 'm', [cli])?.ai_profile_id, undefined)
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    assert.equal(url, '/api/v1/eval/runs')
    assert.ok(new Headers(init.headers).get('Idempotency-Key'))
    assert.deepEqual(JSON.parse(String(init.body)), {
      experiment: 'E1b',
      suite: 'demo-report-app',
      strict_offline: false,
      ai_profile_id: 'm',
    })
    return Response.json({ run_id: 'r', batch_id: 'b', status: 'WAITING_PRIVACY' }, { status: 202 })
  })
  assert.equal(
    (await api.startRun(runInput('E1b', false, 'm', [cli])!, new Intent())).batch_id,
    'b',
  )
})
test('OP-33 未返回、零分母和真实零值区分，共同集不回退全量，四档共存支持共同集消融对照', () => {
  const common = ['CP-01', 'CP-02', 'CP-03', 'CP-06', 'CP-07', 'CP-08a', 'CP-08b']
  const makeRun = (
    experiment: Run['experiment'],
    overrides: Partial<Run> = {},
  ): Run =>
    ({
      run_id: 'run-' + experiment,
      batch_id: 'b-' + experiment,
      status: 'REPORT_READY',
      suite: 'demo-report-app',
      experiment,
      created_at: '2026-12-25T00:00:00Z',
      comparable: true,
      reason:
        experiment === 'E0-static' || experiment === 'E1b'
          ? '跨档位仅按 7 项共同集对照'
          : null,
      security_pass: experiment === 'E0-static' ? null : true,
      experiment_snapshot_json: {
        dataset_version: experiment === 'E1b' ? 'v-with-md' : 'v-base',
        scoring_version: '1',
        rule_version: 's2.1',
        scope: experiment === 'E0-static' ? 'static_only' : 'dynamic',
        applicable: experiment === 'E1b' ? [...common, 'CP-04', 'CP-09'] : common,
      },
      metrics: { fpr: null, fnr: 0 },
      breakdown: { fpr: { numerator: 0, denominator: 0 }, fnr: { numerator: 0, denominator: 3 } },
      common_metrics: { fnr: 0.25, breakdown: { fnr: { numerator: 1, denominator: 4 } } },
      ...overrides,
    }) as Run
  const e0s = makeRun('E0-static')
  const e0 = makeRun('E0')
  const e1 = makeRun('E1')
  const e1b = makeRun('E1b')

  assert.equal(displayMetric(e0, 'fpr'), '不适用 · 0 / 0')
  assert.equal(displayMetric(e0, 'fnr'), '0.00% · 0 / 3')
  assert.equal(displayMetric(e0, 'fnr', true), '25.00% · 1 / 4')
  assert.equal(displayMetric(e0, 'fpr', true), '暂无数据')
  assert.equal(displayMetric({ ...e0, metrics: null }, 'fnr'), '暂无数据')

  // 兼容读取后端 scope / applicable 以及 fallback execution_scope / applicable_checkpoints
  assert.equal(runScope(e0s), 'static_only')
  assert.equal(runScope(e1b), 'dynamic')
  assert.equal(runApplicable(e1b)?.length, 9)
  assert.equal(
    runScope({
      ...e0,
      experiment_snapshot_json: { execution_scope: 'dynamic', applicable_checkpoints: common },
    }),
    'dynamic',
  )
  assert.equal(
    runApplicable({
      ...e0,
      experiment_snapshot_json: { execution_scope: 'dynamic', applicable_checkpoints: common },
    })?.length,
    7,
  )

  // E0、E1、E1b 在 dataset_version 与 applicable 不同时仍共享共同集消融队列，且 E0-static 可并存
  assert.equal(cohort(e0), cohort(e1))
  assert.equal(cohort(e1), cohort(e1b))
  const picks: Partial<Record<Run['experiment'], Run>> = {}
  for (const run of [e0s, e0, e1, e1b]) {
    assert.equal(canCompare(picks, run), true)
    picks[run.experiment] = run
  }
  assert.deepEqual(Object.keys(picks).sort(), ['E0', 'E0-static', 'E1', 'E1b'])

  // 不同套件、不同评分版本、不可比或无共同集指标仍禁用
  assert.equal(canCompare(picks, { ...e1, suite: 'other-suite' }), false)
  assert.equal(
    canCompare(picks, {
      ...e1,
      experiment_snapshot_json: { ...e1.experiment_snapshot_json, scoring_version: '2' },
    }),
    false,
  )
  assert.equal(cohort({ ...e0, comparable: false }), null)
  assert.equal(cohort({ ...e0, common_metrics: null }), null)
  assert.equal(canCompare(picks, { ...e0, comparable: false }), false)
})
test('D4 当前工作区已加载项目、批次、需求、接口路径和文件可即时跳转，失效移除', () => {
  const store = new SearchIndex()
  const page = {
    items: [
      {
        finding_id: 'f',
        title: 'wrong',
        req_id: 'REQ-5',
        path: '/items',
        location_ref: 'docs/api.md',
      } as Finding,
    ],
    page: 2,
  } as Page<Finding>
  store.findings('b', page)
  assert.equal(store.match('REQ').length, 0)
  store.projects([{ project_id: 'p', name: 'Project' } as ProjectRow])
  store.batch(batch)
  store.findings('b', page)
  assert.equal(store.match('project')[0].href, '#/projects/p/settings')
  assert.equal(
    store.match('req-5 /items api.md')[0].href,
    '#/projects/p/batches/b/workbench/findings/f/2',
  )
  assert.equal(store.match('设置')[0].href, '#/models')
  store.remove('batches', 'b')
  assert.equal(store.match('req').length, 0)
  store.clear()
  assert.equal(store.match('Project').length, 0)
})
test('D4 Cmd/Ctrl K 避开输入、组合和已处理快捷键', () => {
  const e = {
    ctrlKey: true,
    metaKey: false,
    altKey: false,
    shiftKey: false,
    isComposing: false,
    key: 'K',
    defaultPrevented: false,
  }
  assert.ok(shortcut(e, false))
  assert.ok(shortcut({ ...e, ctrlKey: false, metaKey: true }, false))
  assert.ok(!shortcut(e, true))
  assert.ok(!shortcut({ ...e, isComposing: true }, false))
  assert.ok(!shortcut({ ...e, defaultPrevented: true }, false))
})
test('OP-33 可按 run_id 定向回查，无写操作', async (t) => {
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    assert.equal(url, '/api/v1/eval/runs?page=2&page_size=20&experiment=E1b&run_id=r')
    assert.equal(init.method, 'GET')
    return Response.json({ items: [], page: 2, page_size: 20, total: 0 })
  })
  assert.equal(
    (await api.runs({ page: 2, page_size: 20, experiment: 'E1b', run_id: 'r' })).total,
    0,
  )
})
test('D4 失权立即清空并拒绝旧响应回填', async (t) => {
  index.batch(batch)
  t.mock.method(globalThis, 'fetch', async () => new Response('', { status: 403 }))
  await assert.rejects(api.batch('b'), ApiError)
  index.batch(batch)
  assert.equal(index.match('').length, 0)
})
