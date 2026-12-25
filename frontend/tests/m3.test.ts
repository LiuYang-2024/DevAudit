import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { createRequire } from 'node:module'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { build } from 'esbuild'
import { api, ApiError, Intent } from '../src/api.ts'
import * as apiMod from '../src/api.ts'
import {
  capabilities,
  conflicts,
  draft,
  normalizeCrossVerify,
  normalizeE2E,
  serialize,
  supportsCrossVerify,
  supportsE2E,
  supportsLinter,
  validate,
} from '../src/domain.ts'
import {
  crossVerifyConflict,
  crossVerifyRoutePreview,
  emptyRoutes,
  fallbackCrossVerifyRoutes,
  routeCompatible,
} from '../src/routing.ts'
import { canAllow } from '../src/batchState.ts'
import { e2eScope, initialDraft, planInput, resumeBody, validE2E } from '../src/planState.ts'
import { submitGate } from '../src/recovery.ts'
import {
  canCompare,
  cohort,
  displayCalls,
  displayM3Metric,
  displayM3StageDurations,
  displayTokens,
  displayTokensPerExtra,
  experiments,
  m3MetricKeys,
  runInput,
} from '../src/evaluation.ts'
import type {
  BatchDetail,
  Case,
  Config,
  Evidence,
  Plan,
  Preview,
  Profile,
  Routing,
  Run,
} from '../src/types.ts'

// --- Strict React 19 hook runner (anti-MD-01: throws on non-function cleanup) ---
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

interface MockDialog {
  open: boolean
  showModalCount: number
  closeCount: number
  showModal: () => void
  close: () => void
}

