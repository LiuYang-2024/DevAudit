import { useEffect, useState, useRef } from 'react'
import { api, ApiError, Intent } from './api.ts'
import { Modal, Notice, Skeleton, useLoad, useAction } from './ui.tsx'
import type { MemoryRule, MemoryAction } from './types.ts'

export const memoryLabels = { approve_exception: '批准豁免', mark_false_positive: '已确认误报' }

export function ManageRules({
  project,
  label = '豁免与误报记忆管理',
  historical,
}: {
  project: string
  label?: string
  historical?: string
}) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button onClick={() => setOpen(true)}>{label}</button>
      {open && (
        <RuleDrawer
          key={project}
          project={project}
          historical={historical}
          close={() => setOpen(false)}
        />
      )}
    </>
  )
}

function RuleDrawer({
  project,
  close,
  historical,
}: {
  project: string
  close: () => void
  historical?: string
}) {
  const [page, setPage] = useState(1)
  const [absent, setAbsent] = useState(false)
  const locate = useRef(!!historical)
  const [deleting, confirm] = useState<MemoryRule>()
  const [notice, setNotice] = useState('')
  const [intent] = useState(() => new Intent())
  const action = useAction()
  const list = useLoad(async (signal) => {
    async function read(n: number) {
      const result = await api.memoryRules(project, { page: n, page_size: 20 }, signal)
      if (result.page !== n || result.items.some((r) => r.project_id !== project)) throw Error()
      return result
    }
    const first = await read(page)
    if (locate.current && historical) {
      let found = first
      while (
        !found.items.some((r) => r.memory_rule_id === historical) &&
        found.items.length &&
        found.page * 20 < found.total
      )
        found = await read(found.page + 1)
      signal.throwIfAborted()
      locate.current = false
      const index = found.items.findIndex((r) => r.memory_rule_id === historical)
      setAbsent(index < 0)
      if (index >= 0) {
        nextFocus.current = index
        if (found.page !== page) setPage(found.page)
      }
    }
    return first
  }, String(page))
  const data = list.data?.page === page ? list.data : undefined
  const pages = Math.max(1, Math.ceil((data?.total ?? 0) / 20))
  const pane = useRef<HTMLDivElement>(null)
  const nextFocus = useRef<number | undefined>(undefined)
  useEffect(() => {
    if (list.loading || list.error || !data) return
    if (page > pages) {
      setPage(pages)
      return
    }
    if (nextFocus.current !== undefined) {
      const switches = pane.current?.querySelectorAll<HTMLButtonElement>('[role=switch]')
      const target = switches?.[Math.min(nextFocus.current, switches.length - 1)]
      ;(target ?? pane.current)?.focus()
      nextFocus.current = undefined
    }
  }, [data, page, pages, list.loading, list.error])
  const busy = !!action.busy || list.loading
  function mutate(r: MemoryRule, op: MemoryAction) {
    if (busy || !data) return
    setNotice('')
    nextFocus.current = data.items.indexOf(r)
    confirm(undefined)
    void action.run(
      r.memory_rule_id,
      async (live, signal) => {
        const result = await api.updateMemoryRule(
          project,
          r.memory_rule_id,
          { action: op, expected_version: r.version },
          intent,
          signal,
        )
        if (!live()) return
        if (result.deleted && historical === r.memory_rule_id) setAbsent(true)
        setNotice(
          r.memory_rule_id + (result.deleted ? ' 已删除' : result.enabled ? ' 已启用' : ' 已停用'),
        )
        if (result.deleted && page > 1 && data.items.length === 1) setPage(page - 1)
        else list.refresh()
      },
      (e) => {
        if (e instanceof ApiError && e.status === 404)
          action.setError('当前无此规则，保留当时记录。')
        list.refresh()
      },
    )
  }
  return (
    <Modal
      title={project + ' / 豁免与误报记忆管理'}
      close={() => (deleting ? confirm(undefined) : close())}
    >
      <div ref={pane} tabIndex={-1} className="stack rules">
        {deleting ? (
          <section role="alertdialog" aria-label="确认删除规则" className="stack">
            <h3>确认删除规则？</h3>
            <p>
              {project} · {deleting.memory_rule_id} · {memoryLabels[deleting.decision]}
            </p>
            <p>删除后不能重新启用，历史命中仍保留。</p>
            <div className="row">
              <button autoFocus onClick={() => confirm(undefined)}>
                取消
              </button>
              <button onClick={() => mutate(deleting, 'delete')}>确认删除</button>
            </div>
          </section>
        ) : (
          <>
            <p>变更仅影响新批次及未终态重算，历史修订保持不变。</p>
            <Notice tone="pass">{notice}</Notice>
            <Notice>{action.error}</Notice>
            {list.error ? (
              <Notice>
                {list.error} <button onClick={list.refresh}>重试</button> <a href="#/">返回项目</a>
              </Notice>
            ) : list.loading || !data ? (
              <Skeleton />
            ) : (
              <>
                {absent && <Notice tone="review">当前无此规则，保留当时记录。</Notice>}
                {!data.items.length && <h3>暂无规则。请在发现详情中人工复核并勾选记为规则。</h3>}
                {data.items.map((r) => (
                  <section className="paper stack" key={r.memory_rule_id}>
                    <div className="between">
                      <strong>
                        {r.memory_rule_id} · {memoryLabels[r.decision]}
                      </strong>
                      <div className="row">
                        <button
                          role="switch"
                          disabled={busy}
                          aria-checked={r.enabled}
                          aria-label={(r.enabled ? '停用 ' : '重新启用 ') + r.memory_rule_id}
                          onClick={() => mutate(r, r.enabled ? 'disable' : 'enable')}
                        >
                          {r.enabled ? '已启用' : '已停用'}
                        </button>
                        <button disabled={busy} onClick={() => confirm(r)}>
                          删除
                        </button>
                      </div>
                    </div>
                    <code>
                      {[r.checkpoint_id, r.category, r.operation, r.req_id, r.role]
                        .filter(Boolean)
                        .join(' · ')}
                    </code>
                    <small>
                      来源复核 {r.source_review_id} · 版本 {r.version}
                    </small>
                    <details>
                      <summary>查看理由</summary>
                      <p>{r.reason}</p>
                    </details>
                  </section>
                ))}
                <footer className="row">
                  <button disabled={busy || page === 1} onClick={() => setPage(page - 1)}>
                    上一页
                  </button>
                  {page} / {pages}
                  <button disabled={busy || page >= pages} onClick={() => setPage(page + 1)}>
                    下一页
                  </button>
                </footer>
              </>
            )}
          </>
        )}
      </div>
    </Modal>
  )
}
