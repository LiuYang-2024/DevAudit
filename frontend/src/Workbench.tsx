import { useEffect, useRef, useState } from 'react'
import { index as searchIndex } from './search.ts'
import { api, ApiError, Intent } from './api.ts'
import { categories, delivery } from './domain.ts'
import {
  decisions,
  readReport,
  reviewBody,
  canPromote,
  stepFocus,
  unknownWrites,
  verdicts,
} from './batchState.ts'
import { Attempts, History, Pager, useSubmission, type Context } from './BatchUI.tsx'
import { M3EvidenceBlocks } from './M3Evidence.tsx'
import { ManageRules, memoryLabels } from './MemoryRules.tsx'
import type { Evidence, Finding, Review, Verdict } from './types.ts'
import { focusField, graphLink, Icon, Notice, Skeleton, useAction, useLoad } from './ui.tsx'

export function Tags({ item: f }: { item: Finding }) {
  const [tone, label] = verdicts[f.verdict]
  return (
    <span className="row">
      <span className={'chip ' + tone}>{label}</span>
      <span className="badge">{f.severity}</span>
      <span className={'badge ' + (f.is_blocking ? 'fail' : '')}>
        {f.is_blocking ? '阻断' : '非阻断'}
      </span>
    </span>
  )
}

export function Workbench(ctx: Context & { initial?: string; initialPage?: number }) {
  const [page, setPage] = useState(ctx.initialPage ?? 1)
  const [filter, setFilter] = useState<Verdict>()
  const [severity, setSeverity] = useState('')
  const [blocking, setBlocking] = useState(false)
  const [selected, select] = useState(ctx.initial ?? '')
  const [reviewing, setReviewing] = useState(false)
  const list = useRef<HTMLDivElement>(null)
  const key = ctx.epoch + '-' + page
  const rows = useLoad(
    async (signal) => ({
      key,
      result: await api.findings(ctx.batch.batch_id, { page, page_size: 20 }, signal),
    }),
    key,
  )
  const result = rows.data?.key === key ? rows.data.result : undefined
  const stale = !!(
    selected &&
    ctx.initialPage &&
    selected === ctx.initial &&
    result &&
    !result.items.some((f) => f.finding_id === selected)
  )
  useEffect(() => {
    if (stale) searchIndex.remove('findings', selected)
  }, [stale, selected])
  const visible =
    result?.items.filter(
      (f) =>
        (!filter || f.verdict === filter) &&
        (!severity || f.severity === severity) &&
        (!blocking || f.is_blocking),
    ) ?? []
  useEffect(() => {
    function move(e: KeyboardEvent) {
      if (
        e.ctrlKey ||
        e.altKey ||
        e.metaKey ||
        e.isComposing ||
        !(e.target instanceof HTMLElement) ||
        !list.current ||
        e.defaultPrevented
      )
        return
      const items = Array.from(
        list.current.querySelectorAll<HTMLButtonElement>('button[data-finding]'),
      )
      const index = stepFocus(
        e.key.toLowerCase(),
        items.indexOf(e.target as HTMLButtonElement),
        items.length,
        !!e.target.closest('input,textarea,select,[contenteditable],dialog'),
      )
      if (index !== null) {
        e.preventDefault()
        items[index].focus()
      }
    }
    document.addEventListener('keydown', move)
    return () => document.removeEventListener('keydown', move)
  }, [])
  return (
    <div className="split">
      <section aria-label="发现清单" className="list-side">
        <div className="tools">
          <div className="row">
            {(Object.keys(verdicts) as Verdict[]).map((v) => (
              <button
                key={v}
                className={'chip ' + verdicts[v][0]}
                aria-pressed={v === filter}
                onClick={() => setFilter(filter === v ? undefined : v)}
              >
                {verdicts[v][1]} {result?.items.filter((i) => i.verdict === v).length ?? '—'}
              </button>
            ))}
          </div>
          <div className="between">
            <div className="row">
              <select
                aria-label="严重性"
                value={severity}
                onChange={(e) => setSeverity(e.target.value)}
              >
                <option value="">全部严重性</option>
                {['Critical', 'High', 'Medium', 'Low', 'Info'].map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
              <label className="check">
                <input
                  type="checkbox"
                  checked={blocking}
                  onChange={(e) => setBlocking(e.target.checked)}
                />
                仅阻断
              </label>
            </div>
            <small>仅筛选本页 · J / K 移动，回车打开</small>
          </div>
        </div>
        <div ref={list} className="list-scroll">
          {rows.loading ? (
            <Skeleton />
          ) : rows.error ? (
            <Notice>
              {rows.error} <button onClick={rows.refresh}>重试</button>
            </Notice>
          ) : !visible.length ? (
            <div className="empty">
              <Icon name="search_off" />
              <p>
                {result?.items.length
                  ? '本页没有符合筛选条件的发现。'
                  : '暂无发现不等于通过。请核对批次阶段及未测范围。'}
              </p>
            </div>
          ) : (
            visible.map((f) => (
              <button
                key={f.finding_id}
                data-finding={f.finding_id}
                disabled={reviewing}
                className="record"
                aria-pressed={selected === f.finding_id}
                onClick={() => select(f.finding_id)}
              >
                <span className="row">
                  <code>{f.req_id ?? f.checkpoint_id}</code>
                  <small>
                    {categories[f.category]} · {f.evidence_source}
                  </small>
                </span>
                <strong>{f.title}</strong>
                <code>{f.location_ref ?? '暂无定位'}</code>
                <Tags item={f} />
              </button>
            ))
          )}
        </div>
        {result && (
          <Pager
            page={result}
            locked={reviewing || rows.loading}
            change={(n) => {
              setPage(n)
              setFilter(undefined)
              setSeverity('')
              setBlocking(false)
              select('')
            }}
          />
        )}
      </section>
      <section className="detail stack" aria-label="证据详情面板">
        {selected && ctx.initialPage && !result && !rows.data ? (
          rows.error ? (
            <Notice>{rows.error}</Notice>
          ) : (
            <Skeleton />
          )
        ) : stale ? (
          <Notice>原发现已失效或分页已变化，请重新选择。</Notice>
        ) : selected ? (
          <EvidencePane key={selected} ctx={ctx} id={selected} onBusy={setReviewing} />
        ) : (
          <div className="empty">
            <Icon name="fact_check" />
            <h2>选择发现查看证据</h2>
            <p>按 J 或 K 移动焦点，按回车查看详情。</p>
          </div>
        )}
      </section>
    </div>
  )
}

function EvidencePane({
  id,
  ctx,
  onBusy,
}: {
  id: string
  ctx: Context
  onBusy: (v: boolean) => void
}) {
  const { batch: b, epoch, refresh, locked } = ctx
  const [tab, setTab] = useState<number>()
  const [decision, choose] = useState<Review['decision']>()
  const [promote, setPromote] = useState(false)
  const [reason, setReason] = useState('')
  const [attempt, setAttempt] = useState('')
  const [notice, setNotice] = useState('')
  const [intent] = useState(() => new Intent())
  const action = useAction()
  useSubmission(action.busy, ctx.setSubmitting)
  const ready = b.status === 'REPORT_READY'
  const data = useLoad(async (signal) => {
    const [item, report] = await Promise.all([
      api.evidence(id, signal),
      ready ? readReport(b, signal) : undefined,
    ])
    if (
      item.finding_id !== id ||
      (ctx.batch.status === 'REPORT_READY' &&
        report &&
        !report.entries.some((f) => f.finding_id === id))
    ) {
      searchIndex.remove('findings', id)
      throw new ApiError(404, { code: 'NOT_FOUND', message: '资源不可见' })
    }
    return { item, report, epoch }
  }, String(epoch))
  useEffect(() => {
    choose(undefined)
    setPromote(false)
    setAttempt('')
  }, [epoch, b.report_revision])
  useEffect(() => {
    if (!data.loading && data.data?.epoch === epoch && (notice || action.error))
      focusField('review-result')
  }, [data.loading, data.data, epoch, notice, action.error])
  const f = data.data?.item
  if (data.loading || (!data.error && data.data?.epoch !== epoch)) return <Skeleton />
  if (data.error || !f)
    return (
      <Notice>
        {data.error || '证据不可用。'} <button onClick={refresh}>重新核对</button>
      </Notice>
    )
  const unknown = unknownWrites(f)
  const offline = ['CANCELLED', 'FAILED'].includes(b.status)
  const allowed = ready || (offline && !!unknown.length)
  const busy = locked || !!action.busy
  const report = data.data?.report
  const black = b.mode === 'blackbox'
  const hit = report?.memory_hits?.find((h) => h.finding_id === id)
  const rule = f.memory_rule_id ?? hit?.memory_rule_id
  const applied = f.applied_memory_decision ?? hit?.applied_memory_decision
  const effective =
    hit?.effective ??
    !f.reviews.some((r) => r.report_revision !== null && r.report_revision <= b.report_revision)
  const currentTab =
    tab ??
    (f.checkpoint_id === 'CP-09' && f.exchange
      ? 3
      : f.checkpoint_id === 'CP-04' && f.diff
        ? 2
        : black
          ? 1
          : 0)
  const texts = [
    black ? null : f.code_location,
    f.requirement,
    f.diff,
    f.exchange && JSON.stringify(f.exchange, null, 2),
  ]
  function submit(item: Evidence) {
    if (!decision) return
    const body = reviewBody(b, item, decision, reason, attempt, promote)
    if (!body) {
      action.setError(!reason.trim() ? '请填写复核理由。' : '请选择关联的未知写尝试。')
      focusField(!reason.trim() ? 'review-reason' : 'review-attempt')
      return
    }
    setNotice('')
    setPromote(false)
    onBusy(true)
    void action
      .run(
        'review',
        async (live, signal) => {
          const result = await api.review(id, body, intent, signal)
          if (!live()) return
          setNotice(
            result.report_revision === null
              ? '已核对尝试 ' + result.resolved_attempt_id + '，批次终态保持不变。'
              : '已追加复核，报告更新至 r' +
                  result.report_revision +
                  ' · ' +
                  delivery(result.delivery_recommendation)[1],
          )
          setReason('')
          choose(undefined)
          setAttempt('')
          await refresh()
        },
        (e) => {
          if (e instanceof ApiError && e.problem.code === 'MEMORY_RULE_CONFLICT') {
            intent.reset()
            action.setError(
              '记忆规则冲突，本次复核未保存。请先管理已有规则，或重新选择决定并取消勾选，仅提交复核。',
            )
          }
          if (e instanceof ApiError && e.problem.code === 'BATCH_VERSION_CONFLICT') {
            intent.reset()
            action.setError('报告修订已变化，已停止提交。请核对最新报告与历史后重新选择结论。')
          }
          choose(undefined)
          setAttempt('')
          void refresh()
        },
      )
      .finally(() => onBusy(false))
  }
  return (
    <>
      <div>
        <div className="row mb-2">
          <code>
            {f.req_id} · {id} · {f.checkpoint_id}
          </code>
          <Tags item={f} />
        </div>
        <h2>{f.title}</h2>
        {black && <p>仅基于契约与运行态观测</p>}
        {rule && applied && (
          <section className="paper stack">
            <h3>
              {effective ? '由人工记忆规则生效（可随时停用）' : '曾命中 · 本修订以人工复核为准'}
            </h3>
            <div className="between">
              <span>
                {rule} · {memoryLabels[applied]} · r{b.report_revision}
              </span>
              <ManageRules project={b.project_id} label="管理规则" historical={rule} />
            </div>
          </section>
        )}
        {(f.checkpoint_id === 'CP-04' || !!f.locations?.length) && (
          <div className="grid gap-3 lg:grid-cols-2 my-3">
            {['手工文档', '实现 / 契约'].map((title, i) => {
              const side = f.locations?.filter(
                (l) => (!black || l.kind !== 'ast') && (l.kind === 'md') === (i === 0),
              )
              return (
                <section key={title} className="paper">
                  <h3>{title}</h3>
                  {side?.length ? (
                    side.map((l, j) => (
                      <div key={j} className="mt-2">
                        <strong>
                          {l.kind} · {l.field ?? '未提供字段'}
                        </strong>
                        <div>
                          <button
                            className="jump"
                            onClick={() => {
                              setTab(l.kind === 'ast' ? 0 : 2)
                              focusField('evidence-content')
                            }}
                          >
                            <code>
                              {l.ref}
                              {!black &&
                                l.start &&
                                ' · L' + l.start + (l.end && l.end !== l.start ? '–' + l.end : '')}
                            </code>
                            <Icon name="arrow_downward" />
                          </button>
                        </div>
                      </div>
                    ))
                  ) : (
                    <p>未提供此侧定位，证据不足。</p>
                  )}
                </section>
              )
            })}
          </div>
        )}
        <p>
          {f.evidence_source} · {f.evidence_scope}
        </p>
      </div>
      <div className="evidence-tabs" aria-label="证据分区">
        {['代码位置', '需求原文', '契约差异', '脱敏实跑报文'].map(
          (t, i) =>
            (!black || i !== 0) && (
              <button key={t} aria-pressed={i === currentTab} onClick={() => setTab(i)}>
                {t}
              </button>
            ),
        )}
      </div>
      <div className="paper" id="evidence-content" tabIndex={-1}>
        {!currentTab && <p className="border-b pb-2 mb-2">{f.location_ref ?? '暂无定位'}</p>}
        <pre>{texts[currentTab] ?? '此项证据不可用或已清理。'}</pre>
      </div>
      <div>
        <h3>证据核验 · {f.evidence_verified ? '引用已核验' : '引用未核验'}</h3>
        <div className="row my-2">
          <span className="badge">路径 {f.path_valid ? '有效' : '无效'}</span>
          <span className="badge">
            符号 {f.symbol_aligned === null ? '不适用' : f.symbol_aligned ? '对齐' : '未对齐'}
          </span>
          <code>{f.evidence_support}</code>
        </div>
        <p>静态声明不能证明运行正确，全局中间件需人工复核。</p>
        <p>下一步 · {f.next_action}</p>
        {f.graph_node_id && b.graph_ready === true && (
          <div className="mt-3">
            <a className="btn" href={graphLink(b.project_id, b.batch_id, f.graph_node_id)}>
              <Icon name="account_tree" />
              在关系图谱中定位
            </a>
          </div>
        )}
      </div>
      {!black && !!f.retrieved_chunks?.length && (
        <details open className="paper stack" aria-label="Code RAG 命中代码片段">
          <summary className="row">
            <strong>Code RAG 命中代码片段（{f.retrieved_chunks.length}）</strong>
            <span className="badge review">仅候选参考，不作终裁</span>
          </summary>
          <small>检索片段仅作定位辅助，不直接判定通过或缺陷。</small>
          <div className="stack">
            {f.retrieved_chunks.map((chunk, idx) => (
              <div key={chunk.chunk_id || idx} className="rag-chunk stack">
                <div className="row">
                  <code>
                    {chunk.file_path}:{chunk.start_line}-{chunk.end_line}
                  </code>
                  {chunk.symbol_name && <span className="badge">{chunk.symbol_name}</span>}
                  {chunk.chunk_kind && <small>{chunk.chunk_kind}</small>}
                  <span className="badge">分值 {chunk.score.toFixed(2)}</span>
                  {chunk.match_mode && <code>{chunk.match_mode}</code>}
                </div>
                {chunk.purged || chunk.summary === null ? (
                  <small>代码片段已清理</small>
                ) : (
                  <pre>{chunk.summary}</pre>
                )}
              </div>
            ))}
          </div>
        </details>
      )}
      <M3EvidenceBlocks
        batchId={b.batch_id}
        finding={black ? { ...f, linter_evidence: null } : f}
      />
      <div>
        <h3 className="mb-2">关联执行尝试</h3>
        <Attempts items={f.attempts_summary} />
      </div>
      <div className="paper stack">
        <h3>人工复核 / 豁免操作</h3>
        {report && (
          <p>
            报告 r{report.report_revision} · {delivery(report.delivery_recommendation)[1]} ·{' '}
            {report.delivery_reasons.join('、')}
          </p>
        )}
        <p>
          {ready
            ? '只追加复核历史，保留原始事实。豁免不计为通过。'
            : offline
              ? allowed
                ? '仅记录线下核对，不重发请求，不改变终态。'
                : '没有可核对且带尝试 ID 的未知写结果。'
              : '报告就绪后可复核，当前阶段禁止操作。'}
        </p>
        <div id="review-result" tabIndex={-1}>
          <Notice tone="pass">{notice}</Notice>
          <Notice>{action.error}</Notice>
          {!rule && <ManageRules project={b.project_id} label="管理规则" />}
        </div>
        <div className="row">
          {(Object.keys(decisions) as Review['decision'][]).map((d) => (
            <button
              key={d}
              disabled={
                busy || !allowed || (d === 'resolve_unknown_outcome' ? !unknown.length : !ready)
              }
              aria-pressed={d === decision}
              className={d === decision ? 'primary' : ''}
              onClick={() => {
                setPromote(false)
                choose(d)
                setAttempt('')
                action.setError('')
              }}
            >
              {decisions[d]}
            </button>
          ))}
        </div>
        {decision === 'resolve_unknown_outcome' && (
          <label>
            关联未知写尝试
            <select
              id="review-attempt"
              value={attempt}
              disabled={busy}
              onChange={(e) => setAttempt(e.target.value)}
            >
              <option value="">请选择</option>
              {unknown.map((a) => (
                <option key={a.attempt_id} value={a.attempt_id}>
                  {a.case_id} · {a.attempt_id} · {a.role}
                </option>
              ))}
            </select>
          </label>
        )}
        {allowed && (
          <>
            <label>
              复核理由 *
              <textarea
                id="review-reason"
                value={reason}
                disabled={busy}
                onChange={(e) => setReason(e.target.value)}
              />
            </label>
            {canPromote(b, f, decision) && decision ? (
              <div className="stack">
                <small>
                  {b.project_id} · {f.role ?? '角色未记录'} · {f.checkpoint_id} ·{' '}
                  {decisions[decision]}。仅精确匹配的后续发现可使用，原扫描事实仍保留。
                </small>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={promote}
                    disabled={busy}
                    onChange={(e) => setPromote(e.target.checked)}
                  />
                  将本次决定记为当前项目规则
                </label>
              </div>
            ) : (
              <small>仅可将报告就绪且具备精确匹配条件的豁免或误报记为规则。</small>
            )}
            <button
              className="primary self-end"
              disabled={busy || !decision}
              onClick={() => submit(f)}
            >
              {action.busy ? '正在提交…' : '提交复核'}
            </button>
          </>
        )}
      </div>
      <div>
        <h3>复核历史</h3>
        {f.reviews.length ? <History items={f.reviews} /> : <p>暂无复核记录。</p>}
      </div>
    </>
  )
}
