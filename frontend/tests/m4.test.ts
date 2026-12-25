import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import ts from 'typescript'
import { api, ApiError, authSignal, explain, Intent } from '../src/api.ts'
import { reviewBody } from '../src/batchState.ts'
import { serialize } from '../src/domain.ts'
import {
  bindLogin,
  defaultLogin,
  canExchange,
  invalidateTarget,
  loginError,
  policyIssues,
} from '../src/exchange.ts'
import type { Batch, Config, Evidence } from '../src/types.ts'
import { mountComponent, collectText, findNode, bundleComponent, flush } from './reactHarness.ts'

const config: Config = {
  name: 'demo',
  mode: 'blackbox',
  environment: 'dev',
  base_url: 'http://localhost:8000',
  openapi_ref: 'api.json',
  version_ref: 'v',
}
const batch = {
  batch_id: 'b',
  project_id: 'p',
  mode: 'blackbox',
  status: 'REPORT_READY',
  report_revision: 2,
} as Batch
const finding = {
  finding_id: 'f',
  checkpoint_id: 'cp',
  memory_eligible: true,
  verdict: 'fail_confirmed',
  role: 'reader',
  attempts_summary: [],
  reviews: [],
  code_location: 'hidden.ts:42',
  category: 'impl_defect',
  title: '测试发现',
} as unknown as Evidence
const report = {
  ...batch,
  observation_boundary: '仅基于契约与运行态观测',
  entries: [finding],
  delivery_recommendation: 'CONDITIONAL',
  delivery_reasons: [],
  memory_hits: [
    {
      finding_id: 'f',
      memory_rule_id: 'mr1',
      applied_memory_decision: 'approve_exception',
      effective: false,
    },
  ],
  counts: {},
  by_status: {},
  case_attempts_summary: [],
  untested: [],
  exceptions: [],
}
const context = {
  batch,
  epoch: 1,
  locked: false,
  setSubmitting: () => {},
  refresh: async () => batch,
}
const page = (items: unknown[]) => ({ page: 1, page_size: 20, total: items.length, items })
type Component = (props: Record<string, unknown>) => React.ReactNode
async function mount(file: string, name: string, props: Record<string, unknown>) {
  const mod = await bundleComponent<Record<string, Component>>(file + '.tsx')
  const app = mountComponent(mod[name], props)
  await flush()
  const control = (type: string, text: string) => {
    const el = findNode(app.tree, (n) => n.type === type && collectText(n).includes(text))
    assert.ok(el, 'Missing ' + type + ' ' + text)
    return el.props
  }
  const click = (text: string) => {
    const props = control('button', text)
    assert.ok(!props.disabled, 'Disabled ' + text)
    ;(props.onClick as () => void)()
  }
  const field = (id: string) => {
    const el = findNode(app.tree, (n) => n.props.id === id)
    assert.ok(el, id)
    return el.props
  }
  const change = (props: Record<string, unknown>, value: string | boolean) => {
    ;(props.onChange as (e: unknown) => void)({
      target: { value, checked: value, valueAsNumber: Number(value) },
    })
  }
  return { app, click, field, change, control, text: () => collectText(app.tree) }
}
function mockDom() {
  Object.assign(globalThis, {
    document: {
      addEventListener() {},
      removeEventListener() {},
      activeElement: null,
      getElementById: () => null,
    },
    HTMLElement: class {},
    requestAnimationFrame: (fn: () => void) => fn(),
    window: { addEventListener() {}, removeEventListener() {} },
  })
}
test('M4 OP-36/37/38 分页、资源、意图及上游错误隔离', async (t) => {
  const calls: { url: string; init: RequestInit }[] = []
  let status = 200
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    calls.push({ url, init })
    return Response.json(
      status === 200 ? {} : { code: 'LOGIN_EXCHANGE_FAILED', message: 'unsafe upstream' },
      { status },
    )
  })
  await api.memoryRules('p', { page: 2, page_size: 20 })
  assert.equal(calls[0].url, '/api/v1/projects/p/memory-rules?page=2&page_size=20')
  await api.updateMemoryRule('p', 'mr', { action: 'disable', expected_version: 3 }, new Intent())
  assert.equal(calls[1].url, '/api/v1/projects/p/memory-rules/mr')
  assert.deepEqual(JSON.parse(String(calls[1].init.body)), {
    action: 'disable',
    expected_version: 3,
  })
  for (status of [502, 504]) {
    await assert.rejects(
      api.loginExchange(
        'p',
        { role: 'reader', login_ref: 'session:tmp', login_exchange: defaultLogin },
        new Intent(),
      ),
      (e: ApiError) => {
        assert.equal(
          e.problem.code,
          status === 502 ? 'LOGIN_EXCHANGE_FAILED' : 'LOGIN_EXCHANGE_TIMEOUT',
        )
        assert.doesNotMatch(explain(e), /unsafe|session:tmp/)
        return true
      },
    )
    assert.equal(authSignal.aborted, false)
  }
  for (const { url, init } of calls.slice(1)) {
    assert.ok((init.headers as Headers).get('Idempotency-Key'))
    assert.equal(init.method, 'POST')
    assert.equal(init.cache, 'no-store')
    assert.doesNotMatch(url, /session:tmp/)
  }
})
test('M4 P2 声明约束、同源目标与角色凭证失效', () => {
  assert.equal(canExchange(config, config), true)
  for (const bad of [
    { environment: 'prod' },
    { mode: 'static_only' },
    { base_url: 'https://example.invalid' },
    { base_url: '' },
  ] as Partial<Config>[]) {
    const c = { ...config, ...bad }
    assert.equal(canExchange(c, c), false)
  }
  for (const endpoint_path of ['//evil', '/a//b', '/a?b', '/a%20b', '/a.b', '/a#x'])
    assert.ok(loginError({ ...defaultLogin, endpoint_path }))
  assert.ok(loginError({ ...defaultLogin, body_template: { account_field: 'a', pass_field: 'a' } }))
  const row = bindLogin(
    'reader',
    { ...defaultLogin, inject_as: 'header', inject_name: 'X-Key' },
    'session:target',
  )
  assert.equal(row.type, 'api_key_header')
  assert.equal(row.header_name, 'X-Key')
  const bearer = bindLogin(row.role, { ...row.login_exchange!, inject_as: 'bearer' })
  assert.equal(bearer.header_name, undefined)
  assert.equal(bearer.login_exchange?.inject_name, undefined)
  assert.equal(bearer.secret_ref, '')
  const c = { ...config, auth_profiles: [row] }
  assert.equal(
    invalidateTarget(c, { ...c, base_url: 'http://localhost:9000' }).auth_profiles![0].secret_ref,
    '',
  )
})
test('M4 P2 黑盒边界不截值，模式切换只保留本地策略', () => {
  const c = {
    ...config,
    blackbox_policy: {
      rate_limit_rps: 20,
      readonly_max_retries: 0,
      max_response_bytes: 1024,
      timeout_sec: 10,
    },
  }
  assert.equal(policyIssues(c).length, 0)
  assert.equal(
    policyIssues({
      ...config,
      blackbox_policy: {
        rate_limit_rps: 0,
        readonly_max_retries: 1.5,
        max_response_bytes: 2000001,
        timeout_sec: 11,
      },
    }).length,
    4,
  )
  assert.equal(serialize({ ...c, mode: 'whitebox' }).blackbox_policy, undefined)
  assert.deepEqual(serialize(c).blackbox_policy, c.blackbox_policy)
})
test('M4 P2 双遮罩，先注入再换取，项目保存冲突保留角色和黑盒草稿', async (t) => {
  mockDom()
  const writes: { url: string; body: Record<string, unknown> }[] = []
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    if (init.method === 'GET')
      return Response.json(
        url.includes('ai-profiles') ? page([]) : { project_id: 'p', config, warnings: [] },
      )
    writes.push({ url, body: JSON.parse(String(init.body)) })
    if (url.endsWith('inputs'))
      return Response.json({ code: 'STATE_CONFLICT', message: 'changed' }, { status: 409 })
    return Response.json({
      secret_ref: url.endsWith('session') ? 'session:tmp' : 'session:target',
      secret_mask: '***',
    })
  })
  const { app, click, field, control, change, text } = await mount(
    'ProjectEditor',
    'ProjectEditor',
    { id: 'p' },
  )
  t.after(() => app.unmount())
  click('材料与运行')
  const checkbox = findNode(control('label', '收紧黑盒').children, (n) => n.type === 'input')!
  change(checkbox.props, true)
  change(field('timeout_sec'), '6')
  click('添加角色')
  change(field('role-0'), 'reader')
  click('声明式换取')
  click('输入并换取')
  const inputs = ['账号', '密文'].map((label) => {
    const node = findNode(app.tree, (n) => n.type === 'label' && collectText(n).trim() === label)
    const input = findNode(node, (n) => n.type === 'input')!
    assert.equal(input.props.type, 'password')
    const ref = input.props.ref as { current: { value: string } }
    ref.current.value = 'synthetic-' + label
    return ref.current
  })
  ;(control('form', '确认换取').onSubmit as (e: unknown) => void)({ preventDefault() {} })
  assert.ok(inputs.every((input) => input.value === ''))
  await flush()
  assert.deepEqual(
    writes.map((w) => w.url),
    ['/api/v1/secrets/session', '/api/v1/projects/p/login-exchange'],
  )
  assert.deepEqual(writes[0].body, {
    scope: 'login_exchange',
    project_id: 'p',
    role: 'reader',
    value: { account_input: 'synthetic-账号', pass_input: 'synthetic-密文' },
  })
  assert.deepEqual(writes[1].body, {
    role: 'reader',
    login_ref: 'session:tmp',
    login_exchange: defaultLogin,
  })
  assert.match(text(), /尚未保存/)
  assert.doesNotMatch(text(), /session:|synthetic-/)
  click('保存配置')
  await flush()
  assert.equal(writes.length, 3)
  assert.doesNotMatch(JSON.stringify(writes[2]), /synthetic-|session:tmp/)
  assert.deepEqual(writes[2].body.auth_profiles, [
    bindLogin('reader', defaultLogin, 'session:target'),
  ])
  assert.equal(field('role-0').value, 'reader')
  assert.equal(field('timeout_sec').value, 6)
  change(field('role-0'), 'editor')
  assert.match(text(), /待换取/)
})
test('M4 D1 非当前报告、非合格发现及其他决定禁提升', () => {
  for (const decision of ['approve_exception', 'mark_false_positive'] as const) {
    assert.deepEqual(reviewBody(batch, finding, decision, ' ok ', '', true), {
      decision,
      reason: 'ok',
      expected_report_revision: 2,
      promote_to_memory: true,
    })
    assert.equal(
      reviewBody({ ...batch, status: 'FAILED' }, finding, decision, 'ok', '', true),
      null,
    )
    assert.ok(
      !(
        'promote_to_memory' in
        reviewBody(batch, { ...finding, memory_eligible: false }, decision, 'ok', '', true)!
      ),
    )
  }
  assert.ok(!('promote_to_memory' in reviewBody(batch, finding, 'confirm_defect', 'ok', '', true)!))
})
test('M4 D1 切换决定取消勾选，409 后保留理由且黑盒隐藏代码', async (t) => {
  mockDom()
  let submitted
  let refreshes = 0
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    if (url.endsWith('/review')) {
      submitted = JSON.parse(String(init.body))
      return Response.json({ code: 'MEMORY_RULE_CONFLICT', message: 'changed' }, { status: 409 })
    }
    return Response.json(
      url.endsWith('/report') ? report : url.endsWith('/f') ? finding : page([finding]),
    )
  })
  const { app, control, click, field, change, text } = await mount('Workbench', 'Workbench', {
    ...context,
    initial: 'f',
    refresh: async () => {
      refreshes++
      return batch
    },
  })
  t.after(() => app.unmount())
  assert.doesNotMatch(text(), /hidden.ts|代码位置/)
  assert.match(text(), /曾命中/)
  const promotion = () =>
    findNode(control('label', '将本次决定').children, (n) => n.type === 'input')!.props
  click('批准豁免')
  change(promotion(), true)
  click('标记误报')
  assert.equal(promotion().checked, false)
  change(promotion(), true)
  change(field('review-reason'), '  安全理由  ')
  click('提交复核')
  await flush()
  assert.deepEqual(submitted, {
    decision: 'mark_false_positive',
    reason: '安全理由',
    promote_to_memory: true,
    expected_report_revision: 2,
  })
  assert.equal(refreshes, 1)
  assert.match(text(), /记忆规则冲突/)
  assert.equal(field('review-reason').value, '  安全理由  ')
})

