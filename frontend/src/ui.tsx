import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ApiError, explain } from './api.ts'

export function Icon({ name }: { name: string }) {
  return (
    <span aria-hidden className="material-symbols-outlined">
      {name}
    </span>
  )
}
export function Notice({ children, tone = 'fail' }: { children: ReactNode; tone?: string }) {
  return children ? (
    <div role={tone === 'fail' ? 'alert' : 'status'} className={'notice ' + tone}>
      {children}
    </div>
  ) : null
}
export function Skeleton() {
  return (
    <div className="grid gap-3" role="status" aria-label="正在加载">
      {[1, 2, 3].map((n) => (
        <div key={n} className="animate-pulse h-16 rounded-md bg-light-surface-container" />
      ))}
    </div>
  )
}
export function Title({
  title,
  subtitle,
  children,
}: {
  title: string
  subtitle: string
  children?: ReactNode
}) {
  return (
    <div className="between">
      <div>
        <h1>{title}</h1>
        <p className="mt-1">{subtitle}</p>
      </div>
      {children}
    </div>
  )
}
export function Modal({
  title,
  children,
  close,
  locked = false,
}: {
  title: string
  children: ReactNode
  close: () => void
  locked?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!,
      trigger = document.activeElement
    dialog.showModal()
    return () => {
      dialog.close()
      if (trigger instanceof HTMLElement) trigger.focus()
    }
  }, [])
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault()
        if (!locked) close()
      }}
    >
      <div className="between mb-4">
        <h2>{title}</h2>
        <button className="square" disabled={locked} aria-label="关闭" onClick={close}>
          <Icon name="close" />
        </button>
      </div>
      {children}
    </dialog>
  )
}
export function useLoad<T>(load: (signal: AbortSignal) => Promise<T>, key = '') {
  const [revision, setRevision] = useState(0)
  const [data, setData] = useState<T>()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  useEffect(() => {
    const c = new AbortController()
    setLoading(true)
    setError('')
    load(c.signal)
      .then((result) => {
        if (!c.signal.aborted) setData(result)
      })
      .catch((e) => {
        if (c.signal.aborted) return
        if (e instanceof ApiError && e.status === 404) setData(undefined)
        setError(explain(e))
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false)
      })
    return () => c.abort()
  }, [key, revision])
  return {
    data,
    loading,
    error,
    refresh: () => {
      setLoading(true)
      setRevision((n) => n + 1)
    },
  }
}
export function useAction() {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const active = useRef(false)
  const controller = useRef<AbortController>(undefined)
  const live = useRef(true)
  useEffect(() => {
    live.current = true
    return () => {
      live.current = false
      controller.current?.abort()
    }
  }, [])
  async function run(
    name: string,
    execute: (live: () => boolean, signal: AbortSignal) => Promise<void>,
    onError?: (e: unknown) => void,
  ) {
    if (active.current) return
    active.current = true
    setBusy(name)
    setError('')
    try {
      const c = (controller.current = new AbortController())
      await execute(() => live.current && !c.signal.aborted, c.signal)
    } catch (e) {
      if (live.current) {
        setError(explain(e))
        onError?.(e)
      }
    } finally {
      active.current = false
      if (live.current) setBusy('')
    }
  }
  return { busy, error, setError, run }
}
export function focusField(id: string) {
  requestAnimationFrame(() => document.getElementById(id)?.focus())
}
export const settings = (p: string) => '#/projects/' + p + '/settings'
export const batchLink = (p: string, b: string, tab = 'workbench') =>
  '#/projects/' + p + '/batches/' + b + '/' + tab
export const graphLink = (p: string, b: string, focus?: string) =>
  batchLink(p, b, 'graph') + (focus ? '?focus=' + encodeURIComponent(focus) : '')