function mountComponent(
  Component: (props: Record<string, unknown>) => React.ReactNode,
  props: Record<string, unknown>,
  hooksOut?: { dialogs?: MockDialog[]; buttons?: { focusCount: number }[] },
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
        useSyncExternalStore(
          subscribe: (cb: () => void) => () => void,
          getSnapshot: () => unknown,
        ) {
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
    const refObj = el.props?.ref as { current: unknown } | undefined
    if (refObj && typeof refObj === 'object' && 'current' in refObj && !refObj.current) {
      if (el.type === 'dialog') {
        const dlg: MockDialog = {
          open: false,
          showModalCount: 0,
          closeCount: 0,
          showModal() {
            dlg.open = true
            dlg.showModalCount++
          },
          close() {
            dlg.open = false
            dlg.closeCount++
          },
        }
        refObj.current = dlg
        hooksOut?.dialogs?.push(dlg)
      } else {
        const btn = {
          focusCount: 0,
          focus() {
            btn.focusCount++
          },
        }
        refObj.current = btn
        hooksOut?.buttons?.push(btn)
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

const flush = () => new Promise((r) => setTimeout(r, 20))

// --- Shared M3 fixtures ---
const extModel: Profile = {
  id: 'm_ext',
  label: 'gemini-cloud',
  provider_mode: 'byom_api',
  base_url: 'https://api.example.invalid/v1',
  model_name: 'gemini-2.5-pro',
  declared_strict_local: false,
  secret_mask: '***',
  last_check_at: null,
  last_check_status: null,
  capability_tags: [],
}
const localModelProfile: Profile = {
  id: 'm_local',
  label: 'ollama-local',
  provider_mode: 'byom_api',
  base_url: 'http://127.0.0.1:11434',
  model_name: 'qwen2.5-coder',
  declared_strict_local: true,
  is_default: true,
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
  secret_mask: null,
  last_check_at: null,
  last_check_status: null,
  capability_tags: [],
}
const disabledProfile: Profile = {
  id: 'm_off',
  label: 'skip-node',
  provider_mode: 'disabled',
  secret_mask: null,
  last_check_at: null,
  last_check_status: null,
  capability_tags: [],
}
const baseConfig: Config = {
  name: 'demo-m3',
  version_ref: 'v3',
  mode: 'whitebox',
  environment: 'local',
  source_dir: './src',
  openapi_ref: './openapi.json',
  requirements_path: './req.md',
  base_url: 'http://127.0.0.1:8000',
  allowed_methods: ['GET'],
  ai_provider_mode: 'byom_api',
  ai_profile_id: 'm_local',
}
const waitingBatch: BatchDetail = {
  batch_id: 'b_m3_1',
  project_id: 'p_m3',
  version_ref: 'v3',
  mode: 'whitebox',
  environment: 'local',
  target_base_url: 'http://127.0.0.1:8000',
  execution_scope: null,
  cancel_requested: false,
  status: 'WAITING_HUMAN',
  version: 4,
  plan_revision: 1,
  plan_digest: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
  report_revision: 0,
  build_consistency: 'verified_match',
  contract_consistency: 'verified_match',
  counts: { pass: 2, fail_confirmed: 1, needs_human_review: 1, insufficient_evidence: 0 },
  error_code: null,
  readonly_export_eligible: true,
  m3_config: { linter_enabled: true, e2e_enabled: true, cross_verify_enabled: true },
  e2e_available: true,
}
const sampleCase: Case = {
  case_id: 'c_get_reports',
  method: 'GET',
  path: '/reports',
  role: 'normal_user',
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
  linked_req_version: 'v3',
  overrides_requirement_expectation: false,
  yaml_raw: 'method: GET',
}

// =========================================================================
// 1. P2 M3 Config validation, serialization, capabilities & M2QA-01 draft retention
// =========================================================================
test('M3-P2 默认全关、约束校验（blackbox/static_only/prod/disabled/范围/SSRF）与能力预览汇总', () => {
  const legacy = draft(baseConfig)
  assert.equal(legacy.linter_enabled, false)
  assert.deepEqual(legacy.e2e_config, {
    enabled: false,
    routes: [],
    login_flow: null,
    capture_screenshots: true,
    timeout_sec: 15,
  })
  assert.deepEqual(legacy.cross_verify_config, {
    enabled: false,
    independent_prompt: true,
    max_candidates: 16,
  })
  assert.deepEqual(serialize(legacy), { ...legacy, sample_vars: {} })

  assert.equal(supportsLinter(baseConfig), true)
  assert.equal(supportsLinter({ ...baseConfig, mode: 'blackbox' }), false)
  assert.equal(supportsE2E({ mode: 'static_only' }), false)
  assert.equal(supportsCrossVerify({ ai_provider_mode: 'disabled' }), false)

  // linter_enabled without path or in blackbox
  assert.ok(
    validate({ ...baseConfig, linter_enabled: true }, [], [localModelProfile]).some(
      (i) => i.field === 'linter_config_path',
    ),
  )
  assert.ok(
    validate(
      { ...baseConfig, linter_config_path: '../escape/.importlinter' },
      [],
      [localModelProfile],
    ).some((i) => i.field === 'linter_config_path'),
  )
  assert.equal(
    serialize({ ...baseConfig, mode: 'blackbox', linter_config_path: './.importlinter', linter_enabled: true })
      .linter_enabled,
    false,
  )
  assert.equal(
    serialize({ ...baseConfig, linter_config_path: null, frontend_url: null }).linter_config_path,
    null,
  )

  // frontend_url SSRF / non-loopback rejection
  assert.ok(
    validate(
      { ...baseConfig, frontend_url: 'http://169.254.169.254/latest' },
      [],
      [localModelProfile],
    ).some((i) => i.field === 'frontend_url'),
  )
  assert.ok(
    conflicts(
      { ...baseConfig, strict_offline: true, frontend_url: 'https://example.invalid' },
      localModelProfile,
    ).some((i) => i.field === 'frontend_url'),
  )

  // e2e_config: timeout 5..60, routes <= 8, prod disables login_flow, pass_field_selector required
  const badE2E: Config = {
    ...baseConfig,
    e2e_config: {
      enabled: true,
      timeout_sec: 3,
      routes: Array.from({ length: 9 }, (_, i) => ({ path: i === 0 ? 'no-slash' : '/ui/' + i })),
      login_flow: {
        login_path: '/ui/login',
        role: 'normal_user',
        username_selector: '#u',
        pass_field_selector: '',
        submit_selector: '#s',
      },
    },
  }
  const e2eIssues = validate(badE2E, [], [localModelProfile])
  assert.ok(e2eIssues.some((i) => i.field === 'e2e_timeout_sec'))
  assert.ok(e2eIssues.some((i) => i.field === 'e2e_routes'))
  assert.ok(e2eIssues.some((i) => i.field === 'e2e_route_0'))
  assert.ok(e2eIssues.some((i) => i.field === 'e2e_pass_field_selector'))

  const prodWithLogin: Config = {
    ...baseConfig,
    environment: 'prod',
    confirm_prod: true,
    e2e_config: {
      enabled: true,
      routes: [{ path: '/ui/reports' }],
      login_flow: {
        login_path: '/ui/login',
        role: 'normal_user',
        username_selector: '#u',
        pass_field_selector: '#p',
        submit_selector: '#s',
      },
    },
  }
  assert.ok(validate(prodWithLogin, [], [localModelProfile]).some((i) => i.field === 'e2e_login_enabled'))
  assert.equal(serialize(prodWithLogin).e2e_config?.login_flow, null)

  // cross_verify_config: disabled ai_provider_mode & max_candidates 1..32
  assert.ok(
    validate(
      {
        ...baseConfig,
        ai_provider_mode: 'disabled',
        ai_profile_id: null,
        cross_verify_config: { enabled: true, max_candidates: 40 },
      },
      [],
      [],
    ).some((i) => i.field === 'cross_verify_enabled'),
  )
  assert.equal(normalizeE2E({ timeout_sec: 999 }).timeout_sec, 15)
  assert.equal(normalizeCrossVerify({ max_candidates: 999 }).max_candidates, 16)

  // Capabilities preview summarizes all 3 M3 toggles
  const enabledCfg: Config = {
    ...baseConfig,
    linter_config_path: './.importlinter',
    linter_enabled: true,
    frontend_url: 'http://127.0.0.1:8000',
    e2e_config: {
      enabled: true,
      routes: [{ path: '/ui/reports', label: '报表', role: 'normal_user', requires_auth: true }],
      login_flow: {
        login_path: '/ui/login',
        role: 'normal_user',
        username_selector: '#login-user',
        pass_field_selector: '#login-pass',
        submit_selector: '#login-submit',
      },
    },
    cross_verify_config: { enabled: true, independent_prompt: true, max_candidates: 16 },
  }
  assert.deepEqual(validate(enabledCfg, [], [localModelProfile]), [])
  const cap = capabilities(enabledCfg, true, true)
  assert.ok(cap.can.some((s) => s.includes('目标分层检查')))
  assert.ok(cap.can.some((s) => s.includes('Playwright 前端 E2E')))
  assert.ok(cap.can.some((s) => s.includes('多 Agent 交叉复核')))
})

test('M3-P2 cross_verify 严格离线冲突快捷回退与 409 重读 100% 保留未保存的 M3 草稿（防 M2QA-01）', async (t) => {
  const { ProjectEditor } = await bundleComponent<{
    ProjectEditor: (p: Record<string, unknown>) => React.ReactNode
  }>('ProjectEditor.tsx')

  const profiles = [extModel, localModelProfile, cliProfile, disabledProfile]
  let serverRouting: Routing = {
    revision: 2,
    routes: { ...emptyRoutes, cross_verify: 'm_ext' },
    effective: { ...emptyRoutes, alignment: 'm_local', cross_verify: 'm_ext' },
    active_nodes: ['alignment', 'cross_verify'],
  }
  assert.deepEqual(crossVerifyConflict({ strict_offline: true }, serverRouting, profiles), {
    profileId: 'm_ext',
    label: 'gemini-cloud',
  })
  assert.match(
    crossVerifyRoutePreview(baseConfig, serverRouting, profiles),
    /gemini-2\.5-pro/,
  )
  assert.deepEqual(fallbackCrossVerifyRoutes(serverRouting), {
    embedding: null,
    alignment: null,
    test_gen: null,
    cross_verify: null,
  })

  let op14Calls = 0
  let op03Calls = 0
  let savedConfig: Config | null = null
  t.mock.method(globalThis, 'fetch', async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    if (url.startsWith('/api/v1/ai-profiles')) {
      return Response.json({ items: profiles, page: 1, page_size: 20, total: profiles.length })
    }
    if (url === '/api/v1/projects/p_m3' && method === 'GET') {
      op03Calls++
      return Response.json({
        project_id: 'p_m3',
        config: baseConfig,
        routing: serverRouting,
        warnings: [],
      })
    }
    if (url === '/api/v1/ai-routing' && method === 'PUT') {
      op14Calls++
      const req = JSON.parse(String(init?.body))
      if (op14Calls === 1) {
        // First click hits 409 STATE_CONFLICT -> must reload ONLY routing, keep all M3 drafts!
        serverRouting = { ...serverRouting, revision: 5 }
        return Response.json({ code: 'STATE_CONFLICT', message: 'revision changed' }, { status: 409 })
      }
      assert.equal(req.expected_revision, 5)
      assert.equal(req.routes.cross_verify, null)
      serverRouting = {
        revision: 6,
        routes: req.routes,
        effective: { ...req.routes, alignment: 'm_local', cross_verify: 'm_local' },
        active_nodes: ['alignment', 'cross_verify'],
      }
      return Response.json(serverRouting)
    }
    if (url === '/api/v1/projects/p_m3/inputs' && method === 'PUT') {
      savedConfig = JSON.parse(String(init?.body)) as Config
      return Response.json({
        project_id: 'p_m3',
        config: savedConfig,
        routing: serverRouting,
        warnings: [],
      })
    }
    throw new Error('Unexpected fetch: ' + method + ' ' + url)
  })

  const app = mountComponent(ProjectEditor, { id: 'p_m3' })
  await flush()

  // Step 0: enable strict_offline
  const offlineLabel = findNode(
    app.tree,
    (n) => n.type === 'label' && collectText(n).includes('严格离线'),
  )
  const offlineInput = findNode(
    offlineLabel,
    (n) => n.type === 'input' && n.props.type === 'checkbox',
  )
  ;(offlineInput!.props.onChange as (e: { target: { checked: boolean } }) => void)({
    target: { checked: true },
  })

  // Step 1: set linter_config_path & frontend_url
  ;(
    findNode(app.tree, (n) => n.type === 'button' && collectText(n).includes('材料与运行'))!.props
      .onClick as () => void
  )()
  const linterPath = findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'linter_config_path')
  const feUrl = findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'frontend_url')
  assert.ok(linterPath && feUrl)
  ;(linterPath.props.onChange as (e: { target: { value: string } }) => void)({
    target: { value: './.importlinter' },
  })
  ;(feUrl.props.onChange as (e: { target: { value: string } }) => void)({
    target: { value: 'http://127.0.0.1:8000' },
  })

  // Step 2: enable linter, e2e + add route, cross_verify (max_candidates=12)
  ;(
    findNode(app.tree, (n) => n.type === 'button' && collectText(n).includes('策略与核对'))!.props
      .onClick as () => void
  )()
  ;(
    findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'linter_enabled')!.props
      .onChange as (e: { target: { checked: boolean } }) => void
  )({ target: { checked: true } })
  ;(
    findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'e2e_enabled')!.props
      .onChange as (e: { target: { checked: boolean } }) => void
  )({ target: { checked: true } })
  ;(
    findNode(app.tree, (n) => n.type === 'button' && n.props.id === 'e2e_add_route')!.props
      .onClick as () => void
  )()
  ;(
    findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'e2e_route_0')!.props
      .onChange as (e: { target: { value: string } }) => void
  )({ target: { value: '/ui/reports' } })
  ;(
    findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'cross_verify_enabled')!.props
      .onChange as (e: { target: { checked: boolean } }) => void
  )({ target: { checked: true } })
  ;(
    findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'cross_verify_max_candidates')!
      .props.onChange as (e: { target: { value: string } }) => void
  )({ target: { value: '12' } })

  // Click #cross-verify-fallback -> hits 409 -> reloads routing rev 5 WITHOUT wiping M3 draft!
  const fbBtn = () =>
    findNode(app.tree, (n) => n.type === 'button' && n.props.id === 'cross-verify-fallback')
  assert.ok(fbBtn())
  ;(fbBtn()!.props.onClick as () => void)()
  await flush()
  assert.equal(op14Calls, 1)
  assert.equal(op03Calls, 2)
  assert.match(collectText(app.tree), /409 STATE_CONFLICT/)
  assert.equal(
    findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'linter_enabled')?.props.checked,
    true,
  )
  assert.equal(
    findNode(app.tree, (n) => n.type === 'input' && n.props.id === 'cross_verify_max_candidates')
      ?.props.value,
    12,
  )

  // Click #cross-verify-fallback again with fresh rev 5 -> succeeds & preserves ALL drafts -> OP-04 save!
  ;(fbBtn()!.props.onClick as () => void)()
  await flush()
  assert.equal(op14Calls, 2)
  assert.equal(fbBtn(), null)
  assert.match(collectText(app.tree), /已解除外部 cross_verify 绑定/)

  const saveBtn = findNode(
    app.tree,
    (n) =>
      n.type === 'button' &&
      n.props.className === 'primary' &&
      collectText(n).includes('保存配置'),
  )
  assert.ok(saveBtn && !saveBtn.props.disabled)
  ;(saveBtn.props.onClick as () => void)()
  await flush()

  assert.ok(savedConfig)
  const saved = savedConfig as Config
  assert.equal(saved.strict_offline, true)
  assert.equal(saved.linter_config_path, './.importlinter')
  assert.equal(saved.linter_enabled, true)
  assert.equal(saved.frontend_url, 'http://127.0.0.1:8000')
  assert.equal(saved.e2e_config?.enabled, true)
  assert.equal(saved.e2e_config?.routes?.[0].path, '/ui/reports')
  assert.deepEqual(saved.cross_verify_config, {
    enabled: true,
    independent_prompt: true,
    max_candidates: 12,
  })
  app.unmount()
})