test('M4 规则抽屉分页、冲突重读、启停与二次确认删除后回退', async (t) => {
  mockDom()
  let rule = {
    project_id: 'p',
    memory_rule_id: 'mr2',
    checkpoint_id: 'cp',
    role: 'reader',
    version: 1,
    enabled: true,
    decision: 'approve_exception',
    reason: '原因',
    source_review_id: 'rv',
  }
  let deleted = false
  const ops: string[] = []
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    if (init.method === 'GET') {
      const second = url.includes('?page=2&')
      const items = second ? (deleted ? [] : [rule]) : [{ ...rule, memory_rule_id: 'mr1' }]
      return Response.json({ ...page(items), page: second ? 2 : 1, total: deleted ? 20 : 21 })
    }
    const body = JSON.parse(String(init.body))
    ops.push(body.action + '/' + body.expected_version)
    rule = { ...rule, version: rule.version + 1 }
    if (ops.length === 1)
      return Response.json(
        { code: 'MEMORY_RULE_VERSION_CONFLICT', message: 'changed' },
        { status: 409 },
      )
    deleted = body.action === 'delete'
    rule.enabled = body.action === 'enable'
    return Response.json({ ...rule, deleted })
  })
  const { app, click, control, text } = await mount('MemoryRules', 'ManageRules', { project: 'p' })
  t.after(() => app.unmount())
  click('记忆管理')
  await flush()
  click('下一页')
  await flush()
  assert.equal(control('button', '已启用')['aria-label'], '停用 mr2')
  click('已启用')
  await flush()
  assert.match(text(), /重新确认/)
  click('已启用')
  await flush()
  assert.equal(control('button', '已停用')['aria-label'], '重新启用 mr2')
  click('已停用')
  await flush()
  click('删除')
  assert.equal(control('button', '取消').autoFocus, true)
  assert.match(text(), /mr2.*批准豁免/)
  assert.equal(deleted, false)
  click('确认删除')
  await flush()
  assert.deepEqual(ops, ['disable/1', 'disable/2', 'enable/3', 'delete/4'])
  assert.match(text(), /mr1/)
  assert.equal(control('button', '上一页').disabled, true)
})
test('M4 P6 记忆清单披露、指定修订 HTML/MD 只接收匹配的 X-Report-Revision', async (t) => {
  mockDom()
  const urls: string[] = []
  t.mock.method(globalThis, 'fetch', async (url: string) => {
    if (url.includes('export?')) {
      urls.push(url)
      return new Response('file', { headers: { 'X-Report-Revision': '1' } })
    }
    return Response.json(url.endsWith('/report') ? report : page([]))
  })
  const { app, text } = await mount('ReportPage', 'ReportPage', context)
  t.after(() => app.unmount())
  assert.match(text(), /仅基于契约与运行态观测/)
  assert.match(text(), /mr1.*批准豁免.*已由人工复核覆盖/)
  assert.match(text(), /管理当前项目规则/)
  for (const format of ['html', 'md'] as const) {
    await assert.rejects(api.downloadReport('b', format, 2), ApiError)
    assert.equal((await api.downloadReport('b', format, 1)).revision, 1)
    assert.ok(
      urls.includes('/api/v1/batches/b/report/export?format=' + format + '&report_revision=1'),
    )
  }
})
test('M4 P8 独立只读指引不提供执行或上传入口', async (t) => {
  const { app, text } = await mount('Evaluation', 'BlindGuide', {})
  t.after(() => app.unmount())
  assert.match(
    text(),
    /独立真实项目盲测 · 本机只读.*devaudit blind.*before.json.*after.json.*review.md.*不参与靶场统计/,
  )
  assert.equal(
    findNode(app.tree, (n) => n.type === 'button' || n.type === 'input'),
    null,
  )
})
test('M4 MD-01 全局 AST 检查 useEffect 块级回调与同步清理', () => {
  let count = 0
  for (const name of readdirSync('src').filter((s) => /\.tsx?$/.test(s))) {
    const file = ts.createSourceFile(
      name,
      readFileSync('src/' + name, 'utf8'),
      ts.ScriptTarget.Latest,
      true,
    )
    function visit(node: ts.Node) {
      if (ts.isCallExpression(node) && /(^|\.)useEffect$/.test(node.expression.getText(file))) {
        count++
        const cb = node.arguments[0]
        assert.ok(
          (ts.isArrowFunction(cb) || ts.isFunctionExpression(cb)) &&
            ts.isBlock(cb.body) &&
            !cb.modifiers?.some((m) => m.kind === ts.SyntaxKind.AsyncKeyword),
          name,
        )
        function returns(n: ts.Node) {
          if (ts.isFunctionLike(n)) return
          if (ts.isReturnStatement(n) && n.expression) {
            const x = n.expression
            assert.ok(
              x.getText(file) === 'undefined' ||
                ((ts.isArrowFunction(x) || ts.isFunctionExpression(x)) &&
                  !x.modifiers?.some((m) => m.kind === ts.SyntaxKind.AsyncKeyword)),
              name + ' ' + n.getText(file),
            )
          }
          ts.forEachChild(n, returns)
        }
        returns(cb.body)
      }
      ts.forEachChild(node, visit)
    }
    visit(file)
  }
  assert.ok(count > 20)
})

