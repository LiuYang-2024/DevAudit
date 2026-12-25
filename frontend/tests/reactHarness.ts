import { createRequire } from 'node:module'
import { join } from 'node:path'
import React from 'react'
import { build } from 'esbuild'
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

export interface MockDialog {
  open: boolean
  showModalCount: number
  closeCount: number
  showModal: () => void
  close: () => void
}

export function mountComponent(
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
          querySelectorAll: () => [],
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

export function collectText(node: unknown): string {
  if (node == null || typeof node === 'boolean') return ''
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(collectText).join(' ')
  const el = node as { props?: { children?: unknown } }
  return el.props ? collectText(el.props.children) : ''
}

export function findNode(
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

export async function bundleComponent<M>(
  entry: string,
  extraExternal: Record<string, unknown> = {},
) {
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

export const flush = () => new Promise((r) => setTimeout(r, 20))
