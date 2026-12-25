import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { join } from 'node:path'
import React from 'react'
import { build } from 'esbuild'
import { api, ApiError, Intent } from '../src/api.ts'
import {
  capabilities,
  draft,
  normalizeRetrieval,
  serialize,
  supportsCodeRag,
  validate,
} from '../src/domain.ts'
import {
  disclosed,
  embeddingConflict,
  emptyRoutes,
  fallbackEmbeddingRoutes,
  retrievalModePreview,
  routeCompatible,
} from '../src/routing.ts'
import { canAllow } from '../src/batchState.ts'
import {
  canCompare,
  cohort,
  displayM2Metric,
  experiments,
  m2MetricKeys,
  runInput,
} from '../src/evaluation.ts'
import {
  buildNodeAriaLabel,
  computeGraphLayout,
  graphFocusParam,
  isBrokenNode,
  isFutureScope,
  matchLocalNodes,
  nodeDomId,
  nodeEdgesByOrigin,
  nodeRelatedBrokenLinks,
  nodeRelatedFindings,
  sanitizeHash,
  stepGraphFocus,
  totalBrokenLinks,
} from '../src/graphState.ts'
import { SearchIndex } from '../src/search.ts'
import * as apiMod from '../src/api.ts'
import * as searchMod from '../src/search.ts'
import type {
  Batch,
  BatchDetail,
  BatchGraph,
  Config,
  Evidence,
  Preview,
  Profile,
  ProjectRow,
  Routing,
  Run,
} from '../src/types.ts'

// --- Minimal strict React 19 hook runner (anti-MD-01: throws on non-function cleanup) ---
type EffectSlot = { create: () => unknown; deps?: unknown[]; cleanup?: unknown; dirty: boolean }
type HookState = { hooks: unknown[]; effects: EffectSlot[]; listeners: Set<() => void> }

function sameDeps(a?: unknown[], b?: unknown[]) {
  if (!a || !b || a.length !== b.length) return false
  return a.every((v, i) => Object.is(v, b[i]))
}
function runCleanup(cleanup: unknown) {
  if (cleanup === undefined) return
  if (typeof cleanup !== 'function') throw new TypeError('destroy is not a function')
  ;(cleanup as () => void)()
}
function mountComponent(
  Component: (props: Record<string, unknown>) => React.ReactNode,
  props: Record<string, unknown>,
) {
  const internals = (
    React as unknown as {
      __CLIENT_INTERNALS_DO_NOT_USE_OR_WARN_USERS_THEY_CANNOT_UPGRADE: { H: unknown }
    }
  ).__CLIENT_INTERNALS_DO_NOT_USE_OR_WARN_USERS_THEY_CANNOT_UPGRADE
  const states = new Map<string, HookState>()
  const mounted = new Set<string>()
  let tree: unknown = null

  function getState(path: string): HookState {
    let s = states.get(path)
    if (!s) {
      s = { hooks: [], effects: [], listeners: new Set() }
      states.set(path, s)
    }
    return s
  }
  function renderNode(node: unknown, path: string, seen: Set<string>): unknown {
    if (
      node == null ||
      typeof node === 'boolean' ||
      typeof node === 'string' ||
      typeof node === 'number'
    )
      return node
    if (Array.isArray(node))
      return node.map((child, i) => renderNode(child, path + '[' + i + ']', seen))
    const el = node as { type: unknown; props: Record<string, unknown>; key?: string | null }
    if (el.type === React.Fragment) return renderNode(el.props.children, path + '/frag', seen)
    if (typeof el.type === 'function') {
      const id = path + '/' + (el.type.name || 'fn') + (el.key != null ? ':' + el.key : '')
      seen.add(id)
      const state = getState(id)
      let idx = 0
      let effIdx = 0
      const prev = internals.H
      internals.H = {
        useState(init: unknown) {
          const i = idx++
          if (i >= state.hooks.length)
            state.hooks[i] = typeof init === 'function' ? (init as () => unknown)() : init
          const setter = (next: unknown) => {
            state.hooks[i] =
              typeof next === 'function' ? (next as (v: unknown) => unknown)(state.hooks[i]) : next
            rerender()
          }
          return [state.hooks[i], setter]
        },
        useRef(init: unknown) {
          const i = idx++
          if (i >= state.hooks.length) state.hooks[i] = { current: init }
          return state.hooks[i]
        },
        useEffect(create: () => unknown, deps?: unknown[]) {
          const i = effIdx++
          const prevEff = state.effects[i]
          if (!prevEff || !sameDeps(prevEff.deps, deps)) {
            state.effects[i] = { create, deps, cleanup: prevEff?.cleanup, dirty: true }
          }
        },
        useCallback(fn: unknown) {
          const i = idx++
          state.hooks[i] = fn
          return fn
        },
        useSyncExternalStore(subscribe: (cb: () => void) => () => void, getSnapshot: () => unknown) {
          const i = idx++
          if (i >= state.hooks.length) {
            const unsub = subscribe(() => rerender())
            state.hooks[i] = unsub
            state.listeners.add(unsub)
          }
          return getSnapshot()
        },
      }
      try {
        const out = (el.type as (p: Record<string, unknown>) => React.ReactNode)(el.props)
        return renderNode(out, id, seen)
      } finally {
        internals.H = prev
      }
    }
    return {
      type: el.type,
      props: {
        ...el.props,
        children: renderNode(el.props?.children, path + '/' + String(el.type), seen),
      },
    }
  }
  function rerender() {
    const seen = new Set<string>()
    tree = renderNode(React.createElement(Component, props), 'root', seen)
    for (const old of [...mounted]) {
      if (!seen.has(old)) {
        const st = states.get(old)
        if (st) {
          for (const e of st.effects) runCleanup(e.cleanup)
          for (const unsub of st.listeners) unsub()
          states.delete(old)
        }
        mounted.delete(old)
      }
    }
    for (const id of seen) {
      mounted.add(id)
      const st = states.get(id)
      if (!st) continue
      for (const e of st.effects) {
        if (e.dirty) {
          runCleanup(e.cleanup)
          e.dirty = false
          e.cleanup = e.create()
        }
      }
    }
  }
  rerender()
  return {
    get tree() {
      return tree
    },
    updateProps(next: Record<string, unknown>) {
      props = next
      rerender()
    },
    unmount() {
      for (const id of [...mounted]) {
        const st = states.get(id)
        if (st) {
          for (const e of st.effects) runCleanup(e.cleanup)
          for (const unsub of st.listeners) unsub()
          states.delete(id)
        }
        mounted.delete(id)
      }
    },
  }
}

function collectText(node: unknown): string {
  if (node == null || typeof node === 'boolean') return ''
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(collectText).join(' ')
  const el = node as { props?: { children?: unknown } }
  return el.props ? collectText(el.props.children) : ''
}

function findNode(
  node: unknown,
  pred: (n: { type: unknown; props: Record<string, unknown> }) => boolean,
): { type: unknown; props: Record<string, unknown> } | null {
  if (!node || typeof node !== 'object') return null
  if (Array.isArray(node)) {
    for (const c of node) {
      const hit = findNode(c, pred)
      if (hit) return hit
    }
    return null
  }
  const el = node as { type: unknown; props?: Record<string, unknown> }
  if (el.props && pred(el as { type: unknown; props: Record<string, unknown> }))
    return el as { type: unknown; props: Record<string, unknown> }
  return el.props ? findNode(el.props.children, pred) : null
}

async function bundleComponent<M>(entry: string, extraExternal: Record<string, unknown> = {}) {
  const externalKeys = Object.keys(extraExternal)
  const bundled = await build({
    entryPoints: [join(import.meta.dirname, '..', 'src', entry)],
    bundle: true,
    format: 'cjs',
    platform: 'node',
    external: ['react', 'react/jsx-runtime', ...externalKeys],
    write: false,
  })
  const nodeRequire = createRequire(import.meta.url)
  const mod = { exports: {} as M }
  const customRequire = (id: string) => (id in extraExternal ? extraExternal[id] : nodeRequire(id))
  new Function('require', 'exports', 'module', bundled.outputFiles[0].text)(
    customRequire,
    mod.exports,
    mod,
  )
  return mod.exports
}

