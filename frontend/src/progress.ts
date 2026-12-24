import { api, authSignal } from './api.ts'
import type { BatchDetail, BatchEvent } from './types.ts'
import { terminal } from './batchState.ts'

function pause(signal: AbortSignal) {
  return new Promise<void>((resolve) => {
    const done = () => {
      clearTimeout(timer)
      signal.removeEventListener('abort', done)
      resolve()
    }
    const timer = setTimeout(done, 1800)
    signal.addEventListener('abort', done, { once: true })
  })
}
// SSE is a notification channel. Only OP-18 can enable a new action.
export async function observe(
  initial: BatchDetail,
  stop: AbortSignal,
  reconcile: () => Promise<BatchDetail | undefined>,
  notify: (event?: BatchEvent) => void,
  wait = pause,
) {
  const signal = AbortSignal.any([stop, authSignal])
  let current = initial
  let cursor: number | undefined
  while (!signal.aborted && !terminal(current.status)) {
    try {
      for await (const event of api.events(initial.batch_id, signal, cursor)) {
        if (signal.aborted) return
        cursor = event.seq_id
        notify(event)
        if (
          event.status !== current.status ||
          event.version !== current.version ||
          event.event === 'stage' ||
          event.event === 'terminal'
        ) {
          const next = await reconcile()
          if (!next) break
          current = next
          if (terminal(current.status)) return
        }
      }
    } catch {
      // A dropped stream never retries a write. Recheck even on a clean EOF.
    }
    if (signal.aborted) return
    notify()
    const latest = await reconcile()
    if (latest) current = latest
    if (signal.aborted || terminal(current.status)) return
    await wait(signal)
  }
}
