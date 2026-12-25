import { useState, useRef, useEffect } from 'react'
import { api, ApiError, collect, explain } from './api.ts'
import type { Kind, Side, Report } from './types.ts'
import { delivery, modes } from './domain.ts'
import { changes, kinds, compareReports, comparePage, consistent, type Pair } from './comparison.ts'
import { batchLink, Notice, Skeleton, useLoad } from './ui.tsx'
import { Consistency, Distribution, History, Pager, Attempts } from './BatchUI.tsx'
import { Tags } from './Workbench.tsx'

function Summary({ title, side }: { title: string; side: Pair['left'] }) {
  const { batch: b, report: r } = side
  const [tone, label] = delivery(r.delivery_recommendation)
  return (
    <section className="paper stack">
      <div className="between">
        <h3>
          {title} · {b.batch_id} · r{r.report_revision}
        </h3>
        <a className="btn" href={batchLink(b.project_id, b.batch_id, 'report')}>
          打开报告
        </a>
      </div>
      <p>
        {b.version_ref} · {modes[b.mode]} · {r.execution_scope} · 严格离线
        {r.strict_offline ? '开' : '关'}
      </p>
      <div className="row">
        <Consistency build={r.build_consistency} contract={r.contract_consistency} />
      </div>
      <Distribution counts={r.counts} />
      <p>
        需求 {r.requirements} · 检查点 {r.checkpoints} · 发现 {r.findings} · 用例 {r.cases}
      </p>
      <div className="row">
        {Object.entries(r.by_status).map(([k, v]) => (
          <span key={k} className="chip">
            {k} · {v}
          </span>
        ))}
        {!Object.keys(r.by_status).length && '暂无执行记录'}
      </div>
      <div>
        <span className={'badge ' + tone}>{label}</span>
        <p>{r.delivery_reasons.join('、') || '暂无建议原因'}</p>
      </div>
      <details>
        <summary>未测与跳过 · {r.untested.length}</summary>
        {r.untested.map((s, i) => (
          <p key={i}>{s}</p>
        ))}
      </details>
      <details>
        <summary>豁免 · {r.exceptions.length}</summary>
        <History items={r.exceptions} />
      </details>
      <details>
        <summary>原始事实 · {r.entries.length}</summary>
        {r.entries.map((f) => (
          <Fact key={f.finding_id} report={r} id={f.finding_id} project={b.project_id} />
        ))}
      </details>
    </section>
  )
}
function Fact({ id, report, project }: { id: string | null; report: Report; project: string }) {
  const f = report.entries.find((f) => f.finding_id === id)
  return f ? (
    <div className="py-2">
      <a
        className="underline"
        href={batchLink(project, report.batch_id) + '/findings/' + f.finding_id}
      >
        {f.finding_id} · {f.title}
      </a>
      <Tags item={f} />
      <code>
        {f.location_ref ?? '未提供定位'} · {f.evidence_source}
      </code>
    </div>
  ) : (
    <p>{id ? '报告中未找到 ' + id : '此侧无关联发现'}</p>
  )
}
export function ComparisonPanel({ project, current }: { project: string; current: string }) {
  const options = useLoad((signal) => collect((q, s) => api.batches(project, q, s), signal))
  const [base, setBase] = useState('')
  const [target, setTarget] = useState(current)
  const [pair, setPair] = useState<Pair>()
  const [kind, setKind] = useState<Kind>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const controller = useRef<AbortController>(undefined)
  useEffect(() => {
    return () => controller.current?.abort()
  }, [])
  const rows = (options.data ?? []).filter((s) => !s.status || s.status === 'REPORT_READY')
  const valid = base !== target && [base, target].every((id) => rows.some((r) => r.batch_id === id))
  function clear() {
    controller.current?.abort()
    setBusy(false)
    setError('')
    setPair(undefined)
    setKind(undefined)
  }
  async function query(filter?: Kind, page = 1, reset = false) {
    if (!valid || busy) return
    const c = (controller.current = new AbortController())
    setBusy(true)
    setError('')
    if (reset) setPair(undefined)
    try {
      const next =
        pair && !reset
          ? {
              ...pair,
              data: await comparePage(project, base, target, page, c.signal, filter, pair.data),
            }
          : await compareReports(project, base, target, c.signal)
      if (!c.signal.aborted) {
        setPair(next)
        setKind(filter)
      }
    } catch (e) {
      if (c.signal.aborted) return
      setError(explain(e))
      setPair(undefined)
      setKind(undefined)
      if (e instanceof ApiError && [409, 404].includes(e.status)) {
        options.refresh()
      }
    } finally {
      if (!c.signal.aborted) setBusy(false)
    }
  }
  function selector(title: string, value: string, other: string, change: (id: string) => void) {
    return (
      <label>
        {title}
        <select
          value={rows.some((s) => s.batch_id === value) ? value : ''}
          disabled={options.loading}
          onChange={(e) => {
            clear()
            change(e.target.value)
          }}
        >
          <option value="">选择已发布批次</option>
          {rows.map((s: Side) => (
            <option key={s.batch_id} value={s.batch_id} disabled={s.batch_id === other}>
              {s.version_ref} · {s.batch_id} · r{s.report_revision}
            </option>
          ))}
        </select>
      </label>
    )
  }
  return (
    <section className="stack border-y py-5">
      <div className="between">
        <h2>历史批次回归对比</h2>
        <button
          disabled={busy || options.loading}
          onClick={() => {
            clear()
            options.refresh()
          }}
        >
          刷新已发布批次
        </button>
      </div>
      <Notice>{error || options.error}</Notice>
      {options.loading ? (
        <div className="fields">
          <Skeleton />
          <Skeleton />
        </div>
      ) : (
        !options.error &&
        (rows.length < 2 ? (
          <p>同项目至少需要两个 REPORT_READY 批次。</p>
        ) : (
          <>
            <div className="fields">
              {selector('基线', base, target, setBase)}
              {selector('目标', target, base, setTarget)}
            </div>
            <button
              className="primary self-end"
              disabled={busy || !valid}
              onClick={() => query(undefined, 1, true)}
            >
              {error ? '重新对比' : '对比'}
            </button>
            {busy && (
              <div className="fields">
                <Skeleton />
                <Skeleton />
              </div>
            )}
            {pair && !busy && (
              <>
                <div className="fields">
                  <Summary title="基线" side={pair.left} />
                  <Summary title="目标" side={pair.right} />
                </div>
                <div className="compare-tabs">
                  {kinds.map((k) => (
                    <button
                      key={k}
                      className={
                        k === 'untested_in_target'
                          ? 'missing'
                          : k === 'fixed_verified'
                            ? 'pass'
                            : ''
                      }
                      aria-pressed={kind === k}
                      onClick={() => query(k === kind ? undefined : k)}
                    >
                      {k === 'untested_in_target' ? '— ' : k === 'fixed_verified' ? '✓ ' : ''}
                      {changes[k]} · {pair.data.counts[k]}
                    </button>
                  ))}
                </div>
                <small>
                  再次选择当前分类可查看全部。本次未测单列，只有目标实跑且符合原预期才可确认为已修复。
                </small>
                {!pair.data.changes.items.length && <p>此范围没有变更。</p>}
                {pair.data.changes.items.map((change, i) => {
                  const ok =
                    consistent(change, pair.right.report) && (!kind || change.kind === kind)
                  const attempts = pair.right.report.case_attempts_summary.filter(
                    (a) => a.attempt_id && change.attempt_ids.includes(a.attempt_id),
                  )
                  return (
                    <article key={i} className="paper stack">
                      <div className="row">
                        <strong>{change.checkpoint_id}</strong>
                        {ok ? (
                          <span
                            className={
                              'badge ' +
                              (change.kind === 'fixed_verified'
                                ? 'pass'
                                : change.kind === 'untested_in_target'
                                  ? 'missing'
                                  : 'review')
                            }
                          >
                            {change.kind === 'fixed_verified'
                              ? '✓ '
                              : change.kind === 'untested_in_target'
                                ? '— '
                                : ''}
                            {changes[change.kind]}
                          </span>
                        ) : (
                          <Notice>分类与目标证据不一致，请人工核对。</Notice>
                        )}
                        <p>{change.reason}</p>
                      </div>
                      <div className="fields">
                        <div>
                          <h3>基线事实</h3>
                          <Fact
                            project={project}
                            report={pair.left.report}
                            id={change.base_finding_id}
                          />
                        </div>
                        <div>
                          <h3>目标结果</h3>
                          <Fact
                            project={project}
                            report={pair.right.report}
                            id={change.target_finding_id}
                          />
                          <code>尝试 · {change.attempt_ids.join('、') || '无'}</code>
                          {!!attempts.length && <Attempts items={attempts} />}
                        </div>
                      </div>
                    </article>
                  )
                })}
                <Pager page={pair.data.changes} change={(p) => query(kind, p)} />
              </>
            )}
          </>
        ))
      )}
    </section>
  )
}