const flush = () => new Promise((r) => setTimeout(r, 15))

// --- Shared fixtures ---
const extEmb: Profile = {
  id: 'm_ext_emb',
  label: 'openai-emb',
  provider_mode: 'byom_api',
  base_url: 'https://api.example.invalid/v1',
  model_name: 'text-embedding-3-small',
  declared_strict_local: false,
  secret_mask: '***',
  last_check_at: null,
  last_check_status: null,
  capability_tags: [],
}
const localEmb: Profile = {
  id: 'm_local_emb',
  label: 'ollama-emb',
  provider_mode: 'byom_api',
  base_url: 'http://127.0.0.1:11434',
  model_name: 'nomic-embed-text',
  declared_strict_local: true,
  secret_mask: null,
  last_check_at: null,
  last_check_status: null,
  capability_tags: [],
}
const cliProfile: Profile = {
  id: 'm_cli',
  label: 'gemini-cli',
  provider_mode: 'local_cli_agent',
  allowlist_id: 'gemini',
  model_name: 'gemini-2.5-pro',
  is_default: true,
  secret_mask: null,
  last_check_at: null,
  last_check_status: null,
  capability_tags: [],
}
const disabledProfile: Profile = {
  id: 'm_off',
  label: 'off',
  provider_mode: 'disabled',
  secret_mask: null,
  last_check_at: null,
  last_check_status: null,
  capability_tags: [],
}
const baseConfig: Config = {
  name: 'demo-m2',
  version_ref: 'v2',
  mode: 'whitebox',
  environment: 'local',
  source_dir: './src',
  openapi_ref: './openapi.json',
  requirements_path: './req.md',
  base_url: 'http://127.0.0.1:8000',
  allowed_methods: ['GET'],
  ai_provider_mode: 'disabled',
  ai_profile_id: null,
}
const sampleBatch: BatchDetail = {
  batch_id: 'b_m2_1',
  project_id: 'p_m2',
  version_ref: 'v2',
  mode: 'whitebox',
  environment: 'local',
  target_base_url: 'http://127.0.0.1:8000',
  execution_scope: 'dynamic',
  cancel_requested: false,
  status: 'REPORT_READY',
  version: 5,
  plan_revision: 1,
  plan_digest: 'pd1',
  report_revision: 1,
  build_consistency: 'verified_match',
  contract_consistency: 'verified_match',
  counts: { pass: 3, fail_confirmed: 1, needs_human_review: 1, insufficient_evidence: 1 },
  error_code: null,
  readonly_export_eligible: true,
  graph_ready: true,
  retrieval_config: {
    code_rag_enabled: true,
    graph_rag_enabled: true,
    top_k: 5,
    retrieval_mode: 'lexical_ast',
  },
}
const sampleGraph: BatchGraph = {
  batch_id: 'b_m2_1',
  graph_ready: true,
  purged: false,
  reason: null,
  retrieval_config: sampleBatch.retrieval_config,
  nodes: [
    {
      id: 'req:REQ-003',
      kind: 'requirement',
      label: 'REQ-003 · 仅管理员可导出报表',
      req_id: 'REQ-003',
      location_ref: 'docs/requirements.md',
      snippet: '仅管理员可导出报表，普通用户应收到 403',
      has_broken_link: true,
      finding_id: null,
      meta: { scope: 'current', role: 'admin' },
    },
    {
      id: 'req:REQ-010',
      kind: 'requirement',
      label: 'REQ-010 · 远期多租户隔离',
      req_id: 'REQ-010',
      location_ref: 'docs/requirements.md',
      snippet: '后续版本规划',
      has_broken_link: true,
      finding_id: null,
      meta: { scope: 'future' },
    },
    {
      id: 'op:GET /reports/export',
      kind: 'openapi_op',
      label: 'GET /reports/export',
      req_id: 'REQ-003',
      location_ref: 'GET /reports/export',
      snippet: 'responses: [200]',
      has_broken_link: false,
      finding_id: null,
    },
    {
      id: 'route:api/report.py:export_report',
      kind: 'code_route',
      label: 'GET /reports/export · export_report',
      req_id: 'REQ-003',
      location_ref: 'api/report.py:23-25',
      snippet: 'def export_report(user: str = Depends(logged_in)):',
      has_broken_link: true,
      finding_id: null,
    },
    {
      id: 'sym:service.py:archive_guard',
      kind: 'code_symbol',
      label: 'archive_guard',
      req_id: 'REQ-003',
      location_ref: 'service.py:12-20',
      snippet: 'def archive_guard(role: str):',
      has_broken_link: false,
      finding_id: null,
    },
    {
      id: 'fnd:f_cp03',
      kind: 'finding',
      label: '历史正反例核对 · insufficient_evidence',
      req_id: 'REQ-003',
      location_ref: 'tests/test_report.md#TC-05',
      snippet: '历史允许或拒绝样本缺失',
      has_broken_link: true,
      finding_id: 'f_cp03',
    },
  ],
  edges: [
    {
      id: 'e:1',
      source: 'req:REQ-003',
      target: 'op:GET /reports/export',
      relation: 'DECLARES_OP',
      origin: 'deterministic',
      score: null,
      chunk_id: null,
    },
    {
      id: 'e:2',
      source: 'op:GET /reports/export',
      target: 'route:api/report.py:export_report',
      relation: 'IMPLEMENTS_OP',
      origin: 'deterministic',
      score: null,
      chunk_id: null,
    },
    {
      id: 'e:3',
      source: 'route:api/report.py:export_report',
      target: 'sym:service.py:archive_guard',
      relation: 'DEPENDS_ON',
      origin: 'deterministic',
      score: null,
      chunk_id: null,
    },
    {
      id: 'e:4',
      source: 'req:REQ-003',
      target: 'route:api/report.py:export_report',
      relation: 'RETRIEVED_FOR',
      origin: 'retrieved',
      score: 0.9125,
      chunk_id: 'chk_01',
    },
  ],
  broken_links: [
    {
      id: 'bl:restricted_untested:req:REQ-003',
      type: 'restricted_untested',
      source_node_id: 'req:REQ-003',
      target_node_id: 'route:api/report.py:export_report',
      req_id: 'REQ-003',
      reason: '受限操作缺少非授权角色 403 拒绝样本',
      recommended_action: '补充普通用户越权负向用例并经人工核准执行',
      related_finding_ids: ['f_cp03'],
      candidate_chunk_ids: ['chk_01'],
    },
  ],
  stats: {
    nodes_by_kind: {
      requirement: 2,
      openapi_op: 1,
      code_route: 1,
      code_symbol: 1,
      test_case: 0,
      finding: 1,
    },
    edges_by_origin: { deterministic: 3, retrieved: 1 },
    broken_by_type: {
      req_unmapped: 0,
      op_unimplemented: 0,
      route_undocumented: 0,
      restricted_untested: 1,
    },
  },
}

