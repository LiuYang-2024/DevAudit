import { useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError, explain, Intent } from './api.ts'
import { batchLink, Icon, Modal, Notice, Skeleton, useAction } from './ui.tsx'
import { modes, statuses } from './domain.ts'
import { cancellable, terminal } from './batchState.ts'
import { observe } from './progress.ts'
import { Consistency, Distribution } from './BatchUI.tsx'
import { SecretDialog } from './Secrets.tsx'
import type { BatchDetail, BatchEvent } from './types.ts'
import { Workbench } from './Workbench.tsx'
import { Privacy } from './Privacy.tsx'
import { PlanPage } from './PlanPage.tsx'
import { ReportPage } from './ReportPage.tsx'
import { GraphPage } from './GraphPage.tsx'

export function BatchPage({
  p,
  b,
  tab,
  finding,
  page,
  focus,
}: {
  finding?: string
  page?: number
  focus?: string
  p: string
  b: string
  tab: 'workbench' | 'graph' | 'privacy' | 'plan' | 'report'
}) {
  const [batch, setBatch] = useState<BatchDetail>()
  const [error, setError] = useState('')
  const [epoch, setEpoch] = useState(0)
  const [loading, setLoading] = useState(true)
  const [message, setMessage] = useState<BatchEvent>()
  const [offline, setOffline] = useState(false)
  const [confirm, setConfirm] = useState<number>()
  const [model, setModel] = useState<string>()
  const [refill, setRefill] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [intent] = useState(() => new Intent())
  const action = useAction()
  const ref = useRef<AbortController>(undefined)
  const last = useRef<BatchDetail>(undefined)
  const forceRefresh = useRef(false)
  const read = useCallback(
    async (force = false) => {
      ref.current?.abort()
      const c = (ref.current = new AbortController())
      if (force) forceRefresh.current = true
      setLoading(true)
      try {
        const next = await api.batch(b, c.signal)
        if (c.signal.aborted) return
        if (next.project_id !== p || next.batch_id !== b)
          throw new ApiError(404, { code: 'NOT_FOUND', message: '资源不可见' })
        const old = last.current
        if (
          old &&
          (next.version < old.version ||
            next.report_revision < old.report_revision ||
            (old.cancel_requested && !next.cancel_requested && !terminal(next.status)))
        )
          throw new ApiError(409, { code: 'BATCH_VERSION_CONFLICT', message: '读取到旧批次。' })
        last.current = next
        setBatch(next)
        setError('')
        if (
          forceRefresh.current ||
          old?.status !== next.status ||
          old?.version !== next.version ||
          old?.report_revision !== next.report_revision ||
          old?.graph_ready !== next.graph_ready
        )
          setEpoch((n) => n + 1)
        forceRefresh.current = false
        // The stage notification can beat the response to OP-17 or OP-26.
        if (
          old &&
          old.status !== next.status &&
          ((tab === 'privacy' && old.status === 'WAITING_PRIVACY') ||
            (tab === 'plan' && old.status === 'WAITING_HUMAN'))
        )
          location.hash = batchLink(p, b)
        return next
      } catch (e) {
        if (!c.signal.aborted) {
          setError(explain(e))
          if (e instanceof ApiError && e.status === 404) setBatch(undefined)
        }
      } finally {
        if (!c.signal.aborted) setLoading(false)
      }
    },
    [p, b, tab],
  )
  const refresh = useCallback(() => read(true), [read])
  useEffect(() => {
    void refresh()
    return () => ref.current?.abort()
  }, [refresh])
  const watching = !!batch && !terminal(batch.status)
  useEffect(() => {
    if (!watching || !last.current) return
    const c = new AbortController()
    void observe(last.current, c.signal, read, (event) => {
      setOffline(!event)
      setMessage(event)
    })
    return () => c.abort()
  }, [watching, read])
  const reload = (
    <button disabled={loading || submitting || !!action.busy} onClick={refresh}>
      <Icon name="refresh" />
      刷新
    </button>
  )
  if (!batch)
    return loading ? (
      <Skeleton />
    ) : (
      <Notice>
        {error} {reload}
      </Notice>
    )
  const locked = loading || !!error || !!action.busy
  const context = { batch, locked, refresh, epoch, setSubmitting }
  const { status, cancel_requested, missing_roles: roles } = batch
  const home = batchLink(p, b)
  const work = tab === 'workbench'
  function cancel(version: number) {
    setConfirm(undefined)
    action.run(
      'cancel',
      async (live) => {
        const result = await api.cancel(b, version, intent)
        if (!live()) return
        const old = last.current
        if (result.cancel_requested && result.batch_id === b && old && !terminal(old.status)) {
          last.current = {
            ...old,
            cancel_requested: true,
            version: Math.max(old.version, result.version),
          }
          setBatch(last.current)
        }
        await refresh()
      },
      () => void refresh(),
    )
  }
  const missingModels = Array.from(new Set(batch.missing_ai_profile_ids))
  const frozen = (id: string) =>
    !!id && (!batch.routing || Object.values(batch.routing.effective).includes(id))
  const canRefill =
    roles?.length && !cancel_requested && ['DYNAMIC_TESTING', 'WAITING_HUMAN'].includes(status)
  return (
    <div className="batch-view">
      <header className="batch-head">
        <div className="between">
          <div className="row">
            <h2>{p}</h2>
            <code>
              {batch.version_ref} · 批次 {b} · v{batch.version}
            </code>
            <span
              className={
                'chip ' +
                (status === 'FAILED' ? 'fail' : status.startsWith('WAITING') ? 'missing' : '')
              }
            >
              {status} · {statuses[status]}
            </span>
            {cancel_requested && (
              <span className="chip missing">
                {terminal(status) ? '已请求取消' : '取消中 · 已锁定提交'}
              </span>
            )}
          </div>
          <div className="row">
            {reload}
            {!work ? (
              <a className="btn" href={home}>
                返回工作台
              </a>
            ) : (
              <>
                {cancellable(batch) && (
                  <button disabled={locked} onClick={() => setConfirm(batch.version)}>
                    安全取消
                  </button>
                )}
                {status === 'WAITING_PRIVACY' && !cancel_requested && (
                  <a className="btn primary" href={batchLink(p, b, 'privacy')}>
                    核对待发内容
                  </a>
                )}
                {(status === 'WAITING_HUMAN' ||
                  (status === 'REPORT_READY' && batch.plan_revision > 0)) && (
                  <a className="btn primary" href={batchLink(p, b, 'plan')}>
                    {status === 'REPORT_READY' ? '回看计划' : '核准待测用例'}
                  </a>
                )}
                {status === 'REPORT_READY' && (
                  <a className="btn primary" href={batchLink(p, b, 'report')}>
                    验收报告 · r{batch.report_revision}
                  </a>
                )}
                {batch.graph_ready && (
                  <a className="btn" href={batchLink(p, b, 'graph')}>
                    <Icon name="account_tree" />
                    关系图谱
                  </a>
                )}
              </>
            )}
          </div>
        </div>
        <div className="row">
          <span className="badge">{modes[batch.mode]}</span>
          <span className="badge">{batch.environment}</span>
          <code>{batch.target_base_url ?? '未配置目标'}</code>
          <small>实际范围 · {batch.execution_scope ?? '待确定'}</small>
          <Consistency build={batch.build_consistency} contract={batch.contract_consistency} />
          {batch.m3_config?.linter_enabled && <span className="badge">分层检查</span>}
          {batch.m3_config?.e2e_enabled && (
            <span className="badge">
              Playwright E2E{batch.e2e_available === false ? ' · 未安装降级' : ''}
            </span>
          )}
          {batch.m3_config?.cross_verify_enabled && <span className="badge">交叉复核</span>}
        </div>
        {work && (
          <div className="between">
            <Distribution counts={batch.counts} />
            <small>
              计划 r{batch.plan_revision} · 报告 r{batch.report_revision}
            </small>
          </div>
        )}
        {work && batch.plan_digest && (
          <details>
            <summary>计划摘要</summary>
            <code>{batch.plan_digest}</code>
          </details>
        )}
        {watching && (
          <small role="status">
            {offline
              ? '进度流断开，正在回查批次并重连…'
              : message?.status === status
                ? message.message
                : '正在同步进度…'}
          </small>
        )}
        {loading && <small>正在核对批次…</small>}
        {(status === 'FAILED' || batch.error_code) && (
          <Notice>
            {status === 'FAILED' ? '批次失败 · ' : ''}
            {batch.error_code ?? '暂无错误摘要'}
          </Notice>
        )}
        <Notice>{error || action.error}</Notice>
        {batch.routing && work && (
          <details>
            <summary>冻结路由 · r{batch.routing.revision}</summary>
            {Object.entries(batch.routing.effective).map(([node, id]) => (
              <p key={node}>
                {node} · {id ?? '未启用'}
              </p>
            ))}
          </details>
        )}
        {status === 'WAITING_PRIVACY' &&
          !cancel_requested &&
          missingModels.map((id) => (
            <div className="row" key={id}>
              待补模型凭证 · <code>{id}</code>
              <button disabled={locked || submitting || !frozen(id)} onClick={() => setModel(id)}>
                {frozen(id) ? '补填原绑定' : '原绑定失效'}
              </button>
            </div>
          ))}
        {work && !!canRefill && (
          <div className="row">
            待补凭证 · {roles!.join('、')}
            <button disabled={locked} onClick={() => setRefill(true)}>
              补填批次凭证
            </button>
          </div>
        )}
      </header>
      {work ? (
        <Workbench {...context} initial={finding} initialPage={page} />
      ) : tab === 'graph' ? (
        <GraphPage {...context} focus={focus} />
      ) : tab === 'privacy' ? (
        <Privacy {...context} key={batch.version} />
      ) : tab === 'plan' ? (
        <PlanPage {...context} />
      ) : (
        <ReportPage {...context} />
      )}
      {model &&
        frozen(model) &&
        missingModels.includes(model) &&
        status === 'WAITING_PRIVACY' &&
        !cancel_requested && (
          <SecretDialog
            binding={{ scope: 'ai', ai_profile_id: model }}
            close={() => setModel(undefined)}
            done={() => {
              setModel(undefined)
              void refresh()
            }}
          />
        )}
      {work && !!canRefill && refill && (
        <SecretDialog
          binding={{ scope: 'target', batch_id: b, roles: roles! }}
          close={() => setRefill(false)}
          done={() => {
            setRefill(false)
            void refresh()
          }}
        />
      )}
      {confirm !== undefined && confirm === batch.version && cancellable(batch) && (
        <Modal title="确认安全取消" close={() => setConfirm(undefined)}>
          <div className="stack">
            <p>停止派发新请求并等待在途操作收尾。结果未知的写请求需要人工核查。</p>
            <div className="row justify-end">
              <button onClick={() => setConfirm(undefined)}>继续审查</button>
              <button className="primary" disabled={locked} onClick={() => cancel(confirm)}>
                确认取消
              </button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  )
}