// =========================================================================
// 2. P3 RoutingPanel & D2 Privacy cross_verify / linter_summary disclosure
// =========================================================================
test('M3-P3 RoutingPanel 点亮 cross_verify「M3 生效」徽章并支持独立模型、继承与 disabled 跳过', async (t) => {
  const { RoutingPanel } = await bundleComponent<{
    RoutingPanel: (p: Record<string, unknown>) => React.ReactNode
  }>('RoutingPanel.tsx', { './api.ts': apiMod })

  assert.equal(routeCompatible('cross_verify', cliProfile, false), true)
  assert.equal(routeCompatible('cross_verify', cliProfile, true), false)
  assert.equal(routeCompatible('cross_verify', disabledProfile, true), true)
  assert.equal(routeCompatible('cross_verify', localModelProfile, true), true)

  t.mock.method(globalThis, 'fetch', async () =>
    Response.json({
      project_id: 'p_m3',
      config: { ...baseConfig, cross_verify_config: { enabled: true } },
      routing: {
        revision: 3,
        routes: { ...emptyRoutes, cross_verify: 'm_off' },
        effective: { ...emptyRoutes, alignment: 'm_local', cross_verify: null },
        active_nodes: ['alignment'],
      },
      warnings: [],
    }),
  )

  const app = mountComponent(RoutingPanel, {
    project: 'p_m3',
    profiles: [localModelProfile, extModel, cliProfile, disabledProfile],
    restricted: false,
    locked: false,
  })
  await flush()
  const text = collectText(app.tree)
  assert.match(text, /cross_verify/)
  assert.match(text, /M3 生效/)
  assert.match(text, /显式跳过（disabled）/)
  app.unmount()
})