// =========================================================================
// 1. P2 retrieval_config, blackbox constraint & strict offline embedding fallback
// =========================================================================
test('M2-P2 历史项目回填默认全关；blackbox/无源码禁 code_rag 但允许独立 graph_rag；top_k 校验 1..20', () => {
  const legacy = draft(baseConfig)
  assert.deepEqual(legacy.retrieval_config, {
    code_rag_enabled: false,
    graph_rag_enabled: false,
    top_k: 5,
  })
  assert.equal(supportsCodeRag(baseConfig), true)
  assert.equal(supportsCodeRag({ ...baseConfig, mode: 'blackbox' }), false)
  assert.equal(supportsCodeRag({ ...baseConfig, source_dir: '' }), false)

  const blackboxCfg: Config = {
    ...baseConfig,
    mode: 'blackbox',
    retrieval_config: { code_rag_enabled: true, graph_rag_enabled: true, top_k: 8 },
  }
  assert.ok(validate(blackboxCfg, [], []).some((i) => i.field === 'code_rag_enabled'))
  assert.deepEqual(serialize(blackboxCfg).retrieval_config, {
    code_rag_enabled: false,
    graph_rag_enabled: true,
    top_k: 8,
  })

  assert.ok(
    validate(
      { ...baseConfig, retrieval_config: { code_rag_enabled: true, top_k: 21 } },
      [],
      [],
    ).some((i) => i.field === 'top_k'),
  )
  assert.ok(
    validate(
      { ...baseConfig, retrieval_config: { code_rag_enabled: true, top_k: 0 } },
      [],
      [],
    ).some((i) => i.field === 'top_k'),
  )
  assert.deepEqual(normalizeRetrieval({ code_rag_enabled: true, top_k: 99 }), {
    code_rag_enabled: true,
    graph_rag_enabled: false,
    top_k: 5,
  })

  const cap = capabilities(
    { ...baseConfig, retrieval_config: { code_rag_enabled: true, graph_rag_enabled: true } },
    true,
    true,
  )
  assert.ok(cap.can.includes('Code RAG（词法/AST）'))
  assert.ok(cap.can.includes('GraphRAG 断链追踪'))
})

test('M2-P2 严格离线 embedding 冲突识别、OP-14 回退纯本地词法与 409 重读不盲覆', async (t) => {
  const profiles = [extEmb, localEmb, cliProfile, disabledProfile]
  // OP-14 embedding 仅允许 byom_api / disabled，拒绝 CLI/MCP
  assert.equal(routeCompatible('embedding', cliProfile, false), false)
  assert.equal(routeCompatible('embedding', extEmb, false), true)
  assert.equal(routeCompatible('embedding', extEmb, true), false)
  assert.equal(routeCompatible('embedding', localEmb, true), true)
  assert.equal(routeCompatible('embedding', disabledProfile, true), true)

  const routing: Routing = {
    revision: 3,
    routes: { ...emptyRoutes, embedding: 'm_ext_emb', alignment: 'm_local_emb' },
    effective: { ...emptyRoutes, embedding: 'm_ext_emb', alignment: 'm_local_emb' },
    active_nodes: ['embedding', 'alignment'],
  }
  const conflict = embeddingConflict({ strict_offline: true }, routing, profiles)
  assert.deepEqual(conflict, { profileId: 'm_ext_emb', label: 'openai-emb' })
  assert.equal(embeddingConflict({ strict_offline: false }, routing, profiles), null)

  // 非严格离线指向外部 embedding 时给出 D2 披露提示
  const extPreview = retrievalModePreview(
    { ...baseConfig, strict_offline: false, retrieval_config: { code_rag_enabled: true } },
    routing,
    profiles,
  )
  assert.match(extPreview.externalNotice, /D2/)

  // 回退纯本地词法检索：仅将 embedding 置 null，保留其他节点
  const cleared = fallbackEmbeddingRoutes(routing)
  assert.deepEqual(cleared, {
    embedding: null,
    alignment: 'm_local_emb',
    test_gen: null,
    cross_verify: null,
  })
  const localPreview = retrievalModePreview(
    { ...baseConfig, strict_offline: true, retrieval_config: { code_rag_enabled: true } },
    { ...routing, routes: cleared, effective: { ...routing.effective, embedding: null } },
    profiles,
  )
  assert.match(localPreview.modeText, /纯本地词法/)

  // 409 STATE_CONFLICT 仅发一次不盲覆重提
  let calls = 0
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    calls++
    assert.equal(url, '/api/v1/ai-routing')
    assert.equal(init.method, 'PUT')
    const body = JSON.parse(String(init.body))
    assert.equal(body.expected_revision, 3)
    assert.equal(body.routes.embedding, null)
    return Response.json({ code: 'STATE_CONFLICT', message: 'revision changed' }, { status: 409 })
  })
  await assert.rejects(
    api.saveRouting({ project_id: 'p_m2', expected_revision: 3, routes: cleared }),
    (e: ApiError) => e.status === 409 && e.problem.code === 'STATE_CONFLICT',
  )
  assert.equal(calls, 1)
})

test('M2QA-01 P2 点击 #embedding-fallback 成功后仅更新路由并完整保留未保存草稿，可直接 OP-04 保存', async (t) => {
  const { ProjectEditor } = await bundleComponent<{
    ProjectEditor: (p: Record<string, unknown>) => React.ReactNode
  }>('ProjectEditor.tsx')

  let op03Calls = 0
  let op14Calls = 0
  let savedBody: Config | null = null
  let serverConfig: Config = {
    ...baseConfig,
    description: 'origin-desc',
    strict_offline: false,
    retrieval_config: { code_rag_enabled: false, graph_rag_enabled: false, top_k: 5 },
  }
  let serverRouting: Routing = {
    revision: 3,
    routes: { ...emptyRoutes, embedding: 'm_ext_emb', alignment: 'm_local_emb' },
    effective: { ...emptyRoutes, embedding: 'm_ext_emb', alignment: 'm_local_emb' },
    active_nodes: ['embedding', 'alignment'],
  }

  t.mock.method(globalThis, 'fetch', async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    if (url.startsWith('/api/v1/ai-profiles')) {
      return Response.json({
        items: [extEmb, localEmb, cliProfile, disabledProfile],
        page: 1,
        page_size: 20,
        total: 4,
      })
    }
    if (url === '/api/v1/projects/p_m2' && method === 'GET') {
      op03Calls++
      return Response.json({
        project_id: 'p_m2',
        config: serverConfig,
        routing: serverRouting,
        warnings: [],
      })
    }
    if (url === '/api/v1/ai-routing' && method === 'PUT') {
      op14Calls++
      const req = JSON.parse(String(init?.body))
      assert.equal(req.project_id, 'p_m2')
      assert.equal(req.expected_revision, 3)
      assert.deepEqual(req.routes, {
        embedding: null,
        alignment: 'm_local_emb',
        test_gen: null,
        cross_verify: null,
      })
      serverRouting = {
        revision: 4,
        routes: req.routes,
        effective: { ...req.routes },
        active_nodes: ['alignment'],
      }
      return Response.json(serverRouting)
    }
    if (url === '/api/v1/projects/p_m2/inputs' && method === 'PUT') {
      savedBody = JSON.parse(String(init?.body)) as Config
      serverConfig = { ...savedBody }
      return Response.json({
        project_id: 'p_m2',
        config: serverConfig,
        routing: serverRouting,
        warnings: [],
      })
    }
    throw new Error('Unexpected fetch: ' + method + ' ' + url)
  })

  const app = mountComponent(ProjectEditor, { id: 'p_m2' })
  await flush()
  assert.equal(op03Calls, 1)

  // Step 0: toggle strict_offline=true and edit description
  const offlineLabel = findNode(
    app.tree,
    (n) => n.type === 'label' && collectText(n).includes('严格离线'),
  )
  const offlineInput = findNode(
    offlineLabel,
    (n) => n.type === 'input' && n.props.type === 'checkbox',
  )
  assert.ok(offlineInput)
  ;(offlineInput.props.onChange as (e: { target: { checked: boolean } }) => void)({
    target: { checked: true },
  })
  const descArea = findNode(app.tree, (n) => n.type === 'textarea')
  assert.ok(descArea)
  ;(descArea.props.onChange as (e: { target: { value: string } }) => void)({
    target: { value: 'unsaved-draft-note' },
  })

  // Switch to Step 2 (策略与核对)
  const step2Btn = findNode(
    app.tree,
    (n) => n.type === 'button' && collectText(n).includes('策略与核对'),
  )
  assert.ok(step2Btn)
  ;(step2Btn.props.onClick as () => void)()

  // Enable Code RAG, GraphRAG, and set top_k=6
  const codeRagInput = () =>
    findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'code_rag_enabled')
  const graphRagInput = () =>
    findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'graph_rag_enabled')
  const topKInput = () => findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'top_k')
  assert.ok(codeRagInput() && graphRagInput() && topKInput())
  ;(codeRagInput()!.props.onChange as (e: { target: { checked: boolean } }) => void)({
    target: { checked: true },
  })
  ;(graphRagInput()!.props.onChange as (e: { target: { checked: boolean } }) => void)({
    target: { checked: true },
  })
  ;(topKInput()!.props.onChange as (e: { target: { value: string } }) => void)({
    target: { value: '6' },
  })

  // Conflict banner & #embedding-fallback must be visible; save button disabled
  const fallbackBtn = findNode(
    app.tree,
    (n) => n.type === 'button' && n.props.id === 'embedding-fallback',
  )
  assert.ok(fallbackBtn && !fallbackBtn.props.disabled)
  assert.match(collectText(app.tree), /严格离线冲突：embedding 绑定了外部模型/)
  const saveBtn = () =>
    findNode(
      app.tree,
      (n) =>
        n.type === 'button' &&
        n.props.className === 'primary' &&
        collectText(n).includes('保存配置'),
    )
  assert.equal(saveBtn()?.props.disabled, true)

  // Click #embedding-fallback -> OP-14 succeeds without full OP-03 reload
  ;(fallbackBtn.props.onClick as () => void)()
  await flush()

  assert.equal(op14Calls, 1)
  assert.equal(op03Calls, 1)
  assert.equal(
    findNode(app.tree, (n) => n.type === 'button' && n.props.id === 'embedding-fallback'),
    null,
  )
  assert.equal(codeRagInput()?.props.checked, true)
  assert.equal(graphRagInput()?.props.checked, true)
  assert.equal(topKInput()?.props.value, 6)
  const afterFallbackText = collectText(app.tree)
  assert.match(afterFallbackText, /纯本地词法\/AST 检索（100% 离线可用）/)
  assert.match(afterFallbackText, /已解除外部 embedding 绑定/)
  assert.equal(saveBtn()?.props.disabled, false)

  // Verify Step 0 unsaved fields (strict_offline, description) are 100% preserved
  const step0Btn = findNode(
    app.tree,
    (n) => n.type === 'button' && collectText(n).includes('基线与模式'),
  )
  assert.ok(step0Btn)
  ;(step0Btn.props.onClick as () => void)()
  const preservedOffline = findNode(
    findNode(app.tree, (n) => n.type === 'label' && collectText(n).includes('严格离线')),
    (n) => n.type === 'input' && n.props.type === 'checkbox',
  )
  assert.equal(preservedOffline?.props.checked, true)
  assert.equal(findNode(app.tree, (n) => n.type === 'textarea')?.props.value, 'unsaved-draft-note')

  // Return to Step 2 and click Save -> OP-04 persists all preserved draft fields in one shot
  ;(
    findNode(app.tree, (n) => n.type === 'button' && collectText(n).includes('策略与核对'))!.props
      .onClick as () => void
  )()
  ;(saveBtn()!.props.onClick as () => void)()
  await flush()

  assert.ok(savedBody)
  const savedCfg = savedBody as Config
  assert.equal(savedCfg.strict_offline, true)
  assert.equal(savedCfg.description, 'unsaved-draft-note')
  assert.deepEqual(savedCfg.retrieval_config, {
    code_rag_enabled: true,
    graph_rag_enabled: true,
    top_k: 6,
  })
  assert.match(collectText(app.tree), /项目已保存。/)
  app.unmount()
})

