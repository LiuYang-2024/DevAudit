import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { createRequire } from 'node:module'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
import React from 'react'
import { build } from 'esbuild'
import * as searchMod from '../src/search.ts'
import type { ProjectRow } from '../src/types.ts'

// Minimal React 19 hook runner that strictly enforces React's cleanup-function contract:
// any non-undefined return value from useEffect (such as a Promise from scrollIntoView)
// triggers TypeError on re-run or unmount, matching Chromium + React 19 behavior.
type EffectSlot = {
  create: () => unknown
  deps?: unknown[]
  cleanup?: unknown
  dirty: boolean
}
type HookState = {
  hooks: unknown[]
  effects: EffectSlot[]
  listeners: Set<() => void>
}

function sameDeps(a?: unknown[], b?: unknown[]) {
  if (!a || !b || a.length !== b.length) return false
  return a.every((v, i) => Object.is(v, b[i]))
}

function runCleanup(cleanup: unknown) {
  if (cleanup === undefined) return
  if (typeof cleanup !== 'function') {
    throw new TypeError('destroy is not a function')
  }
  ;(cleanup as () => void)()
}

function mount(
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
    if (Array.isArray(node)) {
      return node.map((child, i) => renderNode(child, path + '[' + i + ']', seen))
    }
    const el = node as { type: unknown; props: Record<string, unknown>; key?: string | null }
    if (el.type === React.Fragment) {
      return renderNode(el.props.children, path + '/frag', seen)
    }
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
          if (i >= state.hooks.length) {
            state.hooks[i] = typeof init === 'function' ? (init as () => unknown)() : init
          }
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
            state.effects[i] = {
              create,
              deps,
              cleanup: prevEff?.cleanup,
              dirty: true,
            }
          }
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
    const refObj = el.props?.ref as { current: unknown } | undefined
    if (refObj && typeof refObj === 'object' && 'current' in refObj && !refObj.current) {
      if (el.type === 'dialog') {
        const dlg = {
          open: false,
          showModal() {
            dlg.open = true
          },
          close() {
            dlg.open = false
          },
        }
        refObj.current = dlg
      } else {
        refObj.current = { focus() {} }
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

function find(
  node: unknown,
  pred: (n: { type: unknown; props: Record<string, unknown> }) => boolean,
): { type: unknown; props: Record<string, unknown> } | null {
  if (!node || typeof node !== 'object') return null
  if (Array.isArray(node)) {
    for (const c of node) {
      const hit = find(c, pred)
      if (hit) return hit
    }
    return null
  }
  const el = node as { type: unknown; props?: Record<string, unknown> }
  if (el.props && pred(el as { type: unknown; props: Record<string, unknown> }))
    return el as { type: unknown; props: Record<string, unknown> }
  return el.props ? find(el.props.children, pred) : null
}

test('MD-01 QuickSearch 在 scrollIntoView 返回 Promise 时输入过滤、上下键、Esc 关闭与卸载零异常', async () => {
  const bundled = await build({
    entryPoints: [join(import.meta.dirname, '..', 'src', 'QuickSearch.tsx')],
    bundle: true,
    format: 'cjs',
    platform: 'node',
    external: ['react', 'react/jsx-runtime', './search.ts'],
    write: false,
  })
  const nodeRequire = createRequire(import.meta.url)
  const mod = { exports: {} as { QuickSearch: (p: { navigate: (h: string) => void }) => React.ReactNode } }
  const customRequire = (id: string) => (id === './search.ts' ? searchMod : nodeRequire(id))
  new Function('require', 'exports', 'module', bundled.outputFiles[0].text)(
    customRequire,
    mod.exports,
    mod,
  )
  const { QuickSearch } = mod.exports

  let scrollCalls = 0
  let closed = false
  const listeners = new Map<string, Set<(e: unknown) => void>>()
  const prevDoc = globalThis.document
  const prevRaf = globalThis.requestAnimationFrame
  const prevCaf = globalThis.cancelAnimationFrame
  const prevHtmlEl = globalThis.HTMLElement

  globalThis.requestAnimationFrame = () => 1
  globalThis.cancelAnimationFrame = () => {}
  ;(globalThis as unknown as { HTMLElement: unknown }).HTMLElement = class {}
  ;(globalThis as unknown as { document: unknown }).document = {
    activeElement: null,
    addEventListener(type: string, fn: (e: unknown) => void) {
      let set = listeners.get(type)
      if (!set) listeners.set(type, (set = new Set()))
      set.add(fn)
    },
    removeEventListener(type: string, fn: (e: unknown) => void) {
      listeners.get(type)?.delete(fn)
    },
    querySelector: () => null,
    getElementById(id: string) {
      if (!id.startsWith('option-')) return null
      return {
        scrollIntoView() {
          scrollCalls++
          return Promise.resolve()
        },
      }
    },
  }

  try {
    searchMod.index.clear()
    searchMod.index.projects([
      { project_id: 'p1', name: 'Alpha Report' } as ProjectRow,
      { project_id: 'p2', name: 'Beta Audit' } as ProjectRow,
    ])
    const visited: string[] = []
    const app = mount(QuickSearch as (props: Record<string, unknown>) => React.ReactNode, {
      navigate: (href: string) => visited.push(href),
    })

    // Open QuickSearch via trigger button
    const trigger = find(app.tree, (n) => n.type === 'button' && n.props.className === 'quick-trigger')
    assert.ok(trigger)
    ;(trigger.props.onClick as () => void)()

    const input = () => find(app.tree, (n) => n.type === 'input' && n.props.role === 'combobox')
    assert.ok(input())
    assert.ok(scrollCalls >= 1)

    // Type filter query (triggers effect cleanup + re-run)
    ;(input()!.props.onChange as (e: { target: { value: string } }) => void)({
      target: { value: 'Alpha' },
    })
    assert.equal(input()!.props.value, 'Alpha')

    // Clear filter and move cursor with ArrowDown / ArrowUp (triggers effect cleanup + re-run)
    ;(input()!.props.onChange as (e: { target: { value: string } }) => void)({
      target: { value: '' },
    })
    const keyEvent = (key: string) => ({
      key,
      nativeEvent: { isComposing: false },
      preventDefault() {},
      currentTarget: {
        closest: () => ({
          requestClose() {
            closed = true
            const dialog = find(app.tree, (n) => n.type === 'dialog')
            ;(dialog?.props.onCancel as ((ev: { preventDefault: () => void }) => void) | undefined)?.({
              preventDefault() {},
            })
          },
        }),
      },
    })
    ;(input()!.props.onKeyDown as (e: unknown) => void)(keyEvent('ArrowDown'))
    ;(input()!.props.onKeyDown as (e: unknown) => void)(keyEvent('ArrowUp'))
    assert.ok(scrollCalls >= 4)

    // Press Escape to close modal (unmounts Results -> triggers effect cleanup)
    ;(input()!.props.onKeyDown as (e: unknown) => void)(keyEvent('Escape'))
    assert.ok(closed)
    assert.equal(input(), null)

    // Re-open and unmount whole QuickSearch while open (simulating workspacechange)
    ;(find(app.tree, (n) => n.type === 'button' && n.props.className === 'quick-trigger')!.props
      .onClick as () => void)()
    assert.ok(input())
    app.unmount()
    assert.deepEqual(visited, [])
  } finally {
    searchMod.index.clear()
    ;(globalThis as unknown as { document: unknown }).document = prevDoc
    ;(globalThis as unknown as { HTMLElement: unknown }).HTMLElement = prevHtmlEl
    globalThis.requestAnimationFrame = prevRaf
    globalThis.cancelAnimationFrame = prevCaf
  }
})

test('MD-01 全局扫描 frontend/src/*.tsx 不存在隐式返回非清理函数的 useEffect', () => {
  const dir = join(import.meta.dirname, '..', 'src')
  for (const name of readdirSync(dir)) {
    if (!name.endsWith('.tsx') && !name.endsWith('.ts')) continue
    const text = readFileSync(join(dir, name), 'utf8')
    const bad = [...text.matchAll(/useEffect\(\s*\(\)\s*=>\s+(?!\{|\(\)\s*=>)/g)]
    assert.deepEqual(
      bad.map((m) => `${name}:${m[0]}`),
      [],
      `${pathToFileURL(join(dir, name)).href} contains implicit-return useEffect`,
    )
  }
})