test('M3-D2 Privacy 披露 cross_verify 节点、linter_summary 与预冻结不变声明，确定性降级保留分层与 E2E', async (t) => {
  const { Privacy } = await bundleComponent<{
    Privacy: (p: Record<string, unknown>) => React.ReactNode
  }>('Privacy.tsx', { './api.ts': apiMod })

  const privacyBatch: BatchDetail = {
    ...waitingBatch,
    status: 'WAITING_PRIVACY',
    routing: {
      revision: 4,
      routes: { ...emptyRoutes, alignment: 'm_ext', cross_verify: 'm_cli' },
      effective: { ...emptyRoutes, alignment: 'm_ext', cross_verify: 'm_cli' },
      active_nodes: ['alignment', 'cross_verify'],
    },
  }
  const preview: Preview = {
    payload_digest: 'sha256:m3frozen',
    receivers: [
      {
        host: 'api.example.invalid',
        model: 'gemini-2.5-pro',
        nodes: ['alignment'],
        ai_profile_id: 'm_ext',
      },
      {
        host: 'cli:gemini',
        model: 'gemini-2.5-pro',
        nodes: ['cross_verify'],
        ai_profile_id: 'm_cli',
      },
    ],
    categories: ['requirement', 'contract', 'linter_summary'],
    fragments: 6,
    filtered: 0,
    payload: {
      items: [{ category: 'linter_summary', contract: 'no_direct_repo' }],
      page: 1,
      page_size: 20,
      total: 1,
    },
  }
  assert.equal(canAllow(preview, privacyBatch), true)
  // Missing cross_verify receiver must block allow_once
  assert.equal(
    canAllow({ ...preview, receivers: preview.receivers.slice(0, 1) }, privacyBatch),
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
  assert.match(text, /cross_verify · 独立盲审复核/)
  assert.match(text, /linter_summary（脱敏分层摘要）/)
  assert.match(text, /已预冻结，执行中不改包体/)
  assert.match(text, /外部出站 = 0/)
  assert.match(text, /目标分层检查/)
  assert.match(text, /Playwright E2E/)
  app.unmount()
})

// =========================================================================
// 3. P5 Playwright E2E approval card, graceful degradation & confirm_e2e
// =========================================================================
test('M3-P5 planState 与 recovery：E2E 探针校验、confirm_e2e 一致性、静态不带开关与 D3 重读校验', async (t) => {
  const e2ePlan: Plan = {
    batch_id: waitingBatch.batch_id,
    version: waitingBatch.version,
    plan_revision: waitingBatch.plan_revision,
    plan_digest: waitingBatch.plan_digest!,
    readonly_export_eligible: true,
    cases: [sampleCase],
    e2e: {
      available: true,
      enabled: true,
      target_url: 'http://127.0.0.1:8000',
      max_probes: 10,
      e2e_digest: 'bbbbbbbbbbbbbbbb',
      reason: null,
      probes: [
        {
          probe_id: 'e2e_login_normal_user',
          kind: 'login_check',
          label: '登录主流程验证（normal_user）',
          path: '/ui/login',
          role: 'normal_user',
          is_mutating: false,
          selected: true,
        },
        {
          probe_id: 'e2e_route_ui_reports',
          kind: 'route_render',
          label: '报表列表页渲染（normal_user）',
          path: '/ui/reports',
          role: 'normal_user',
          is_mutating: false,
          selected: true,
        },
      ],
    },
  }
  const drafts = initialDraft(waitingBatch, e2ePlan)
  assert.equal(e2eScope(waitingBatch, e2ePlan).reason, '')
  assert.equal(validE2E(waitingBatch, e2ePlan), true)

  const body = planInput(waitingBatch, e2ePlan, drafts, false, false, true, [
    'e2e_login_normal_user',
  ])
  assert.equal(body.e2e_enabled, true)
  assert.deepEqual(body.e2e_probe_ids, ['e2e_login_normal_user'])

  // Reject mutating probe or prod login_check
  assert.throws(() =>
    planInput(
      { ...waitingBatch, environment: 'prod' },
      e2ePlan,
      drafts,
      false,
      false,
      true,
      ['e2e_login_normal_user'],
    ),
  )
  assert.throws(() =>
    planInput(waitingBatch, e2ePlan, drafts, false, false, true, ['unknown_probe']),
  )

  // confirm_e2e must match e2e.enabled on run_dynamic; omitted on static_only_report
  assert.equal(resumeBody(waitingBatch, e2ePlan, false, false, false, false), null)
  assert.deepEqual(resumeBody(waitingBatch, e2ePlan, false, false, false, true), {
    action: 'run_dynamic',
    expected_version: 4,
    expected_plan_revision: 1,
    plan_digest: waitingBatch.plan_digest,
    confirm_e2e: true,
    confirm_mutating: false,
  })
  const staticBody = resumeBody(waitingBatch, e2ePlan, true, false, false, true)
  assert.deepEqual(staticBody, { action: 'static_only_report', expected_version: 4 })
  assert.equal('confirm_e2e' in staticBody!, false)

  // D3 SECRET_REAUTH_REQUIRED -> refills role -> if plan.e2e.enabled changed -> 409 PLAN_MODIFIED
  t.mock.method(globalThis, 'fetch', async (url: string) => {
    if (url.endsWith('/resume')) {
      return Response.json(
        { code: 'SECRET_REAUTH_REQUIRED', scope: 'target', roles: ['normal_user'] },
        { status: 409 },
      )
    }
    if (url.endsWith('/test-cases')) {
      return Response.json({ ...e2ePlan, e2e: { ...e2ePlan.e2e!, enabled: false } })
    }
    return Response.json(waitingBatch)
  })
  await assert.rejects(
    submitGate(
      waitingBatch,
      resumeBody(waitingBatch, e2ePlan, false, false, false, true)!,
      new Intent(),
      async (binding) => {
        assert.deepEqual(binding, {
          scope: 'target',
          batch_id: waitingBatch.batch_id,
          roles: ['normal_user'],
        })
        return true
      },
      new AbortController().signal,
    ),
    (e: ApiError) => e.problem.code === 'PLAN_MODIFIED',
  )
})

test('M3-P5 PlanPage 缺失 Playwright 灰态降级不阻断 API 保存执行；就绪态支持探针勾选与 confirm_e2e 核准', async (t) => {
  const { PlanPage } = await bundleComponent<{
    PlanPage: (p: Record<string, unknown>) => React.ReactNode
  }>('PlanPage.tsx', { './api.ts': apiMod })

  // Case A: Playwright unavailable -> shows install guide, API save & run remain enabled!
  const missingPlan: Plan = {
    batch_id: waitingBatch.batch_id,
    version: waitingBatch.version,
    plan_revision: 1,
    plan_digest: waitingBatch.plan_digest!,
    readonly_export_eligible: true,
    cases: [sampleCase],
    e2e: {
      available: false,
      enabled: false,
      target_url: 'http://127.0.0.1:8000',
      max_probes: 10,
      e2e_digest: null,
      reason: '未检测到 playwright 或 Chromium 内核，已自动跳过 E2E。',
      probes: [],
    },
  }
  let resumedBody: unknown = null
  const fetchMock = t.mock.method(globalThis, 'fetch', async (url: string, init?: RequestInit) => {
    if (url.endsWith('/test-cases') && (!init?.method || init.method === 'GET'))
      return Response.json(missingPlan)
    if (url.endsWith('/resume') && init?.method === 'POST') {
      resumedBody = JSON.parse(String(init.body))
      return Response.json({ ...waitingBatch, status: 'DYNAMIC_TESTING' }, { status: 202 })
    }
    throw new Error('Unexpected fetch: ' + url)
  })

  const prevLocation = (globalThis as unknown as { location?: unknown }).location
  ;(globalThis as unknown as { location: { hash: string } }).location = { hash: '' }
  try {
    const appA = mountComponent(PlanPage, {
      batch: waitingBatch,
      locked: false,
      refresh: async () => waitingBatch,
      epoch: 1,
      setSubmitting: () => {},
    })
    await flush()
    const textA = collectText(appA.tree)
    assert.match(textA, /未安装 · 已优雅降级，不阻断 API 测试/)
    assert.match(textA, /pip install 'devaudit\[e2e\]' && playwright install chromium/)
    const runBtnA = findNode(
      appA.tree,
      (n) =>
        n.type === 'button' &&
        n.props.className === 'primary' &&
        collectText(n).includes('执行接口验证'),
    )
    assert.ok(runBtnA && !runBtnA.props.disabled)
    ;(runBtnA.props.onClick as () => void)()
    await flush()
    assert.deepEqual(resumedBody, {
      action: 'run_dynamic',
      expected_version: 4,
      expected_plan_revision: 1,
      plan_digest: waitingBatch.plan_digest,
      confirm_e2e: false,
      confirm_mutating: false,
    })
    appA.unmount()

    // Case B: Playwright ready & saved enabled -> probe badges + #confirm-e2e sends confirm_e2e: true
    fetchMock.mock.restore()
    const readyPlan: Plan = {
      ...missingPlan,
      e2e: {
        available: true,
        enabled: true,
        target_url: 'http://127.0.0.1:8000',
        max_probes: 10,
        e2e_digest: 'bbbbbbbbbbbbbbbb',
        reason: null,
        probes: [
          {
            probe_id: 'e2e_login_normal_user',
            kind: 'login_check',
            label: '登录主流程验证',
            path: '/ui/login',
            role: 'normal_user',
            is_mutating: false,
            selected: true,
          },
          {
            probe_id: 'e2e_route_ui_reports',
            kind: 'route_render',
            label: '报表列表页渲染',
            path: '/ui/reports',
            role: 'normal_user',
            is_mutating: false,
            selected: true,
          },
        ],
      },
    }
    resumedBody = null
    t.mock.method(globalThis, 'fetch', async (url: string, init?: RequestInit) => {
      if (url.endsWith('/test-cases') && (!init?.method || init.method === 'GET'))
        return Response.json(readyPlan)
      if (url.endsWith('/resume') && init?.method === 'POST') {
        resumedBody = JSON.parse(String(init.body))
        return Response.json({ ...waitingBatch, status: 'DYNAMIC_TESTING' }, { status: 202 })
      }
      throw new Error('Unexpected fetch: ' + url)
    })

    const appB = mountComponent(PlanPage, {
      batch: waitingBatch,
      locked: false,
      refresh: async () => waitingBatch,
      epoch: 1,
      setSubmitting: () => {},
    })
    await flush()
    const textB = collectText(appB.tree)
    assert.match(textB, /就绪 · Chromium/)
    assert.match(textB, /受控登录主流程/)
    assert.match(textB, /只读页面渲染/)
    assert.match(textB, /无写/)
    const confirmE2EInput = findNode(
      appB.tree,
      (n) => n.type === 'input' && n.props.id === 'confirm-e2e',
    )
    assert.ok(confirmE2EInput)
    ;(confirmE2EInput.props.onChange as (e: { target: { checked: boolean } }) => void)({
      target: { checked: true },
    })
    const runBtnB = findNode(
      appB.tree,
      (n) =>
        n.type === 'button' &&
        n.props.className === 'primary' &&
        collectText(n).includes('执行接口验证'),
    )
    assert.ok(runBtnB && !runBtnB.props.disabled)
    ;(runBtnB.props.onClick as () => void)()
    await flush()
    assert.equal((resumedBody as { confirm_e2e?: boolean }).confirm_e2e, true)
    appB.unmount()
  } finally {
    ;(globalThis as unknown as { location: unknown }).location = prevLocation
  }
})

// =========================================================================
// 4. D1 Linter, E2E OP-35 Lightbox (with URL.revokeObjectURL) & Cross-Verify
// =========================================================================
test('M3-OP35 截图同源受认证拉取、零查询串令牌与 404/401 处理', async (t) => {
  const fetchMock = t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    assert.equal(url, '/api/v1/batches/b1/e2e-artifacts/art_01')
    assert.equal(url.includes('?'), false)
    assert.equal(init.credentials, 'same-origin')
    assert.equal(init.cache, 'no-store')
    assert.equal(new Headers(init.headers).get('Accept'), 'image/png')
    return new Response(new Uint8Array([137, 80, 78, 71]), {
      status: 200,
      headers: { 'Content-Type': 'image/png' },
    })
  })
  const blob = await api.e2eArtifact('b1', 'art_01')
  assert.equal(blob.size, 4)

  fetchMock.mock.restore()
  t.mock.method(globalThis, 'fetch', async () =>
    Response.json({ code: 'NOT_FOUND', message: 'purged' }, { status: 404 }),
  )
  await assert.rejects(
    api.e2eArtifact('b1', 'art_gone'),
    (e: ApiError) => e.status === 404 && e.problem.code === 'NOT_FOUND',
  )
})