test('M2QA-01 P2 点击 #embedding-fallback 遇 409 STATE_CONFLICT 仅局部重读路由不丢草稿不盲覆，401/403 清敏禁操作', async (t) => {
  // Branch 1: 409 where remote changed another node (revision 3 -> 4, embedding still external),
  // no auto-retry, draft 100% preserved, user manually retries with revision 4 -> succeeds to revision 5.
  {
    const { ProjectEditor } = await bundleComponent<{
      ProjectEditor: (p: Record<string, unknown>) => React.ReactNode
    }>('ProjectEditor.tsx')

    let op03Calls = 0
    const op14Revs: number[] = []
    let latestRouting: Routing = {
      revision: 3,
      routes: { ...emptyRoutes, embedding: 'm_ext_emb', alignment: 'm_local_emb' },
      effective: { ...emptyRoutes, embedding: 'm_ext_emb', alignment: 'm_local_emb' },
      active_nodes: ['embedding', 'alignment'],
    }

    t.mock.method(globalThis, 'fetch', async (url: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      if (url.startsWith('/api/v1/ai-profiles')) {
        return Response.json({
          items: [extEmb, localEmb, disabledProfile],
          page: 1,
          page_size: 20,
          total: 3,
        })
      }
      if (url === '/api/v1/projects/p_m2' && method === 'GET') {
        op03Calls++
        return Response.json({
          project_id: 'p_m2',
          config: {
            ...baseConfig,
            strict_offline: false,
            retrieval_config: { code_rag_enabled: false, graph_rag_enabled: false, top_k: 5 },
          },
          routing: latestRouting,
          warnings: [],
        })
      }
      if (url === '/api/v1/ai-routing' && method === 'PUT') {
        const req = JSON.parse(String(init?.body))
        op14Revs.push(req.expected_revision)
        if (op14Revs.length === 1) {
          // Concurrent tab bumped revision to 4 and cleared alignment while embedding remains external
          latestRouting = {
            revision: 4,
            routes: { ...emptyRoutes, embedding: 'm_ext_emb', alignment: null },
            effective: { ...emptyRoutes, embedding: 'm_ext_emb', alignment: null },
            active_nodes: ['embedding'],
          }
          return Response.json(
            { code: 'STATE_CONFLICT', message: 'revision mismatch' },
            { status: 409 },
          )
        }
        assert.equal(req.expected_revision, 4)
        assert.deepEqual(req.routes, {
          embedding: null,
          alignment: null,
          test_gen: null,
          cross_verify: null,
        })
        latestRouting = {
          revision: 5,
          routes: req.routes,
          effective: { ...req.routes },
          active_nodes: [],
        }
        return Response.json(latestRouting)
      }
      throw new Error('Unexpected fetch: ' + method + ' ' + url)
    })

    const app = mountComponent(ProjectEditor, { id: 'p_m2' })
    await flush()

    // Edit draft: strict_offline=true, code_rag_enabled=true, graph_rag_enabled=true, top_k=6
    ;(
      findNode(
        findNode(app.tree, (n) => n.type === 'label' && collectText(n).includes('严格离线')),
        (n) => n.type === 'input' && n.props.type === 'checkbox',
      )!.props.onChange as (e: { target: { checked: boolean } }) => void
    )({ target: { checked: true } })
    ;(
      findNode(app.tree, (n) => n.type === 'button' && collectText(n).includes('策略与核对'))!.props
        .onClick as () => void
    )()
    ;(
      findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'code_rag_enabled')!.props
        .onChange as (e: { target: { checked: boolean } }) => void
    )({ target: { checked: true } })
    ;(
      findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'graph_rag_enabled')!.props
        .onChange as (e: { target: { checked: boolean } }) => void
    )({ target: { checked: true } })
    ;(
      findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'top_k')!.props
        .onChange as (e: { target: { value: string } }) => void
    )({ target: { value: '6' } })

    // First click -> 409 -> targeted OP-03 reload ONLY, zero auto-overwrite, draft 100% intact
    ;(
      findNode(app.tree, (n) => n.type === 'button' && n.props.id === 'embedding-fallback')!.props
        .onClick as () => void
    )()
    await flush()

    assert.deepEqual(op14Revs, [3])
    assert.equal(op03Calls, 2)
    assert.match(collectText(app.tree), /409 STATE_CONFLICT/)
    assert.equal(
      findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'code_rag_enabled')?.props
        .checked,
      true,
    )
    assert.equal(
      findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'graph_rag_enabled')?.props
        .checked,
      true,
    )
    assert.equal(
      findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'top_k')?.props.value,
      6,
    )

    // User manually confirms again -> sends updated revision 4 -> succeeds -> switches preview & keeps draft
    ;(
      findNode(app.tree, (n) => n.type === 'button' && n.props.id === 'embedding-fallback')!.props
        .onClick as () => void
    )()
    await flush()

    assert.deepEqual(op14Revs, [3, 4])
    assert.equal(
      findNode(app.tree, (n) => n.type === 'button' && n.props.id === 'embedding-fallback'),
      null,
    )
    assert.match(collectText(app.tree), /纯本地词法\/AST 检索（100% 离线可用）/)
    assert.equal(
      findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'code_rag_enabled')?.props
        .checked,
      true,
    )
    assert.equal(
      findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'graph_rag_enabled')?.props
        .checked,
      true,
    )
    assert.equal(
      findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'top_k')?.props.value,
      6,
    )
    app.unmount()
  }

  // Branch 2: 409 where remote ALREADY cleared embedding to null -> targeted OP-03 updates routing immediately,
  // clears conflict banner, switches preview to 纯本地词法/AST 检索, preserves 100% draft without auto-retry.
  {
    const { ProjectEditor } = await bundleComponent<{
      ProjectEditor: (p: Record<string, unknown>) => React.ReactNode
    }>('ProjectEditor.tsx')

    let op14Calls = 0
    let serverRouting: Routing = {
      revision: 10,
      routes: { ...emptyRoutes, embedding: 'm_ext_emb' },
      effective: { ...emptyRoutes, embedding: 'm_ext_emb' },
      active_nodes: ['embedding'],
    }
    t.mock.method(globalThis, 'fetch', async (url: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      if (url.startsWith('/api/v1/ai-profiles')) {
        return Response.json({ items: [extEmb, localEmb], page: 1, page_size: 20, total: 2 })
      }
      if (url === '/api/v1/projects/p_m2' && method === 'GET') {
        return Response.json({
          project_id: 'p_m2',
          config: {
            ...baseConfig,
            strict_offline: false,
            retrieval_config: { code_rag_enabled: false, graph_rag_enabled: false, top_k: 5 },
          },
          routing: serverRouting,
          warnings: [],
        })
      }
      if (url === '/api/v1/ai-routing' && method === 'PUT') {
        op14Calls++
        serverRouting = {
          revision: 11,
          routes: { ...emptyRoutes, embedding: null },
          effective: { ...emptyRoutes, embedding: null },
          active_nodes: [],
        }
        return Response.json(
          { code: 'STATE_CONFLICT', message: 'already cleared' },
          { status: 409 },
        )
      }
      throw new Error('Unexpected fetch: ' + method + ' ' + url)
    })

    const app = mountComponent(ProjectEditor, { id: 'p_m2' })
    await flush()
    ;(
      findNode(
        findNode(app.tree, (n) => n.type === 'label' && collectText(n).includes('严格离线')),
        (n) => n.type === 'input' && n.props.type === 'checkbox',
      )!.props.onChange as (e: { target: { checked: boolean } }) => void
    )({ target: { checked: true } })
    ;(
      findNode(app.tree, (n) => n.type === 'button' && collectText(n).includes('策略与核对'))!.props
        .onClick as () => void
    )()
    ;(
      findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'code_rag_enabled')!.props
        .onChange as (e: { target: { checked: boolean } }) => void
    )({ target: { checked: true } })
    ;(
      findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'graph_rag_enabled')!.props
        .onChange as (e: { target: { checked: boolean } }) => void
    )({ target: { checked: true } })
    ;(
      findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'top_k')!.props
        .onChange as (e: { target: { value: string } }) => void
    )({ target: { value: '6' } })
    ;(
      findNode(app.tree, (n) => n.type === 'button' && n.props.id === 'embedding-fallback')!.props
        .onClick as () => void
    )()
    await flush()

    assert.equal(op14Calls, 1)
    assert.equal(
      findNode(app.tree, (n) => n.type === 'button' && n.props.id === 'embedding-fallback'),
      null,
    )
    assert.match(collectText(app.tree), /409 STATE_CONFLICT/)
    assert.match(collectText(app.tree), /纯本地词法\/AST 检索（100% 离线可用）/)
    assert.equal(
      findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'code_rag_enabled')?.props
        .checked,
      true,
    )
    assert.equal(
      findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'graph_rag_enabled')?.props
        .checked,
      true,
    )
    assert.equal(
      findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'top_k')?.props.value,
      6,
    )
    app.unmount()
  }

  // Branch 3: 401/403 on OP-14 disables controls and clears sensitive auth_profiles draft
  {
    const { ProjectEditor } = await bundleComponent<{
      ProjectEditor: (p: Record<string, unknown>) => React.ReactNode
    }>('ProjectEditor.tsx')

    t.mock.method(globalThis, 'fetch', async (url: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      if (url.startsWith('/api/v1/ai-profiles')) {
        return Response.json({ items: [extEmb], page: 1, page_size: 20, total: 1 })
      }
      if (url === '/api/v1/projects/p_m2' && method === 'GET') {
        return Response.json({
          project_id: 'p_m2',
          config: {
            ...baseConfig,
            strict_offline: true,
            auth_profiles: [{ role: 'admin', type: 'bearer', secret_ref: 'sec_1' }],
          },
          routing: {
            revision: 3,
            routes: { ...emptyRoutes, embedding: 'm_ext_emb' },
            effective: { ...emptyRoutes, embedding: 'm_ext_emb' },
            active_nodes: ['embedding'],
          },
          warnings: [],
        })
      }
      if (url === '/api/v1/ai-routing' && method === 'PUT') {
        return new Response('', { status: 401 })
      }
      throw new Error('Unexpected fetch: ' + method + ' ' + url)
    })

    const app = mountComponent(ProjectEditor, { id: 'p_m2' })
    await flush()
    ;(
      findNode(app.tree, (n) => n.type === 'button' && collectText(n).includes('策略与核对'))!.props
        .onClick as () => void
    )()
    ;(
      findNode(app.tree, (n) => n.type === 'button' && n.props.id === 'embedding-fallback')!.props
        .onClick as () => void
    )()
    await flush()

    const fieldset = findNode(app.tree, (n) => n.type === 'fieldset')
    assert.equal(fieldset?.props.disabled, true)
    assert.equal(
      findNode(app.tree, (n) => n.type === 'button' && n.props.id === 'embedding-fallback')?.props
        .disabled,
      true,
    )
    // Switch to Step 1 (材料与运行) to confirm sensitive auth_profiles draft was cleared
    ;(
      findNode(app.tree, (n) => n.type === 'button' && collectText(n).includes('材料与运行'))!.props
        .onClick as () => void
    )()
    assert.doesNotMatch(collectText(app.tree), /admin · bearer/)
    app.unmount()
  }
})

