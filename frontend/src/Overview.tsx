import { useEffect, useRef, useState } from 'react'
import { api, ApiError, authSignal, collect, Intent } from './api.ts'
import { compatible, conflicts, delivery, modes, statuses } from './domain.ts'
import type { Latest, Mode, ProjectQuery, ProjectRow, Status } from './types.ts'
import { Icon, Notice, Skeleton, Title, batchLink, settings, useAction, useLoad } from './ui.tsx'

function gate(latest: Latest | null) {
  if (latest?.status === 'WAITING_HUMAN') return 'plan'
  if (latest?.status === 'WAITING_PRIVACY') return 'privacy'
}
function Recommendation({ latest }: { latest: Latest }) {
  const [tone, text] = delivery(latest.delivery_recommendation)
  return <span className={'badge ' + tone}>{text}</span>
}
function Verdicts({ latest }: { latest: Latest }) {
  const c = latest.counts
  return (
    <div className="verdicts grid gap-1 tabular-nums w-fit">
      <span className="chip pass">通过 {c.pass}</span>
      <span className="chip fail">确认不通过 {c.fail_confirmed}</span>
      <span className="chip missing">证据不足 {c.insufficient_evidence}</span>
      <span className="chip review">待人工复核 {c.needs_human_review}</span>
    </div>
  )
}