test('M3-D1 分层证据、Playwright E2E OP-35 灯箱（Esc 还焦 + 同步 revokeObjectURL）、purged/404 占位与交叉复核不作终裁', async (t) => {
  const { M3EvidenceBlocks } = await bundleComponent<{
    M3EvidenceBlocks: (p: Record<string, unknown>) => React.ReactNode
  }>('M3Evidence.tsx', { './api.ts': apiMod })

  const createdUrls: string[] = []
  const revokedUrls: string[] = []
  let seq = 0
  const prevCreate = URL.createObjectURL
  const prevRevoke = URL.revokeObjectURL
  const prevDoc = globalThis.document
  const prevHtmlEl = globalThis.HTMLElement
  URL.createObjectURL = () => {
    const u = 'blob:http://127.0.0.1/shot-' + ++seq
    createdUrls.push(u)
    return u
  }
  URL.revokeObjectURL = (u: string) => {
    revokedUrls.push(u)
  }
  ;(globalThis as unknown as { HTMLElement: unknown }).HTMLElement = class {}
  ;(globalThis as unknown as { document: unknown }).document = { activeElement: null }

  const finding: Evidence = {
    finding_id: 'f_m3_01',
    checkpoint_id: 'CP-05',
    req_id: 'REQ-005',
    title: '分层与 E2E 综合示例',
    category: 'rule_violation',
    severity: 'High',
    is_blocking: true,
    verdict: 'fail_confirmed',
    evidence_source: 'deterministic_linter',
    evidence_scope: 'M3',
    location_ref: 'api/admin_stats.py:3-3',
    path_valid: true,
    symbol_aligned: true,
    evidence_support: 'supported_by_fact',
    evidence_verified: true,
    next_action: 'fix',
    requirement: null,
    diff: null,
    code_location: null,
    exchange: null,
    attempts_summary: [],
    reviews: [],
    linter_evidence: {
      contract_name: 'no_direct_repo',
      contract_type: 'forbidden',
      import_chain: ['src.api.admin_stats', 'src.repo'],
      location_ref: 'api/admin_stats.py:3-3',
      statement: 'from .. import repo',
      ignored_imports_count: 1,
      ignored_imports: ['src.api.legacy -> src.repo'],
    },
    e2e_evidence: {
      probe_id: 'e2e_login_normal_user',
      kind: 'login_check',
      route_path: '/ui/login',
      role: 'normal_user',
      defect_types: ['login_failed', 'api_request_failed'],
      console_errors: ['Login failed with status 500'],
      page_errors: [],
      failed_requests: [{ method: 'POST', path: '/ui/login', status: 500 }],
      screenshots: [
        {
          artifact_id: 'art_ok',
          route_path: '/ui/login',
          preview_url: '/api/v1/batches/b_m3_1/e2e-artifacts/art_ok',
          sha256: '0'.repeat(64),
          width: 1280,
          height: 720,
          redacted: true,
          purged: false,
        },
        {
          artifact_id: 'art_purged',
          route_path: '/ui/reports',
          preview_url: '/api/v1/batches/b_m3_1/e2e-artifacts/art_purged',
          sha256: '1'.repeat(64),
          width: 1280,
          height: 720,
          redacted: true,
          purged: true,
        },
        {
          artifact_id: 'art_404',
          route_path: '/ui/404',
          preview_url: '/api/v1/batches/b_m3_1/e2e-artifacts/art_404',
          sha256: '2'.repeat(64),
          width: 1280,
          height: 720,
          redacted: true,
          purged: false,
        },
      ],
      purged: false,
    },
    cross_verify: {
      status: 'conflict',
      conflict_detected: true,
      opinions: [
        {
          node_type: 'cross_verify',
          model: 'gemini-2.5-pro',
          stance: 'challenge',
          category: 'impl_defect',
          severity: 'High',
          evidence_verified: true,
          rationale: '独立复核提示需结合后端登录接口 500 日志核对会话签发逻辑',
          citations: [
            { kind: 'code', operation: 'POST /ui/login', file: 'ui_e2e.py', line: 24, quote: 'login_submit' },
          ],
        },
      ],
    },
  }

  const fetchedUrls: string[] = []
  t.mock.method(globalThis, 'fetch', async (url: string) => {
    fetchedUrls.push(url)
    if (url.endsWith('/art_ok')) {
      return new Response(new Uint8Array([137, 80, 78, 71]), {
        status: 200,
        headers: { 'Content-Type': 'image/png' },
      })
    }
    return Response.json({ code: 'NOT_FOUND', message: 'gone' }, { status: 404 })
  })

  try {
    const dialogs: MockDialog[] = []
    const buttons: { focusCount: number }[] = []
    const app = mountComponent(
      M3EvidenceBlocks,
      { batchId: 'b_m3_1', finding },
      { dialogs, buttons },
    )
    await flush()

    // art_purged must NEVER be fetched
    assert.deepEqual([...fetchedUrls].sort(), [
      '/api/v1/batches/b_m3_1/e2e-artifacts/art_404',
      '/api/v1/batches/b_m3_1/e2e-artifacts/art_ok',
    ])

    const text = collectText(app.tree)
    // Linter section
    assert.match(text, /no_direct_repo/)
    assert.match(text, /src\.api\.admin_stats ──▶ src\.repo/)
    assert.match(text, /from \.\. import repo/)
    assert.match(text, /忽略规则数：\s*1/)
    // E2E section + purged & 404 placeholders
    assert.match(text, /登录失败/)
    assert.match(text, /接口请求失败/)
    assert.match(text, /Login failed with status 500/)
    assert.match(text, /POST\s+\/ui\/login\s+→\s+500/)
    assert.match(text, /脱敏截图已随 purge 清理/)
    assert.match(text, /截图不可见或已清理/)
    // Cross-verify section + permanent non-verdict badge
    assert.match(text, /发现冲突/)
    assert.match(text, /交叉复核仅作参考，不作终裁/)
    assert.match(text, /质疑 challenge/)
    assert.match(text, /ui_e2e\.py:24/)

    // Thumbnail ObjectURL created
    assert.equal(createdUrls.length, 1)

    // Open Lightbox -> native <dialog>.showModal() called + second ObjectURL created
    const zoomBtn = findNode(
      app.tree,
      (n) => n.type === 'button' && collectText(n).includes('放大查看'),
    )
    assert.ok(zoomBtn)
    ;(zoomBtn.props.onClick as () => void)()
    assert.equal(createdUrls.length, 2)
    assert.equal(dialogs.length, 1)
    assert.equal(dialogs[0].showModalCount, 1)
    assert.equal(dialogs[0].open, true)

    // Press Esc (dialog onCancel) -> synchronously revokes lightbox ObjectURL, closes dialog & restores focus
    const dlgNode = findNode(app.tree, (n) => n.type === 'dialog')
    assert.ok(dlgNode)
    ;(dlgNode.props.onCancel as (e: { preventDefault: () => void }) => void)({
      preventDefault() {},
    })
    assert.equal(revokedUrls.includes(createdUrls[1]), true)
    assert.equal(dialogs[0].closeCount, 1)
    assert.ok(buttons.some((b) => b.focusCount >= 1))

    // Unmount -> revokes thumbnail ObjectURL with zero memory leak
    app.unmount()
    assert.equal(revokedUrls.includes(createdUrls[0]), true)
    assert.equal(revokedUrls.length, 2)
  } finally {
    URL.createObjectURL = prevCreate
    URL.revokeObjectURL = prevRevoke
    ;(globalThis as unknown as { document: unknown }).document = prevDoc
    ;(globalThis as unknown as { HTMLElement: unknown }).HTMLElement = prevHtmlEl
  }
})