// =========================================================================
// 2. OP-31 API & P7 Graph layout / filtering / hash parsing / keyboard nav
// =========================================================================
test('M2-P7 OP-31 查询参数序列化、未就绪 200 空态与 409 状态冲突', async (t) => {
  const urls: string[] = []
  t.mock.method(globalThis, 'fetch', async (url: string) => {
    urls.push(url)
    if (urls.length === 1) {
      return Response.json({
        batch_id: 'b_m2_1',
        graph_ready: false,
        purged: false,
        reason: '本批次未启用轻量图谱',
        nodes: [],
        edges: [],
        broken_links: [],
        stats: {
          nodes_by_kind: {
            requirement: 0,
            openapi_op: 0,
            code_route: 0,
            code_symbol: 0,
            test_case: 0,
            finding: 0,
          },
          edges_by_origin: { deterministic: 0, retrieved: 0 },
          broken_by_type: {},
        },
      })
    }
    return Response.json({ code: 'STATE_CONFLICT', message: 'DRAFT' }, { status: 409 })
  })
  const empty = await api.graph('b_m2_1', {
    kind: 'requirement',
    only_broken: true,
    req_id: 'REQ-003',
  })
  assert.equal(
    urls[0],
    '/api/v1/batches/b_m2_1/graph?kind=requirement&only_broken=true&req_id=REQ-003',
  )
  assert.equal(empty.graph_ready, false)
  assert.equal(empty.reason, '本批次未启用轻量图谱')

  await assert.rejects(
    api.graph('b_draft'),
    (e: ApiError) => e.status === 409 && e.problem.code === 'STATE_CONFLICT',
  )
})

