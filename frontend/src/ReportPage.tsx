import { useEffect, useRef, useState } from 'react'
import { api, ApiError } from './api.ts'
import { ManageRules, memoryLabels } from './MemoryRules.tsx'
import { delivery, modes } from './domain.ts'
import { batchLink, Icon, Notice, Skeleton, useAction, useLoad } from './ui.tsx'
import { readReport, revisionNumber, saveFile } from './batchState.ts'
import {
  Attempts,
  Consistency,
  Distribution,
  History,
  useSubmission,
  type Context,
} from './BatchUI.tsx'
import { ComparisonPanel } from './ComparisonPanel.tsx'
import { Tags } from './Workbench.tsx'
import type { Report } from './types.ts'

export function ReportPage(ctx: Context) {
  const { batch: b } = ctx
  if (b.status !== 'REPORT_READY')
    return (
      <div className="empty">
        <Icon name="summarize" />
        <h2>{b.status === 'REPORT_GENERATING' ? '正在生成报告' : '报告尚不可用'}</h2>
        <p>报告就绪后可查看交付建议和未测项。</p>
        <button disabled>下载报告</button>
      </div>
    )
  return <Current {...ctx} />
}
function Current({ batch: b, epoch, locked, refresh, setSubmitting }: Context) {
  const retry = useRef(false)
  const [downloadError, setDownloadError] = useState('')
  const data = useLoad(async (signal) => {
    try {
      return { epoch, report: await readReport(b, signal) }
    } catch (e) {
      if (!signal.aborted && e instanceof ApiError && e.status === 409 && !retry.current) {
        retry.current = true
        void refresh()
      }
      throw e
    }
  }, String(epoch))
  useEffect(() => {
    if (data.data?.epoch === epoch) retry.current = false
  }, [data.data, epoch])
  if (data.error)
    return (
      <Notice>
        {data.error} <button onClick={refresh}>重新读取报告</button>
      </Notice>
    )
  if (data.loading || data.data?.epoch !== epoch) return <Skeleton />
  const r = data.data.report
  const [tone, label] = delivery(r.delivery_recommendation)
  return (
    <article className="sheet stack">
      <header className="stack">
        <div className="between">
          <h1>验收报告 · r{r.report_revision}</h1>
          <span className={'badge recommendation ' + tone}>{label}</span>
        </div>
        <p>交付建议按复核后的有效结论计算。{r.delivery_reasons.length ? '' : '暂无建议原因。'}</p>
        {!!r.delivery_reasons.length && (
          <ul>
            {r.delivery_reasons.map((reason, i) => (
              <li key={i}>{reason}</li>
            ))}
          </ul>
        )}
        <div className="row">
          <span className="badge">模式 · {r.mode ? modes[r.mode] : '未记录'}</span>
          <span>
            {r.observation_boundary ??
              (r.mode === 'blackbox' ? '仅基于契约与运行态观测' : '观测边界未记录')}
          </span>
          <Consistency build={r.build_consistency} contract={r.contract_consistency} />
          <span className="badge">
            实际范围 · {r.execution_scope === 'dynamic' ? '动态验证' : '纯静态 · 未实测'}
          </span>
          <span className="badge">严格离线 · {r.strict_offline ? '开启' : '关闭'}</span>
        </div>
      </header>
      <div className="metrics">
        {[
          ['需求', r.requirements],
          ['检查项', r.checkpoints],
          ['发现', r.findings],
          ['用例', r.cases],
        ].map(([name, value]) => (
          <div key={name}>
            <small>{name}</small>
            <h2>{value}</h2>
          </div>
        ))}
      </div>
      <div className="between">
        <h3>原始发现口径</h3>
        <Distribution counts={r.counts} />
      </div>
      <section className="paper stack">
        <div className="between">
          <h2>人工记忆命中 · {r.memory_hits?.length ?? '未记录'}</h2>
          <ManageRules project={b.project_id} label="管理当前项目规则" />
        </div>
        {!!r.memory_hits?.length && (
          <p>首发时冻结。由人工记忆规则生效（可随时停用），本批人工复核优先。</p>
        )}
        {r.memory_hits?.map((h) => {
          const entry = r.entries.find((f) => f.finding_id === h.finding_id)
          return (
            <div className="between" key={h.finding_id}>
              <a
                className="btn"
                href={batchLink(b.project_id, b.batch_id) + '/findings/' + h.finding_id}
              >
                查看详情 · {h.finding_id}
              </a>
              {entry && <Tags item={entry} />}
              <code>{h.memory_rule_id}</code>
              <span>
                {memoryLabels[h.applied_memory_decision]} ·{' '}
                {h.effective ? '本修订生效' : '已由人工复核覆盖'}
              </span>
            </div>
          )
        })}
      </section>
      <Notice>{downloadError}</Notice>
      <Downloads
        onError={setDownloadError}
        key={epoch}
        report={r}
        locked={locked}
        refresh={refresh}
        setSubmitting={setSubmitting}
      />
      <ComparisonPanel key={epoch} project={b.project_id} current={b.batch_id} />
      <h2>执行摘要</h2>
      <div className="row">
        <small>每个用例的最后一次结果</small>
        {Object.keys(r.by_status).length ? (
          Object.entries(r.by_status).map(([k, n]) => (
            <span key={k} className="chip">
              {k} · {n}
            </span>
          ))
        ) : (
          <p>暂无执行记录</p>
        )}
      </div>
      <details className="paper">
        <summary>全部执行尝试 · {r.case_attempts_summary.length}</summary>
        <Attempts items={r.case_attempts_summary} />
      </details>
      <details className="paper" open>
        <summary>未测项与原因 · {r.untested.length}</summary>
        {r.untested.length ? (
          <ul>
            {r.untested.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ul>
        ) : (
          <p>没有记录未测项。</p>
        )}
      </details>
      <details className="paper">
        <summary>已批准豁免 · {r.exceptions.length}</summary>
        {r.exceptions.length ? <History items={r.exceptions} /> : <p>暂无豁免。</p>}
      </details>
      <div className="between">
        <h2>证据索引</h2>
        <a className="btn" href={batchLink(b.project_id, b.batch_id)}>
          查看证据与复核
        </a>
      </div>
      {!r.entries.length && <p>暂无证据记录，请核对未测范围。</p>}
      {r.entries.map((f) => (
        <details key={f.finding_id} className="paper">
          <summary>
            {f.finding_id} · {f.title}
          </summary>
          <div className="stack">
            <Tags item={f} />
            <code>
              {f.req_id} · {f.checkpoint_id} · {f.location_ref ?? '暂无定位'}
            </code>
            <p>
              {f.evidence_source} · {f.evidence_scope}
            </p>
            <p>下一步 · {f.next_action}</p>
          </div>
        </details>
      ))}
    </article>
  )
}

function Downloads({
  report: r,
  locked,
  refresh,
  onError,
  setSubmitting,
}: {
  onError: (text: string) => void
  report: Report
  locked: boolean
  refresh: Context['refresh']
  setSubmitting: Context['setSubmitting']
}) {
  const [input, setInput] = useState(String(r.report_revision))
  const [result, setResult] = useState('')
  const [stale, setStale] = useState(false)
  const action = useAction()
  useSubmission(action.busy, setSubmitting)
  const version = revisionNumber(input, r.report_revision)
  const busy = locked || !!action.busy || stale
  function download(format: 'md' | 'html') {
    if (!version || busy) return
    setResult('')
    onError('')
    action.run(
      format,
      async (live, signal) => {
        const { blob, revision } = await api.downloadReport(r.batch_id, format, version, signal)
        if (!live()) return
        saveFile(blob, r.batch_id + '-r' + revision + '.' + format)
        setResult('已下载报告 r' + revision + ' · ' + format.toUpperCase())
      },
      (e) => {
        setStale(true)
        onError(
          e instanceof ApiError && e.problem.code === 'BATCH_VERSION_CONFLICT'
            ? '报告修订号不符，文件已丢弃。请核对重读结果。'
            : '下载失败，请核对重读结果后重新选择。',
        )
        void refresh()
      },
    )
  }
  return (
    <div className="paper stack">
      <div className="between">
        <label className="check">
          下载修订{' '}
          <input
            type="number"
            min={1}
            max={r.report_revision}
            value={input}
            disabled={busy}
            onChange={(e) => setInput(e.target.value)}
          />{' '}
          / 当前 r{r.report_revision}
        </label>
        <div className="row">
          {(['html', 'md'] as const).map((f) => (
            <button key={f} disabled={!version || busy} onClick={() => download(f)}>
              <Icon name="download" />
              {action.busy === f ? '下载中…' : f === 'md' ? 'Markdown' : 'HTML'}
            </button>
          ))}
        </div>
      </div>
      <small>页面展示当前修订，输入较早的修订号可下载对应历史快照。</small>
      {!version && <Notice>请输入 1 至 {r.report_revision} 之间的整数。</Notice>}
      <Notice tone="pass">{result}</Notice>
      <Notice>{action.error}</Notice>
      {stale && <button onClick={refresh}>刷新报告后重新选择</button>}
    </div>
  )
}
