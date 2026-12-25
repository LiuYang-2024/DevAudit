import { useEffect, useRef, useState } from 'react'
import { Intent } from './api.ts'
import { submitGate } from './recovery.ts'
import { SecretDialog, type Recovery } from './Secrets.tsx'
import type {
  Attempt,
  BatchDetail,
  BuildConsistency,
  Consent,
  Counts,
  Page,
  Resume,
  Review,
  Verdict,
} from './types.ts'
import { decisions, verdicts } from './batchState.ts'

export interface Context {
  batch: BatchDetail
  refresh: () => Promise<BatchDetail | undefined>
  epoch: number
  locked: boolean
  setSubmitting: (busy: boolean) => void
}

export function useSubmission(busy: string, setSubmitting: Context['setSubmitting']) {
  useEffect(() => {
    setSubmitting(!!busy)
    return () => setSubmitting(false)
  }, [busy, setSubmitting])
}

export function useGate(batch: BatchDetail, retained?: Intent) {
  const [binding, setBinding] = useState<Recovery>()
  const pending = useRef<(ok: boolean) => void>(undefined)
  const [controller] = useState(() => new AbortController())
  const [intent] = useState(() => retained ?? new Intent())
  const [invalid, setInvalid] = useState(false)
  useEffect(() => {
    return () => {
      controller.abort()
      pending.current?.(false)
    }
  }, [controller])
  function finish(ok: boolean) {
    setBinding(undefined)
    pending.current?.(ok)
    pending.current = undefined
  }
  const submit = (body: Consent | Resume) =>
    submitGate(
      batch,
      body,
      intent,
      (b) =>
        new Promise((resolve) => {
          pending.current = resolve
          setBinding(b)
        }),
      controller.signal,
    )
  return {
    invalid,
    submit,
    reset: () => intent.reset(),
    dialog: binding && (
      <SecretDialog
        key={binding.scope === 'ai' ? binding.ai_profile_id : binding.batch_id}
        binding={binding}
        close={() => finish(false)}
        done={() => finish(true)}
        onInvalid={() => setInvalid(true)}
      />
    ),
  }
}

export function Consistency({
  build,
  contract,
}: {
  build: BuildConsistency
  contract: BuildConsistency
}) {
  const labels = {
    verified_match: '已核验匹配',
    user_declared_only: '仅用户声明',
    unverifiable: '无法核验',
    mismatch_detected: '发现不一致',
  }
  return (
    <>
      {[build, contract].map((key, i) => (
        <span
          key={i}
          className={
            'badge ' +
            (key === 'verified_match' ? 'pass' : key === 'mismatch_detected' ? 'fail' : 'missing')
          }
        >
          {i ? '契约' : '构建'} · {labels[key]}
        </span>
      ))}
    </>
  )
}
export function Distribution({ counts }: { counts: Counts }) {
  return (
    <div className="row">
      {(Object.keys(verdicts) as Verdict[]).map((v) => (
        <span key={v} className={'chip ' + verdicts[v][0]}>
          {verdicts[v][1]} {counts[v]}
        </span>
      ))}
    </div>
  )
}
export function Pager({
  page,
  change,
  locked,
}: {
  page: Page<unknown>
  change: (n: number) => void
  locked?: boolean
}) {
  return (
    <div className="between px-4 py-2 border-t">
      <small>共 {page.total} 条</small>
      <div className="row">
        <button disabled={locked || page.page <= 1} onClick={() => change(page.page - 1)}>
          上一页
        </button>
        第 {page.page} 页
        <button
          disabled={locked || page.page * page.page_size >= page.total}
          onClick={() => change(page.page + 1)}
        >
          下一页
        </button>
      </div>
    </div>
  )
}
export function Attempts({ items }: { items: Attempt[] }) {
  if (!items.length) return <p>暂无执行尝试。</p>
  const extra = items.filter((a) => a.runner === 'schemathesis')
  return (
    <>
      {!!(items.length - extra.length) && (
        <AttemptTable items={items.filter((a) => a.runner !== 'schemathesis')} />
      )}
      {!!extra.length && (
        <>
          <h3 className="my-2">只读边界 · Schemathesis（独立结果）</h3>
          <AttemptTable items={extra} />
        </>
      )}
    </>
  )
}
function AttemptTable({ items }: { items: Attempt[] }) {
  return (
    <div className="tablewrap">
      <table className="compact">
        <thead>
          <tr>
            {['用例 / 尝试', 'Runner', '角色', '结果', 'HTTP', '耗时', '错误码'].map((t) => (
              <th key={t}>{t}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {items.map((a, i) => (
            <tr key={i}>
              <td>
                <code>
                  {a.case_id} · #{a.attempt_no}
                </code>
                <br />
                {a.attempt_id ?? '无尝试 ID'}
              </td>
              <td>
                <code>{a.runner ?? 'httpx'}</code>
              </td>
              <td>
                {a.role} · {a.is_mutating ? '写' : '只读'}
              </td>
              <td>
                <code>{a.exec_status}</code>
                {a.exec_status === 'UNKNOWN_OUTCOME' && (
                  <p className="danger">结果未知，请人工核查</p>
                )}
                {a.exec_status === 'PASSED_CUSTOM' && <p>自定义通过，不改变原需求判定</p>}
              </td>
              <td>{a.actual_status ?? '—'}</td>
              <td>{a.duration_ms === null ? '—' : a.duration_ms + ' ms'}</td>
              <td>{a.error_code ?? '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
export function History({ items }: { items: Review[] }) {
  return (
    <>
      {items.map((r, i) => (
        <article className="py-3 border-t" key={i}>
          <div className="row">
            <strong>{decisions[r.decision]}</strong>
            <code>发现 {r.finding_id}</code>
            <span className="badge">
              {r.report_revision === null ? '线下核对' : '报告 r' + r.report_revision}
            </span>
            {r.promote_to_memory && <span className="badge">已记为项目规则</span>}
            {r.attempt_id && <code>尝试 {r.attempt_id}</code>}
          </div>
          <p className="my-1">{r.reason}</p>
          <small>
            {r.reviewer} · {r.created_at}
          </small>
        </article>
      ))}
    </>
  )
}