test('M2-P7 四列 SVG 布局、分源边隔离、future 范围不误报断链、本地搜索与键盘导航', () => {
  const layout = computeGraphLayout(sampleGraph.nodes, sampleGraph.edges)
  assert.equal(layout.columns.length, 4)
  assert.equal(layout.columns[0].count, 2) // REQ-003, REQ-010
  assert.equal(layout.columns[1].count, 1) // openapi_op
  assert.equal(layout.columns[2].count, 2) // code_route + code_symbol
  assert.equal(layout.columns[3].count, 1) // finding
  assert.equal(layout.edges.length, 4)

  // 同列边（DEPENDS_ON）生成有效 SVG 路径
  const depEdge = layout.edges.find((e) => e.edge.relation === 'DEPENDS_ON')
  assert.ok(depEdge && depEdge.path.startsWith('M '))

  // scope="future" 不计为断链节点
  const req010 = sampleGraph.nodes.find((n) => n.id === 'req:REQ-010')!
  const req003 = sampleGraph.nodes.find((n) => n.id === 'req:REQ-003')!
  assert.equal(isFutureScope(req010), true)
  assert.equal(isBrokenNode(req010), false)
  assert.equal(isBrokenNode(req003), true)
  assert.match(buildNodeAriaLabel(req010), /未来范围/)
  assert.match(buildNodeAriaLabel(req003), /存在断链/)

  // 按 origin 分列边与关联断链/发现
  const routeNode = sampleGraph.nodes.find((n) => n.id === 'route:api/report.py:export_report')!
  const byOrigin = nodeEdgesByOrigin(routeNode.id, sampleGraph.edges)
  assert.equal(byOrigin.deterministic.length, 2)
  assert.equal(byOrigin.retrieved.length, 1)
  assert.equal(byOrigin.retrieved[0].edge.score, 0.9125)
  assert.equal(nodeRelatedBrokenLinks(routeNode, sampleGraph.broken_links).length, 1)
  assert.deepEqual(nodeRelatedFindings(routeNode, sampleGraph.broken_links), ['f_cp03'])
  assert.equal(totalBrokenLinks(sampleGraph.stats), 1)

  // 本地关键词定位（零请求）
  const hits = matchLocalNodes(sampleGraph.nodes, 'archive_guard')
  assert.deepEqual([...hits], ['sym:service.py:archive_guard'])

  // 键盘方向键导航
  const right = stepGraphFocus('ArrowRight', 'req:REQ-003', layout)
  assert.equal(right, 'op:GET /reports/export')
  const down = stepGraphFocus('ArrowDown', 'req:REQ-003', layout)
  assert.equal(down, 'req:REQ-010')

  // Hash 保留 ?focus 参数且剥离非 graph 路径查询参数
  assert.equal(
    sanitizeHash('#/projects/p1/batches/b1/graph?focus=fnd%3Af_cp03&token=leak'),
    '#/projects/p1/batches/b1/graph?focus=fnd%3Af_cp03',
  )
  assert.equal(graphFocusParam('#/projects/p1/batches/b1/graph?focus=fnd%3Af_cp03'), 'fnd:f_cp03')
  assert.equal(
    sanitizeHash('#/projects/p1/batches/b1/workbench?token=leak'),
    '#/projects/p1/batches/b1/workbench',
  )
})

// =========================================================================
// 3. P7 GraphPage React 19 渲染、?focus useEffect 防 MD-01、空态与五态实测
// =========================================================================
test('M2-P7 GraphPage 渲染四列 SVG、?focus scrollIntoView Promise 清理零异常、空态与 purged 态', async (t) => {
  const { GraphPage } = await bundleComponent<{
    GraphPage: (p: Record<string, unknown>) => React.ReactNode
  }>('GraphPage.tsx', { './api.ts': apiMod })

  let mode: 'ready' | 'not_ready' | 'no_broken' | 'purged' | 'conflict' = 'ready'
  t.mock.method(globalThis, 'fetch', async () => {
    if (mode === 'conflict')
      return Response.json({ code: 'STATE_CONFLICT', message: 'DRAFT' }, { status: 409 })
    if (mode === 'not_ready')
      return Response.json({
        ...sampleGraph,
        graph_ready: false,
        reason: '本批次未启用轻量图谱',
        nodes: [],
        edges: [],
        broken_links: [],
      })
    if (mode === 'no_broken')
      return Response.json({ ...sampleGraph, nodes: [], edges: [], broken_links: [] })
    if (mode === 'purged')
      return Response.json({
        ...sampleGraph,
        purged: true,
        nodes: sampleGraph.nodes.map((n) => ({ ...n, snippet: null })),
      })
    return Response.json(sampleGraph)
  })

  let focusCalls = 0
  let scrollCalls = 0
  const prevDoc = globalThis.document
  const prevRaf = globalThis.requestAnimationFrame
  const prevCaf = globalThis.cancelAnimationFrame
  globalThis.requestAnimationFrame = (cb: FrameRequestCallback) => {
    cb(0)
    return 1
  }
  globalThis.cancelAnimationFrame = () => {}
  ;(globalThis as unknown as { document: unknown }).document = {
    getElementById(id: string) {
      if (id !== nodeDomId('fnd:f_cp03') && id !== nodeDomId('route:api/report.py:export_report'))
        return null
      return {
        focus() {
          focusCalls++
        },
        scrollIntoView() {
          scrollCalls++
          // Simulate Chromium/DOM Promise return to strictly verify anti-MD-01 safety
          return Promise.resolve()
        },
      }
    },
  }

  try {
    // 1. Success state with ?focus=fnd:f_cp03
    const app = mountComponent(GraphPage, {
      batch: sampleBatch,
      locked: false,
      refresh: () => {},
      epoch: 1,
      setSubmitting: () => {},
      focus: 'fnd:f_cp03',
    })
    await flush()

    const text = collectText(app.tree)
    assert.match(text, /跨层关系图谱/)
    assert.match(text, /未来范围/)
    assert.ok(focusCalls >= 1 && scrollCalls >= 1)
    // Verify solid deterministic & dashed retrieved SVG paths
    const detPath = findNode(
      app.tree,
      (n) => n.type === 'path' && n.props['data-origin'] === 'deterministic',
    )
    const ragPath = findNode(
      app.tree,
      (n) => n.type === 'path' && n.props['data-origin'] === 'retrieved',
    )
    assert.ok(detPath && detPath.props.strokeDasharray === undefined)
    assert.ok(ragPath && ragPath.props.strokeDasharray === '4 3' && ragPath.props.stroke === '#2563EB')
    // Verify D1 jump link in right drawer for focused finding node
    const d1Link = findNode(
      app.tree,
      (n) =>
        n.type === 'a' &&
        n.props.href === '#/projects/p_m2/batches/b_m2_1/workbench/findings/f_cp03/1',
    )
    assert.ok(d1Link)

    // 2. Toggle [仅看断链] with 0 broken links -> honest empty message
    mode = 'no_broken'
    const onlyBrokenInput = findNode(app.tree, (n) => n.type === 'input' && n.props.type === 'checkbox')
    assert.ok(onlyBrokenInput)
    ;(onlyBrokenInput.props.onChange as (e: { target: { checked: boolean } }) => void)({
      target: { checked: true },
    })
    await flush()
    assert.match(collectText(app.tree), /当前筛选无断链（不代表动态全通过）/)

    // 3. Purged state -> shows purged notice & '代码片段已清理'
    mode = 'purged'
    ;(onlyBrokenInput.props.onChange as (e: { target: { checked: boolean } }) => void)({
      target: { checked: false },
    })
    await flush()
    const purgedText = collectText(app.tree)
    assert.match(purgedText, /本批临时代码片段已清理/)
    assert.match(purgedText, /代码片段已清理/)

    // 4. graph_ready=false -> shows reason & settings link
    mode = 'not_ready'
    app.updateProps({
      batch: sampleBatch,
      locked: false,
      refresh: () => {},
      epoch: 2,
      setSubmitting: () => {},
      focus: undefined,
    })
    await flush()
    assert.match(collectText(app.tree), /本批次未启用轻量图谱/)
    assert.ok(findNode(app.tree, (n) => n.type === 'a' && n.props.href === '#/projects/p_m2/settings'))

    // 5. 409 STATE_CONFLICT -> shows workbench return link
    mode = 'conflict'
    app.updateProps({
      batch: sampleBatch,
      locked: false,
      refresh: () => {},
      epoch: 3,
      setSubmitting: () => {},
      focus: undefined,
    })
    await flush()
    assert.match(collectText(app.tree), /409 STATE_CONFLICT/)
    assert.ok(
      findNode(app.tree, (n) => n.type === 'a' && n.props.href === '#/projects/p_m2/batches/b_m2_1/workbench'),
    )

    // Unmount cleanly without throwing TypeError: destroy is not a function
    app.unmount()
  } finally {
    ;(globalThis as unknown as { document: unknown }).document = prevDoc
    globalThis.requestAnimationFrame = prevRaf
    globalThis.cancelAnimationFrame = prevCaf
  }
})