// =========================================================================
// 5. P8 Evaluation E4, m3_metrics & cost_comparison
// =========================================================================
test('M3-P8 七档 E0-static..E4、共同集可比、m3_metrics/cost_comparison 零分母与缺失标不适用且无综合分', async (t) => {
  assert.deepEqual(experiments, ['E0-static', 'E0', 'E1', 'E1b', 'E2', 'E3', 'E4'])
  assert.ok(runInput('E4', false, 'm_cli', [cliProfile, localModelProfile]))
  assert.equal(runInput('E4', true, 'm_cli', [cliProfile, localModelProfile]), null)
  assert.ok(runInput('E4', true, 'm_local', [localModelProfile]))
  assert.equal(m3MetricKeys.length, 4)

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
      metrics: { checkpoint_coverage: 1, verdict_accuracy: 1 },
      common_metrics: { checkpoint_coverage: 1, verdict_accuracy: 1 },
      experiment_snapshot_json: {
        dataset_version: exp === 'E4' ? 'v-m3' : 'v-m2',
        scoring_version: '1',
        rule_version: 's2.1',
        scope: exp === 'E0-static' ? 'static_only' : 'dynamic',
      },
      ...extra,
    }) as Run

  const e3 = makeRun('E3', {
    stage_durations_ms: { static_ms: 150, ai_ms: 900 },
    cost_comparison: {
      total_ai_calls: 1,
      cross_verify_calls: 0,
      prompt_tokens: null,
      completion_tokens: null,
      total_tokens: null,
      token_source: 'unavailable',
      tokens_per_extra_finding: null,
    },
  })
  const e4 = makeRun('E4', {
    stage_durations_ms: {
      static_ms: 180,
      linter_ms: 22,
      cross_verify_ms: 760,
      e2e_ms: 1240,
    },
    m3_metrics: {
      layer_violation_recall: 1.0,
      e2e_defect_capture_rate: 1.0,
      cross_verify_conflict_recall: null,
      cross_verify_cap_compliance_rate: 1.0,
    },
    m3_breakdown: {
      layer_violation_recall: { numerator: 1, denominator: 1 },
      e2e_defect_capture_rate: { numerator: 1, denominator: 1 },
      cross_verify_conflict_recall: { numerator: 0, denominator: 0 },
      cross_verify_cap_compliance_rate: { numerator: 1, denominator: 1 },
    },
    cost_comparison: {
      total_ai_calls: 2,
      alignment_calls: 1,
      cross_verify_calls: 1,
      prompt_tokens: 1840,
      completion_tokens: 620,
      total_tokens: 2460,
      token_source: 'provider_usage',
      tokens_per_extra_finding: 820.0,
    },
  })

  assert.equal(displayM3Metric(e4, 'layer_violation_recall'), '100.00% (1/1)')
  assert.equal(displayM3Metric(e4, 'cross_verify_conflict_recall'), '不适用 (0/0)')
  assert.equal(displayM3Metric(e3, 'layer_violation_recall'), '不适用')
  assert.equal(displayCalls(e4), '2 次 / 1 次')
  assert.equal(displayTokens(e4), '2,460（1840 + 620）')
  assert.equal(displayTokens(e3), '不适用')
  assert.equal(displayTokensPerExtra(e4), '820.0')
  assert.equal(displayTokensPerExtra(e3), '不适用')
  assert.equal(displayM3StageDurations(e4), '22 ms / 760 ms / 1240 ms')
  assert.equal(displayM3StageDurations(e3), '— / — / —')

  // E4 joins E0..E3 common cohort seamlessly
  const picks: Partial<Record<Run['experiment'], Run>> = { E4: e4 }
  for (const r of [makeRun('E0-static'), makeRun('E0'), makeRun('E1'), makeRun('E1b'), makeRun('E2'), e3]) {
    assert.equal(canCompare(picks, r), true)
    assert.ok(cohort(r))
    picks[r.experiment] = r
  }
  assert.deepEqual(Object.keys(picks).sort(), ['E0', 'E0-static', 'E1', 'E1b', 'E2', 'E3', 'E4'])

  // Render Evaluation component and select E3 & E4 to verify M3 cost table & zero composite score
  const { Evaluation } = await bundleComponent<{
    Evaluation: (p: Record<string, unknown>) => React.ReactNode
  }>('Evaluation.tsx', { './api.ts': apiMod })

  t.mock.method(globalThis, 'fetch', async (url: string) => {
    if (url.startsWith('/api/v1/ai-profiles')) {
      return Response.json({ items: [localModelProfile, cliProfile], page: 1, page_size: 20, total: 2 })
    }
    return Response.json({ items: [e4, e3], page: 1, page_size: 20, total: 2 })
  })

  const app = mountComponent(Evaluation, {})
  await flush()
  const beforePick = collectText(app.tree)
  assert.match(beforePick, /勾选 E4 可比记录查看分层、E2E、交叉验证与 Token 性价比对照/)

  // Click "加入对照" for E4 then re-query and click "加入对照" for E3
  const findAddButton = () =>
    findNode(app.tree, (n) => n.type === 'button' && collectText(n) === '加入对照')
  const firstAdd = findAddButton()
  assert.ok(firstAdd)
  ;(firstAdd.props.onClick as () => void)()
  const secondAdd = findAddButton()
  assert.ok(secondAdd)
  ;(secondAdd.props.onClick as () => void)()

  const afterPick = collectText(app.tree)
  assert.match(afterPick, /M3 全量专项与 Token 性价比对照/)
  assert.match(afterPick, /E3（无 M3 能力）/)
  assert.match(afterPick, /E4（全量选项 C）/)
  assert.match(afterPick, /100\.00% \(1\/1\)/)
  assert.match(afterPick, /2,460（1840 \+ 620）/)
  assert.match(afterPick, /820\.0/)
  assert.match(afterPick, /22 ms \/ 760 ms \/ 1240 ms/)
  assert.doesNotMatch(afterPick, /总评分|综合得分|健康度得分/)
  app.unmount()
})