export function Overview() {
  const [query, setQuery] = useState<ProjectQuery>({ page: 1, page_size: 20 })
  const [search, setSearch] = useState('')
  const { data, error, loading, refresh } = useLoad(async (signal) => {
    const result = await api.projects(query, signal)
    const scopes = new Map<string, boolean>()
    await Promise.all(
      result.items.map(async (row) => {
        const latest = row.latest_batch
        if (latest?.status !== 'REPORT_READY') return
        try {
          const frozen = await api.batch(latest.batch_id, signal)
          if (frozen.project_id === row.project_id && frozen.batch_id === latest.batch_id)
            scopes.set(
              latest.batch_id,
              frozen.mode === 'static_only' || frozen.execution_scope === 'static_only',
            )
        } catch {
          /* Keep OP-01 usable when the frozen scope is unavailable. */
        }
      }),
    )
    return { result, scopes }
  }, JSON.stringify(query))
  const action = useAction()
  const intents = useRef(new Map<string, Intent>())
  const filter = (part: ProjectQuery) => setQuery((q) => ({ ...q, ...part, page: 1 }))
  useEffect(() => {
    const timer = setTimeout(() => {
      if (search.trim() !== (query.q ?? '')) filter({ q: search.trim() || undefined })
    }, 300)
    return () => clearTimeout(timer)
  }, [search, query.q])
  function start(row: ProjectRow) {
    const p = row.project_id
    const intent = intents.current.get(p) ?? new Intent()
    intents.current.set(p, intent)
    action.run(
      p,
      async (live) => {
        if (row.strict_offline || row.mode === 'static_only') {
          const { config, routing } = await api.project(p)
          if (!live()) return
          const models =
            config.strict_offline &&
            (config.ai_provider_mode === 'byom_api' ||
              !!config.retrieval_config?.code_rag_enabled ||
              !!routing?.routes.embedding ||
              !!routing?.routes.cross_verify)
              ? await collect(api.profiles, authSignal)
              : []
          const model = models.find((m) => m.id === config.ai_profile_id)
          if (
            config.strict_offline &&
            routing &&
            (config.ai_provider_mode === 'byom_api'
              ? Object.values(routing.effective).some(
                  (id) => id && !models.some((m) => m.id === id && compatible(m, true)),
                )
              : [routing.routes.embedding, routing.routes.cross_verify].some(
                  (id) => id && !models.some((m) => m.id === id && compatible(m, true)),
                ))
          )
            throw new ApiError(400, {
              code: 'STRICT_OFFLINE_CONFLICT',
              message: '节点路由包含非本机配置，请在模型设置核对有效绑定。',
            })
          if (!live()) return
          const issues = conflicts(config, model)
          if (issues.length)
            throw new ApiError(400, {
              code: 'STRICT_OFFLINE_CONFLICT',
              message: issues.map((i) => i.message).join(' '),
            })
        }
        const next = await api.start(p, intent)
        if (live() && (!next.project_id || next.project_id === p))
          location.hash = batchLink(p, next.batch_id)
      },
      (e) => {
        if (
          e instanceof ApiError &&
          ['STATE_CONFLICT', 'IDEMPOTENCY_CONFLICT'].includes(e.problem.code)
        )
          intent.reset()
        refresh()
      },
    )
  }
  const result = data?.result
  const busy = !!action.busy || loading
  const filtered = query.mode || query.status || query.q
  return (
    <>
      <Title title="项目总览" subtitle="查看最近批次的审查结果，处理隐私授权与人工确认。">
        <a className="btn primary" href="#/projects/new">
          <Icon name="add" />
          新建项目
        </a>
      </Title>
      {result?.items
        .filter((row) => gate(row.latest_batch))
        .map(({ name, project_id, latest_batch: l }) => (
          <section key={project_id} className="between notice missing">
            <div className="row">
              <Icon name="pause_circle" />
              <strong>{name}</strong> · 批次 {l!.batch_id} · {statuses[l!.status]}
            </div>
            <a className="btn primary" href={batchLink(project_id, l!.batch_id, gate(l))}>
              {gate(l) === 'plan' ? '去人工确认' : '核对待发内容'}
              <Icon name="arrow_forward" />
            </a>
          </section>
        ))}
      <div className="between">
        <label className="search">
          <Icon name="search" />
          <input
            aria-label="搜索项目名称"
            placeholder="搜索项目名称…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            type="search"
          />
        </label>
        <div className="row">
          <div className="segments">
            {(['', ...Object.keys(modes)] as (Mode | '')[]).map((m) => (
              <button
                key={m}
                aria-pressed={(query.mode ?? '') === m}
                onClick={() => filter({ mode: m || undefined })}
              >
                {m ? modes[m] : '全部模式'}
              </button>
            ))}
          </div>
          <select
            aria-label="批次状态"
            value={query.status ?? ''}
            onChange={(e) => filter({ status: (e.target.value as Status) || undefined })}
          >
            <option value="">全部状态</option>
            {Object.entries(statuses).map(([v, t]) => (
              <option key={v} value={v}>
                {t}
              </option>
            ))}
          </select>
          <button
            disabled={busy}
            onClick={refresh}
            title="刷新"
            aria-label="刷新"
            className="square"
          >
            <Icon name="refresh" />
          </button>
        </div>
      </div>
      <Notice>{action.error}</Notice>
      {error && (
        <Notice>
          {error} {data && '列表可能已过期。'} <button onClick={refresh}>重试</button>
        </Notice>
      )}
      {loading ? (
        <Skeleton />
      ) : (
        result && (
          <>
            {result.items.length ? (
              <div className="tablewrap">
                <table>
                  <thead>
                    <tr>
                      {[
                        '项目与模式',
                        '当前版本',
                        '批次冻结版本',
                        '四档结论分布',
                        '最近批次',
                        '交付建议',
                        '快捷操作',
                      ].map((t) => (
                        <th key={t}>{t}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {result.items.map((row) => {
                      const { project_id: p, latest_batch: l } = row
                      const next = gate(l),
                        active = l && !['REPORT_READY', 'CANCELLED', 'FAILED'].includes(l.status)
                      return (
                        <tr key={p}>
                          <td>
                            <a className="strong" href={settings(p)}>
                              {row.name}
                            </a>
                            <div className="row mt-2">
                              <span className="badge">{modes[row.mode]}</span>
                              <small>
                                {row.environment}
                                {row.strict_offline ? ' · 严格离线' : ''}
                              </small>
                            </div>
                          </td>
                          <td>
                            <code>{row.version_ref}</code>
                          </td>
                          <td>
                            <code>{l?.version_ref ?? '—'}</code>
                          </td>
                          <td>{l ? <Verdicts latest={l} /> : '—'}</td>
                          <td>
                            {l ? (
                              <>
                                <a href={batchLink(p, l.batch_id, next)}>{statuses[l.status]}</a>
                                <small className="block mt-1">{l.batch_id}</small>
                                {l.status === 'REPORT_READY' &&
                                  (data.scopes.get(l.batch_id) ? (
                                    <small>纯静态完成</small>
                                  ) : (
                                    !data.scopes.has(l.batch_id) && <small>范围未取得</small>
                                  ))}
                              </>
                            ) : (
                              '未审查'
                            )}
                          </td>
                          <td>{l ? <Recommendation latest={l} /> : '—'}</td>
                          <td>
                            <div className="row">
                              <a
                                className="btn square"
                                title="项目设置"
                                aria-label={row.name + ' 项目设置'}
                                href={settings(p)}
                              >
                                <Icon name="settings" />
                              </a>
                              {active ? (
                                <a className="btn" href={batchLink(p, l.batch_id, next)}>
                                  {next ? statuses[l.status] : '查看进度'}
                                </a>
                              ) : (
                                <button disabled={busy || !!error} onClick={() => start(row)}>
                                  {action.busy === p ? '启动中…' : '发起审查'}
                                </button>
                              )}
                              {l?.status === 'REPORT_READY' && (
                                <a
                                  title="查看报告"
                                  className="btn square"
                                  href={batchLink(p, l.batch_id, 'report')}
                                  aria-label="查看报告"
                                >
                                  <Icon name="summarize" />
                                </a>
                              )}
                            </div>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="empty panel">
                <Icon name="folder_open" />
                <h2>
                  {filtered ? '没有匹配的项目' : result.total ? '本页暂无项目' : '尚未创建项目'}
                </h2>
                {filtered ? (
                  <button
                    onClick={() => {
                      setSearch('')
                      setQuery({ page: 1, page_size: 20 })
                    }}
                  >
                    清空筛选
                  </button>
                ) : (
                  <a className="btn primary" href="#/projects/new">
                    新建项目
                  </a>
                )}
              </div>
            )}
            <div className="between">
              <small>共 {result.total} 个项目 · 凭证仅保存在本机会话中</small>
              <div className="row">
                <button
                  disabled={busy || result.page <= 1}
                  onClick={() => setQuery({ ...query, page: result.page - 1 })}
                >
                  上一页
                </button>
                <span>第 {result.page} 页</span>
                <button
                  disabled={busy || result.page * result.page_size >= result.total}
                  onClick={() => setQuery({ ...query, page: result.page + 1 })}
                >
                  下一页
                </button>
              </div>
            </div>
          </>
        )
      )}
    </>
  )
}