// =========================================================================
// 4. D1 retrieved_chunks & graph jump / D2 code_chunk & embedding disclosure
// =========================================================================
test('M2-D1 展示 retrieved_chunks 仅候选徽章、purged 态与 graph_ready 门控图谱定位', async (t) => {
  const { Workbench } = await bundleComponent<{
    Workbench: (p: Record<string, unknown>) => React.ReactNode
  }>('Workbench.tsx', { './api.ts': apiMod, './search.ts': searchMod })

  let evidenceData: Evidence = {
    finding_id: 'f_cp03',
    checkpoint_id: 'CP-03',
    req_id: 'REQ-003',
    title: '导出报表权限缺口',
    category: 'test_insufficient',
    severity: 'High',
    is_blocking: true,
    verdict: 'insufficient_evidence',
    evidence_source: 'code_rag',
    evidence_scope: '静态+检索',
    location_ref: 'api/report.py:23-25',
    path_valid: true,
    symbol_aligned: true,
    evidence_support: 'unverified_semantic',
    evidence_verified: true,
    next_action: '补充普通用户 403 负向用例',
    requirement: '仅管理员可导出',
    diff: null,
    code_location: 'def export_report():',
    exchange: null,
    attempts_summary: [],
    reviews: [],
    graph_node_id: 'fnd:f_cp03',
    retrieved_chunks: [
      {
        chunk_id: 'chk_01',
        file_path: 'api/report.py',
        symbol_name: 'export_report',
        chunk_kind: 'route_handler',
        start_line: 23,
        end_line: 25,
        score: 0.9125,
        match_mode: 'lexical_ast',
        summary: 'def export_report(user: str = Depends(logged_in)):',
        purged: false,
      },
      {
        chunk_id: 'chk_02',
        file_path: 'service.py',
        symbol_name: 'archive_guard',
        start_line: 12,
        end_line: 20,
        score: 0.78,
        match_mode: 'lexical_ast',
        summary: null,
        purged: true,
      },
    ],
  }

  t.mock.method(globalThis, 'fetch', async (url: string) => {
    if (url.includes('/findings?'))
      return Response.json({ items: [evidenceData], page: 1, page_size: 20, total: 1 })
    if (url.includes('/findings/f_cp03')) return Response.json(evidenceData)
    if (url.includes('/report'))
      return Response.json({
        batch_id: 'b_m2_1',
        report_revision: 1,
        delivery_recommendation: 'CONDITIONAL',
        delivery_reasons: ['待核'],
        entries: [evidenceData],
      })
    return Response.json({})
  })

  const prevDoc = globalThis.document
  ;(globalThis as unknown as { document: unknown }).document = {
    addEventListener() {},
    removeEventListener() {},
  }
  try {
    const app = mountComponent(Workbench, {
      batch: sampleBatch,
      locked: false,
      refresh: () => {},
      epoch: 1,
      setSubmitting: () => {},
      initial: 'f_cp03',
      initialPage: 1,
    })
    await flush()
    const text = collectText(app.tree)
    assert.match(text, /Code RAG 命中代码片段/)
    assert.match(text, /仅候选参考，不作终裁/)
    assert.match(text, /api\/report\.py:23-25/)
    assert.match(text, /0\.91/)
    assert.match(text, /代码片段已清理/)
    const jump = findNode(
      app.tree,
      (n) =>
        n.type === 'a' &&
        n.props.href === '#/projects/p_m2/batches/b_m2_1/graph?focus=fnd%3Af_cp03',
    )
    assert.ok(jump)

    // When graph_ready=false and retrieved_chunks=[], jump button & RAG block are hidden
    evidenceData = { ...evidenceData, retrieved_chunks: [] }
    app.updateProps({
      batch: { ...sampleBatch, graph_ready: false },
      locked: false,
      refresh: () => {},
      epoch: 2,
      setSubmitting: () => {},
      initial: 'f_cp03',
      initialPage: 1,
    })
    await flush()
    const hiddenText = collectText(app.tree)
    assert.doesNotMatch(hiddenText, /Code RAG 命中代码片段/)
    assert.equal(
      findNode(app.tree, (n) => n.type === 'a' && String(n.props.href ?? '').includes('/graph?focus=')),
      null,
    )
    app.unmount()
  } finally {
    ;(globalThis as unknown as { document: unknown }).document = prevDoc
  }
})

test('M2-D2 识别 code_chunk 分类与 embedding 接收方披露，改用确定性保留本地检索与图谱说明', async (t) => {
  const { Privacy } = await bundleComponent<{
    Privacy: (p: Record<string, unknown>) => React.ReactNode
  }>('Privacy.tsx', { './api.ts': apiMod })

  const privacyBatch: BatchDetail = {
    ...sampleBatch,
    status: 'WAITING_PRIVACY',
    routing: {
      revision: 2,
      routes: { ...emptyRoutes, embedding: 'm_ext_emb', alignment: 'm_cli' },
      effective: { ...emptyRoutes, embedding: 'm_ext_emb', alignment: 'm_cli' },
      active_nodes: ['embedding', 'alignment'],
    },
  }
  const preview: Preview = {
    payload_digest: 'sha256:m2digest',
    receivers: [
      {
        host: 'api.example.invalid',
        model: 'text-embedding-3-small',
        nodes: ['embedding'],
        ai_profile_id: 'm_ext_emb',
      },
      {
        host: 'cli:gemini',
        model: 'gemini-2.5-pro',
        nodes: ['alignment'],
        ai_profile_id: 'm_cli',
      },
    ],
    categories: ['requirement', 'code_chunk'],
    fragments: 4,
    filtered: 1,
    payload: {
      items: [{ category: 'code_chunk', file_path: 'api/report.py' }],
      page: 1,
      page_size: 20,
      total: 1,
    },
  }
  assert.equal(disclosed(preview, privacyBatch), true)
  assert.equal(canAllow(preview, privacyBatch), true)
  // Missing embedding receiver fails disclosure gate
  assert.equal(
    canAllow({ ...preview, receivers: preview.receivers.slice(1) }, privacyBatch),
    false,
  )

  t.mock.method(globalThis, 'fetch', async () => Response.json(preview))
  const app = mountComponent(Privacy, {
    batch: privacyBatch,
    locked: false,
    refresh: () => {},
    epoch: 1,
    setSubmitting: () => {},
  })
  await flush()
  const text = collectText(app.tree)
  assert.match(text, /code_chunk（脱敏代码分块）/)
  assert.match(text, /embedding · 外部向量化/)
  assert.match(text, /零外部模型与零外部 embedding/)
  app.unmount()
})