// =========================================================================
// 7. M3 Round 1 QA Regressions: M3QA-01 (CSP blob:), M3QA-02 (OP-22 LinterEvidence), M3QA-OBS-01 (defect_types)
// =========================================================================
test('M3QA-01 index.html CSP img-src 包含 blob: 且严禁放开任何外部域名', () => {
  const html = readFileSync(join(import.meta.dirname, '..', 'index.html'), 'utf8')
  const match = html.match(
    /<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]+)"\s*\/>/i,
  )
  assert.ok(match, 'index.html must declare Content-Security-Policy meta tag')
  const directives = Object.fromEntries(
    match[1]
      .split(';')
      .map((part) => part.trim())
      .filter(Boolean)
      .map((part) => {
        const [name, ...values] = part.split(/\s+/)
        return [name.toLowerCase(), values]
      }),
  )
  assert.ok(directives['img-src'], 'CSP must declare img-src')
  assert.deepEqual(directives['img-src'], ["'self'", 'data:', 'blob:'])
  assert.deepEqual(directives['default-src'], ["'self'"])
  assert.deepEqual(directives['connect-src'], ["'self'"])
  assert.deepEqual(directives['object-src'], ["'none'"])
  assert.deepEqual(directives['base-uri'], ["'none'"])
  assert.deepEqual(directives['form-action'], ["'self'"])
  for (const [dir, tokens] of Object.entries(directives)) {
    for (const tok of tokens) {
      assert.doesNotMatch(
        tok,
        /^(https?:|wss?:|\*)/i,
        `CSP directive ${dir} must not allow external source ${tok}`,
      )
    }
  }
})