test('M4 P5 只读执行亦展示冻结预算，无换取角色时隐藏换新提示', async (t) => {
  const policy = { readonly_max_retries: 2 }
  const a = await mount('PlanPage', 'FrozenLimits', {
    batch: { ...batch, blackbox_policy: policy },
    compact: true,
  })
  t.after(() => a.app.unmount())
  assert.match(a.text(), /只读重试上限\s*2/)
  assert.doesNotMatch(a.text(), /换新/)
  const b = await mount('PlanPage', 'FrozenLimits', {
    batch: { ...batch, login_exchange_roles: ['reader'] },
  })
  t.after(() => b.app.unmount())
  assert.match(b.text(), /每角色至多换新一次（预期 401 不刷新）.*reader/)
})

test('M4 P7 黑盒图谱保留观测边界与未就绪原因', async (t) => {
  t.mock.method(globalThis, 'fetch', async () =>
    Response.json({
      batch_id: 'b',
      nodes: [],
      edges: [],
      broken_links: [],
      stats: { broken_by_type: {}, nodes_by_kind: {}, edges_by_origin: {} },
      graph_ready: false,
      reason: '尚无观测',
    }),
  )
  const { app, text } = await mount('GraphPage', 'GraphPage', context)
  t.after(() => app.unmount())
  assert.match(text(), /黑盒 · 仅契约与运行观测/)
  assert.match(text(), /尚无观测/)
  assert.equal(
    findNode(
      app.tree,
      (n) => n.props.className === 'graph-node' || n.props.className === 'graph-canvas-wrap',
    ),
    null,
  )
})