// =========================================================================
// 5. P8 Evaluation E2/E3 & m2_metrics
// =========================================================================
test('M2-P8 六档 E0-static..E3（无 E4），E2/E3 模型准入、共同集可比与 m2_metrics 零分母不适用', async (t) => {
  assert.deepEqual(experiments, ['E0-static', 'E0', 'E1', 'E1b', 'E2', 'E3'])
  assert.equal(experiments.includes('E4' as never), false)

  // E2/E3 支持 BYOM 和受信 CLI，严格离线仅允许本机回环 BYOM
  assert.ok(runInput('E2', false, 'm_cli', [cliProfile, localEmb]))
  assert.ok(runInput('E3', false, 'm_cli', [cliProfile, localEmb]))
  assert.equal(runInput('E2', true, 'm_cli', [cliProfile, localEmb]), null)
  assert.equal(runInput('E3', true, 'm_ext_emb', [extEmb]), null)
  assert.ok(runInput('E3', true, 'm_local_emb', [localEmb]))

  const makeRun = (exp: Run['experiment'], extra: Partial<Run> = {}): Run =>
    ({
      run_id: 'r_' + exp,
      batch_id: 'b_' + exp,
      status: 'REPORT_READY',
      suite: 'demo-report-app',
      experiment: exp,
      created_at: '2026-12-25T00:00:00Z',
      comparable: true,
      reason: null,
      security_pass: true,
      metrics: { checkpoint_coverage: 1, verdict_accuracy: 0.9 },
      common_metrics: { checkpoint_coverage: 1, verdict_accuracy: 0.9 },
      experiment_snapshot_json: {
        dataset_version: exp === 'E2' || exp === 'E3' ? 'v-m2' : 'v-base',
        scoring_version: '1',
        rule_version: 's2.1',
        scope: exp === 'E0-static' ? 'static_only' : 'dynamic',
      },
      ...extra,
    }) as Run

  const e2 = makeRun('E2', {
    m2_metrics: {
      cross_file_recall_at_k: 1.0,
      broken_link_precision: null,
      broken_link_recall: null,
      rag_fp_suppression_rate: 0.5,
    },
    m2_breakdown: {
      cross_file_recall_at_k: { numerator: 1, denominator: 1 },
      broken_link_precision: { numerator: 0, denominator: 0 },
      broken_link_recall: { numerator: 0, denominator: 0 },
      rag_fp_suppression_rate: { numerator: 1, denominator: 2 },
    },
  })
  const e3 = makeRun('E3', {
    m2_metrics: {
      cross_file_recall_at_k: 1.0,
      broken_link_precision: 1.0,
      broken_link_recall: 1.0,
      rag_fp_suppression_rate: 1.0,
    },
    m2_breakdown: {
      cross_file_recall_at_k: { numerator: 1, denominator: 1 },
      broken_link_precision: { numerator: 2, denominator: 2 },
      broken_link_recall: { numerator: 2, denominator: 2 },
      rag_fp_suppression_rate: { numerator: 2, denominator: 2 },
    },
  })

  assert.equal(m2MetricKeys.length, 4)
  assert.equal(displayM2Metric(e2, 'cross_file_recall_at_k'), '100.00% (1/1)')
  assert.equal(displayM2Metric(e2, 'broken_link_precision'), '不适用 (0/0)')
  assert.equal(displayM2Metric(e2, 'broken_link_recall'), '不适用 (0/0)')
  assert.equal(displayM2Metric(e2, 'rag_fp_suppression_rate'), '50.00% (1/2)')
  assert.equal(displayM2Metric(e3, 'broken_link_precision'), '100.00% (2/2)')
  assert.equal(displayM2Metric(makeRun('E1b'), 'cross_file_recall_at_k'), '暂无数据')

  // E2 先选入对照后，E0/E1/E1b/E3 均可加入同一共同集队列
  const picks: Partial<Record<Run['experiment'], Run>> = { E2: e2 }
  for (const r of [makeRun('E0-static'), makeRun('E0'), makeRun('E1'), makeRun('E1b'), e3]) {
    assert.equal(canCompare(picks, r), true)
    assert.ok(cohort(r))
    picks[r.experiment] = r
  }
  assert.deepEqual(Object.keys(picks).sort(), ['E0', 'E0-static', 'E1', 'E1b', 'E2', 'E3'])

  // OP-32 / OP-33 E3 传参验证
  const calls: string[] = []
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    calls.push(init.method + ' ' + url)
    if (init.method === 'POST') {
      assert.ok(new Headers(init.headers).get('Idempotency-Key'))
      assert.equal(JSON.parse(String(init.body)).experiment, 'E3')
      return Response.json({ run_id: 'r_e3', batch_id: 'b_e3', status: 'STATIC_SCANNING' }, { status: 202 })
    }
    return Response.json({ items: [e3], page: 1, page_size: 20, total: 1 })
  })
  const accepted = await api.startRun(runInput('E3', false, 'm_cli', [cliProfile])!, new Intent())
  assert.equal(accepted.run_id, 'r_e3')
  const list = await api.runs({ experiment: 'E3' })
  assert.equal(list.items[0].m2_metrics?.broken_link_recall, 1.0)
  assert.deepEqual(calls, ['POST /api/v1/eval/runs', 'GET /api/v1/eval/runs?experiment=E3'])
})

// =========================================================================
// 6. D4 QuickSearch Graph Entry & 404/403 Cleanup
// =========================================================================
test('M2-D4 内存索引含图谱条目与 graph_ready 状态，404 自动移除，失权立即清空', async (t) => {
  const store = new SearchIndex()
  store.projects([
    {
      project_id: 'p_m2',
      name: 'Demo M2',
      version_ref: 'v2',
      mode: 'whitebox',
      environment: 'local',
      strict_offline: false,
      latest_batch: {
        batch_id: 'b_m2_1',
        version_ref: 'v2',
        status: 'REPORT_READY',
        version: 5,
        report_revision: 1,
        counts: sampleBatch.counts,
        delivery_recommendation: 'CONDITIONAL',
      },
    } as ProjectRow,
  ])
  assert.equal(store.match('图谱')[0].href, '#/projects/p_m2/batches/b_m2_1/graph')

  store.batch({ ...sampleBatch, graph_ready: true } as Batch)
  const readyHit = store.match('图谱 b_m2_1')[0]
  assert.equal(readyHit.kind, '图谱')
  assert.match(readyHit.hint, /图谱就绪/)
  assert.equal(readyHit.href, '#/projects/p_m2/batches/b_m2_1/graph')

  store.graphStatus('b_m2_1', false)
  assert.match(store.match('图谱 b_m2_1')[0].hint, /图谱未就绪/)

  // 404 移除批次同步清理图谱条目
  store.remove('batches', 'b_m2_1')
  assert.equal(store.match('图谱').length, 0)

  // 全局 index 在 OP-31 返 404 时移除，在 403 时立即清空并锁定
  searchMod.index.clear()
  searchMod.index.batch(sampleBatch)
  assert.equal(searchMod.index.match('图谱').length, 1)
  t.mock.method(globalThis, 'fetch', async () =>
    Response.json({ code: 'NOT_FOUND', message: 'gone' }, { status: 404 }),
  )
  await assert.rejects(api.graph('b_m2_1'), ApiError)
  assert.equal(searchMod.index.match('图谱').length, 0)

  // Keep 403 test last since it aborts the shared module authSignal.
  searchMod.index.batch(sampleBatch)
  t.mock.method(globalThis, 'fetch', async () => new Response('', { status: 403 }))
  await assert.rejects(api.graph('b_m2_1'), ApiError)
  assert.equal(searchMod.index.match('').length, 0)
})