test('M3QA-02 后端真实 OP-22 linter_evidence（3跳 chain/file、ignored_imports 对象数组、security 告警与 0 违规汇总）零崩溃完整渲染', async () => {
  const { M3EvidenceBlocks } = await bundleComponent<{
    M3EvidenceBlocks: (p: Record<string, unknown>) => React.ReactNode
  }>('M3Evidence.tsx', { './api.ts': apiMod })

  const baseFinding: Evidence = {
    finding_id: 'f_linter_qa',
    checkpoint_id: 'CP-05',
    req_id: 'REQ-005',
    title: '分层架构违规',
    category: 'rule_violation',
    severity: 'High',
    is_blocking: true,
    verdict: 'fail_confirmed',
    evidence_source: 'deterministic_linter',
    evidence_scope: '目标项目静态 AST 分层契约检查（零目标代码执行）',
    location_ref: 'api/admin_stats.py:3-3',
    path_valid: true,
    symbol_aligned: null,
    evidence_support: 'supported_by_fact',
    evidence_verified: true,
    next_action: '按分层契约调整模块导入路径',
    requirement: null,
    diff: null,
    code_location: null,
    exchange: null,
    attempts_summary: [],
    reviews: [],
  }

  // Case 1: Backend real violation payload with 3-hop `chain`, `file`, `line`, `statement`
  const violationFinding: Evidence = {
    ...baseFinding,
    location_ref: null,
    linter_evidence: {
      contract_id: 'no_direct_repo',
      contract_name: 'API 不得直接或间接依赖 Repo',
      contract_type: 'forbidden',
      source_module: 'src.api.admin_stats',
      target_module: 'src.repo.db',
      chain: ['src.api.admin_stats', 'src.helpers.bridge', 'src.repo.db'],
      file: 'api/admin_stats.py',
      line: 12,
      statement: 'from ..helpers import bridge',
      ignored_imports_count: 2,
    },
  }
  const violationHtml = renderToStaticMarkup(
    React.createElement(M3EvidenceBlocks, { batchId: 'b_m3_qa', finding: violationFinding }),
  )
  assert.match(violationHtml, /API 不得直接或间接依赖 Repo/)
  assert.match(violationHtml, /api\/admin_stats\.py:12/)
  assert.match(violationHtml, /src\.api\.admin_stats ──▶ src\.helpers\.bridge ──▶ src\.repo\.db/)
  assert.match(violationHtml, /from \.\.helpers import bridge/)
  assert.match(violationHtml, /忽略规则数：2/)

  // Case 2: Backend real `linter:ignore_imports` payload with object array (anti React Error #31) + string compat
  const ignoreFinding: Evidence = {
    ...baseFinding,
    checkpoint_id: 'linter:ignore_imports',
    title: '分层检查存在 ignore_imports 豁免',
    severity: 'Low',
    is_blocking: false,
    verdict: 'needs_human_review',
    location_ref: './.importlinter',
    linter_evidence: {
      contract_id: 'ignore_imports',
      contract_name: 'ignore_imports audit',
      contract_type: 'audit',
      ignored_imports_count: 2,
      ignored_imports: [
        {
          contract_id: 'no_direct_repo',
          contract_name: 'API 不得直接依赖 Repo',
          source_module: 'src.api.legacy',
          target_module: 'src.repo.store',
          file: 'api/legacy.py',
          line: 7,
        },
        'src.api.compat -> src.repo.legacy',
      ],
    },
  }
  const ignoreHtml = renderToStaticMarkup(
    React.createElement(M3EvidenceBlocks, { batchId: 'b_m3_qa', finding: ignoreFinding }),
  )
  assert.doesNotMatch(ignoreHtml, /\[object Object\]/)
  assert.match(ignoreHtml, /src\.api\.legacy → src\.repo\.store \(api\/legacy\.py:7\)/)
  assert.match(ignoreHtml, /API 不得直接依赖 Repo/)
  assert.match(ignoreHtml, /src\.api\.compat -&gt; src\.repo\.legacy/)
  assert.match(ignoreHtml, /忽略规则数：2/)

  // Case 3: Backend real `linter:security:*` warning payload (no contract_name / contract_type)
  const securityFinding: Evidence = {
    ...baseFinding,
    checkpoint_id: 'linter:security:custom_plugin',
    title: '分层配置安全告警（已拒绝插件执行）',
    category: 'unverified',
    is_blocking: false,
    verdict: 'needs_human_review',
    location_ref: './.importlinter',
    linter_evidence: {
      contract_id: 'custom_plugin',
      reason: 'CONTRACT_TYPE_PLUGIN_BLOCKED',
      message: '契约 custom_plugin 使用非内置契约类型 my_plugin，已拒绝执行自定义插件',
    },
  }
  const securityHtml = renderToStaticMarkup(
    React.createElement(M3EvidenceBlocks, { batchId: 'b_m3_qa', finding: securityFinding }),
  )
  assert.match(securityHtml, /custom_plugin/)
  assert.match(securityHtml, /CONTRACT_TYPE_PLUGIN_BLOCKED/)
  assert.match(securityHtml, /已拒绝执行自定义插件/)

  // Case 4: Backend real `linter:summary` 0-violation summary payload
  const summaryFinding: Evidence = {
    ...baseFinding,
    checkpoint_id: 'linter:summary',
    title: '目标项目分层契约检查通过',
    severity: 'Info',
    is_blocking: false,
    verdict: 'pass',
    location_ref: './.importlinter',
    linter_evidence: {
      contract_id: 'summary',
      contract_name: 'all_contracts',
      contract_type: 'summary',
      contracts_count: 3,
      ignored_imports_count: 0,
    },
  }
  const summaryHtml = renderToStaticMarkup(
    React.createElement(M3EvidenceBlocks, { batchId: 'b_m3_qa', finding: summaryFinding }),
  )
  assert.match(summaryHtml, /all_contracts/)
  assert.match(summaryHtml, /已检查契约数：3/)
  assert.match(summaryHtml, /未发现违规导入/)

  // Also verify mountComponent renders all 4 payloads cleanly with zero hook errors
  for (const f of [violationFinding, ignoreFinding, securityFinding, summaryFinding]) {
    const app = mountComponent(M3EvidenceBlocks, { batchId: 'b_m3_qa', finding: f })
    assert.ok(collectText(app.tree).length > 0)
    app.unmount()
  }
})

test('M3QA-OBS-01 E2E defect_types 完整映射后端 route_error、blank_screen 等全部中文标签', async () => {
  const { E2EEvidenceSection, defectLabels } = await bundleComponent<{
    E2EEvidenceSection: (p: Record<string, unknown>) => React.ReactNode
    defectLabels: Record<string, string>
  }>('M3Evidence.tsx', { './api.ts': apiMod })

  assert.equal(defectLabels.login_failed, '登录失败')
  assert.equal(defectLabels.blank_screen, '页面白屏')
  assert.equal(defectLabels.page_error, '页面运行时异常')
  assert.equal(defectLabels.route_error, '路由异常')
  assert.equal(defectLabels.api_request_failed, '接口请求失败')

  const html = renderToStaticMarkup(
    React.createElement(E2EEvidenceSection, {
      batchId: 'b_m3_qa',
      evidence: {
        probe_id: 'e2e_route_ui_broken',
        kind: 'route_render',
        route_path: '/ui/broken',
        role: 'normal_user',
        defect_types: [
          'login_failed',
          'blank_screen',
          'page_error',
          'route_error',
          'api_request_failed',
        ],
        console_errors: [],
        page_errors: [],
        failed_requests: [],
        screenshots: [],
        purged: false,
      },
    }),
  )
  assert.match(html, /登录失败/)
  assert.match(html, /页面白屏/)
  assert.match(html, /页面运行时异常/)
  assert.match(html, /路由异常/)
  assert.match(html, /接口请求失败/)
  assert.doesNotMatch(html, />route_error</)
  assert.doesNotMatch(html, />blank_screen</)
})

// =========================================================================
// 8. Anti-MD-01 global useEffect scan across all frontend/src/*.ts(x)
// =========================================================================
test('M3-MD01 全局扫描 frontend/src 全部源文件严禁隐式返回 DOM 方法或 Promise 的 useEffect', () => {
  const dir = join(import.meta.dirname, '..', 'src')
  const files = readdirSync(dir).filter((f) => f.endsWith('.tsx') || f.endsWith('.ts'))
  assert.ok(files.includes('M3Evidence.tsx'))
  for (const name of files) {
    const text = readFileSync(join(dir, name), 'utf8')
    const bad = [...text.matchAll(/useEffect\(\s*\(\)\s*=>\s+(?!\{|\(\)\s*=>)/g)]
    assert.deepEqual(
      bad.map((m) => `${name}:${m[0]}`),
      [],
      `${pathToFileURL(join(dir, name)).href} contains implicit-return useEffect`,
    )
  }
})
