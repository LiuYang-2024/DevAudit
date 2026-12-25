import { useState } from 'react'
import { api, ApiError, collect, Intent } from './api.ts'
import type { Accepted, Run, Experiment } from './types.ts'
import { statuses } from './domain.ts'
import { terminal } from './batchState.ts'
import {
  experiments,
  usesModel,
  allowed,
  runInput,
  metrics,
  metricKeys,
  m2Metrics,
  m2MetricKeys,
  m3Metrics,
  m3MetricKeys,
  cohort,
  canCompare,
  displayMetric,
  displayM2Metric,
  displayM3Metric,
  displayCalls,
  displayTokens,
  displayTokensPerExtra,
  displayM3StageDurations,
} from './evaluation.ts'
import { batchLink, focusField, Notice, Skeleton, Title, useLoad, useAction } from './ui.tsx'
import { Pager } from './BatchUI.tsx'

type Picks = Partial<Record<Experiment, Run>>

function security(run: Run) {
  return run.security_pass == null ? '暂无数据' : run.security_pass ? '通过' : '未通过'
}
function Details({ run: r }: { run: Run }) {
  const duration = r.stage_durations_ms ?? r.metrics?.stage_durations_ms
  const details = r.security_details ?? r.metrics?.security_details
  return (
    <details className="paper">
      <summary>
        {r.experiment} · {r.run_id} · 完整指标与版本
      </summary>
      <div className="fields mt-2">
        {metricKeys.map((k) => (
          <div key={k}>
            {metrics[k]} · {displayMetric(r, k)}
          </div>
        ))}
      </div>
      {r.m2_metrics && (
        <>
          <h3 className="mt-3">M2 专项指标（无综合分）</h3>
          <div className="fields mt-2">
            {m2MetricKeys.map((k) => (
              <div key={k}>
                {m2Metrics[k]} · <code>{displayM2Metric(r, k)}</code>
              </div>
            ))}
          </div>
        </>
      )}
      {r.m3_metrics && (
        <>
          <h3 className="mt-3">M3 全量专项指标（无综合分）</h3>
          <div className="fields mt-2">
            {m3MetricKeys.map((k) => (
              <div key={k}>
                {m3Metrics[k]} · <code>{displayM3Metric(r, k)}</code>
              </div>
            ))}
          </div>
        </>
      )}
      {r.cost_comparison && (
        <>
          <h3 className="mt-3">Token 与调用成本</h3>
          <div className="fields mt-2">
            <div>
              AI 总调用 / 交叉复核调用 · <code>{displayCalls(r)}</code>
            </div>
            <div>
              总 Token（Prompt + Completion） · <code>{displayTokens(r)}</code>
            </div>
            <div>
              每增补有效发现消耗 Token · <code>{displayTokensPerExtra(r)}</code>
            </div>
            <div>
              阶段耗时（分层 / 交叉 / E2E） · <code>{displayM3StageDurations(r)}</code>
            </div>
          </div>
        </>
      )}
      <p className="mt-3">安全专项 · {security(r)}</p>
      {details ? <pre>{JSON.stringify(details, null, 2)}</pre> : <small>暂无专项明细</small>}
      <h3 className="mt-3">各阶段耗时</h3>
      {duration ? (
        Object.entries(duration).map(([k, v]) => (
          <p key={k}>
            {k} · {v} ms
          </p>
        ))
      ) : (
        <small>暂无数据</small>
      )}
      <h3 className="mt-3">实验快照</h3>
      <pre>{JSON.stringify(r.experiment_snapshot_json, null, 2)}</pre>
    </details>
  )
}
function Matrix({ picks, remove }: { picks: Picks; remove: (mode: Experiment) => void }) {
  return (
    <section className="stack">
      <h2>共同集消融对照</h2>
      <p>
        静态档独立展示全量指标。E0 → E1 → E1b → E2 → E3 → E4 仅展示同口径的共同集指标（锁定 M1a 7
        项共同检查点，无综合分）。未返回的指标不补算。
      </p>
      <div className="tablewrap">
        <table>
          <thead>
            <tr>
              <th>指标 · 分子 / 分母</th>
              {experiments.map((m) => (
                <th key={m}>
                  {m}
                  <div>
                    {picks[m] ? (
                      <button onClick={() => remove(m)} title="移除记录">
                        {picks[m]?.run_id} ×
                      </button>
                    ) : (
                      '未选记录'
                    )}
                  </div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {metricKeys.map((k) => (
              <tr key={k}>
                <td>{metrics[k]}</td>
                {experiments.map((m) => (
                  <td key={m}>{picks[m] ? displayMetric(picks[m], k, m !== 'E0-static') : '—'}</td>
                ))}
              </tr>
            ))}
            <tr>
              <td>安全专项</td>
              {experiments.map((m) => (
                <td key={m}>{picks[m] ? security(picks[m]) : '—'}</td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
      {!Object.keys(picks).length && <p>从历史选择可比记录。缺档留空，不跨版本补齐。</p>}
    </section>
  )
}
function M2Matrix({ picks, remove }: { picks: Picks; remove: (mode: Experiment) => void }) {
  const m2Cols = ['E2', 'E3', 'E4'] as const
  const hasM2 = !!(picks.E2 || picks.E3 || picks.E4)
  return (
    <section className="stack" aria-label="M2 跨文件与断链专项对照">
      <h2>M2 跨文件与断链专项对照（E2 vs E3 vs E4）</h2>
      <p>
        独立展示跨文件召回、断链识别精确率/召回率与范围外防误报抑制率（含分子/分母）。零分母统一标「不适用」，绝无综合健康分。
      </p>
      {!hasM2 ? (
        <div className="paper">
          <p>勾选 E2 / E3 / E4 可比记录查看跨文件与断链对照。</p>
        </div>
      ) : (
        <div className="tablewrap">
          <table>
            <thead>
              <tr>
                <th>指标 · 分子 / 分母</th>
                {m2Cols.map((m) => (
                  <th key={m}>
                    {m === 'E2'
                      ? 'E2（Code RAG）'
                      : m === 'E3'
                        ? 'E3（GraphRAG）'
                        : 'E4（全量选项 C）'}
                    <div>
                      {picks[m] ? (
                        <button onClick={() => remove(m)} title="移除记录">
                          {picks[m]?.run_id} ×
                        </button>
                      ) : (
                        '未选记录'
                      )}
                    </div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {m2MetricKeys.map((k) => (
                <tr key={k}>
                  <td>{m2Metrics[k]}</td>
                  {m2Cols.map((m) => (
                    <td key={m}>
                      <code>{picks[m] ? displayM2Metric(picks[m], k) : '—'}</code>
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
function M3Matrix({ picks, remove }: { picks: Picks; remove: (mode: Experiment) => void }) {
  const m3Cols = ['E3', 'E4'] as const
  const hasE4 = !!picks.E4
  return (
    <section className="stack" aria-label="M3 全量专项与 Token 性价比对照">
      <h2>M3 全量专项与 Token 性价比对照（E3 vs E4 · 零分母标「不适用」· 无综合分）</h2>
      <p>
        独立对照目标分层检出、Playwright E2E 缺陷捕获、多 Agent 交叉复核与真实 AI
        调用/Token/分阶段耗时成本。零分母或缺失 Token 统一标「不适用」，绝无综合健康分。
      </p>
      {!hasE4 ? (
        <div className="paper">
          <p>勾选 E4 可比记录查看分层、E2E、交叉验证与 Token 性价比对照。</p>
        </div>
      ) : (
        <div className="tablewrap">
          <table>
            <thead>
              <tr>
                <th>指标 · 分子 / 分母或实测值</th>
                {m3Cols.map((m) => (
                  <th key={m}>
                    {m === 'E3' ? 'E3（无 M3 能力）' : 'E4（全量选项 C）'}
                    <div>
                      {picks[m] ? (
                        <button onClick={() => remove(m)} title="移除记录">
                          {picks[m]?.run_id} ×
                        </button>
                      ) : (
                        '未选记录'
                      )}
                    </div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {m3MetricKeys.map((k) => (
                <tr key={k}>
                  <td>{m3Metrics[k]}</td>
                  {m3Cols.map((m) => (
                    <td key={m}>
                      <code>{picks[m] ? displayM3Metric(picks[m], k) : '—'}</code>
                    </td>
                  ))}
                </tr>
              ))}
              <tr>
                <td>AI 总调用 / 交叉复核调用</td>
                {m3Cols.map((m) => (
                  <td key={m}>
                    <code>{picks[m] ? displayCalls(picks[m]) : '—'}</code>
                  </td>
                ))}
              </tr>
              <tr>
                <td>总 Token（Prompt + Completion）</td>
                {m3Cols.map((m) => (
                  <td key={m}>
                    <code>{picks[m] ? displayTokens(picks[m]) : '—'}</code>
                  </td>
                ))}
              </tr>
              <tr>
                <td>每增补有效发现消耗 Token</td>
                {m3Cols.map((m) => (
                  <td key={m}>
                    <code>{picks[m] ? displayTokensPerExtra(picks[m]) : '—'}</code>
                  </td>
                ))}
              </tr>
              <tr>
                <td>阶段耗时（分层 / 交叉 / E2E）</td>
                {m3Cols.map((m) => (
                  <td key={m}>
                    <code>{picks[m] ? displayM3StageDurations(picks[m]) : '—'}</code>
                  </td>
                ))}
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
function OpenBatch({ id }: { id: string }) {
  const action = useAction()
  return (
    <>
      <button
        disabled={!!action.busy}
        onClick={() =>
          action.run('open', async (live) => {
            const batch = await api.batch(id)
            if (!live() || batch.batch_id !== id) return
            const tab = batch.cancel_requested
              ? 'workbench'
              : batch.status === 'WAITING_PRIVACY'
                ? 'privacy'
                : batch.status === 'WAITING_HUMAN'
                  ? 'plan'
                  : 'workbench'
            location.hash = batchLink(batch.project_id, id, tab)
          })
        }
      >
        {action.busy ? '读取中…' : '查看批次 / 处理门禁'}
      </button>
      <Notice>{action.error}</Notice>
    </>
  )
}
export function Evaluation() {
  const profiles = useLoad((s) => collect(api.profiles, s))
  const [mode, setMode] = useState<Experiment>('E0-static')
  const [offline, setOffline] = useState(false)
  const [model, setModel] = useState('')
  const [submitted, setSubmitted] = useState<Accepted>()
  const [uncertain, setUncertain] = useState(false)
  const [filter, setFilter] = useState<Experiment>()
  const [page, setPage] = useState(1)
  const [picks, setPicks] = useState<Picks>({})
  const [intent] = useState(() => new Intent())
  const action = useAction()
  const key = JSON.stringify([filter, page])
  const history = useLoad(async (s) => {
    const runs = await api.runs({ page, page_size: 20, experiment: filter }, s)
    const latest = filter || page !== 1 ? await api.runs({ page: 1, page_size: 20 }, s) : runs
    return { key, runs, latest }
  }, key)
  const runs =
    history.data?.key === key && !history.error && !history.loading ? history.data.runs : undefined
  const models = profiles.data ?? []
  const input = runInput(mode, offline, model, models)
  const current = models.find((m) => (model ? m.id === model : m.is_default))
  const active =
    runs && history.data?.latest.items.find((r) => r.batch_id && r.status && !terminal(r.status))
  const locked =
    !!action.busy ||
    !runs ||
    !!active ||
    uncertain ||
    !!submitted ||
    !input ||
    (usesModel(mode) && (profiles.loading || !!profiles.error))
  function refresh() {
    setFilter(undefined)
    setPage(1)
    history.refresh()
  }
  function start() {
    if (locked || !input) return
    action.run(
      'start',
      async (live) => {
        const result = await api.startRun(input, intent)
        if (!live()) return
        setSubmitted(result)
        refresh()
      },
      (e) => {
        if (e instanceof ApiError && e.status === 400) {
          focusField(usesModel(mode) ? 'eval-model' : 'experiment')
          return
        }
        setUncertain(true)
        refresh()
      },
    )
  }
  function remove(m: Experiment) {
    const next = { ...picks }
    delete next[m]
    setPicks(next)
  }
  function select(r: Run) {
    if (picks[r.experiment]?.run_id === r.run_id) {
      remove(r.experiment)
      return
    }
    if (!canCompare(picks, r)) return
    setPicks({ ...picks, [r.experiment]: r })
  }
  return (
    <div className="stack evaluation">
      <Title title="评估中心" subtitle="内置隔离靶场 · demo-report-app" />
      <section className="panel stack">
        <fieldset disabled={!!action.busy} className="fields">
          <label>
            实验档位
            <select
              id="experiment"
              value={mode}
              onChange={(e) => {
                setMode(e.target.value as Experiment)
                setModel('')
                action.setError('')
              }}
            >
              {experiments.map((m) => (
                <option key={m}>{m}</option>
              ))}
            </select>
          </label>
          {usesModel(mode) && (
            <label>
              模型配置
              <select
                id="eval-model"
                disabled={profiles.loading || !!profiles.error}
                value={model}
                onChange={(e) => setModel(e.target.value)}
              >
                <option value="">
                  工作区默认 · {models.find((m) => m.is_default)?.label ?? '未配置'}
                </option>
                {models.map((m) => (
                  <option key={m.id} value={m.id} disabled={!allowed(mode, m, offline)}>
                    {m.label} · {m.provider_mode} {!allowed(mode, m, offline) && '· 不兼容'}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="check">
            <input
              type="checkbox"
              checked={offline}
              onChange={(e) => setOffline(e.target.checked)}
            />
            严格离线（只可加严服务策略）
          </label>
        </fieldset>
        <p>
          {mode === 'E0-static'
            ? '纯静态，不调用模型或执行接口。'
            : mode === 'E0'
              ? '纯规则，接口验证须经人工确认。'
              : (mode === 'E2'
                  ? 'E2 = E1b + Code RAG（允许 BYOM 或受信 CLI）。'
                  : mode === 'E3'
                    ? 'E3 = E2 + 轻量 GraphRAG（允许 BYOM 或受信 CLI）。'
                    : mode === 'E4'
                      ? 'E4 = E3 + 目标分层检查(CP-05) + Playwright 教学前端 E2E + 多 Agent 交叉复核（允许 BYOM 或受信 CLI）。'
                      : mode === 'E1'
                        ? '仅 BYOM。'
                        : '允许 BYOM 或受信 CLI。') +
                (offline ? '仅已声明纯本机的回环模型。' : '外发须逐批授权。') +
                '接口验证须经人工确认。'}
        </p>
        {usesModel(mode) && current && (
          <p>
            所选接收方 · {current.allowlist_id ?? current.base_url} · {current.model_name}
          </p>
        )}
        {usesModel(mode) && profiles.error && (
          <Notice>
            {profiles.error} <button onClick={profiles.refresh}>重读模型</button>
          </Notice>
        )}
        {!input && !profiles.loading && (
          <Notice>
            请配置兼容的模型。严格离线禁止 CLI/MCP 和外部模型。
            <a className="btn" href="#/models">
              管理模型
            </a>
          </Notice>
        )}
        <div className="between">
          <small>同一时间仅可运行一个实验。可在关联批次查看实时进度、取消或处理门禁。</small>
          <button className="primary" disabled={locked} onClick={start}>
            {action.busy ? '正在提交…' : '启动实验'}
          </button>
        </div>
        <Notice>{action.error}</Notice>
        {submitted && (
          <Notice tone="pass">
            已受理 · {submitted.run_id} · 批次 {submitted.batch_id} · 提交时{' '}
            {statuses[submitted.status]} <OpenBatch id={submitted.batch_id} />
          </Notice>
        )}
        {active?.batch_id && active.batch_id !== submitted?.batch_id && (
          <Notice tone="review">
            活动实验 · {active.run_id} · {active.status} <OpenBatch id={active.batch_id} />
          </Notice>
        )}
        {uncertain && <Notice tone="missing">请先核对历史与活动批次。未自动重发。</Notice>}
        {(submitted || uncertain) && runs && !active && (
          <button
            className="self-start"
            onClick={() => {
              setUncertain(false)
              setSubmitted(undefined)
              intent.reset()
              action.setError('')
            }}
          >
            已核对历史，准备新实验
          </button>
        )}
      </section>
      <div className="between">
        <h2>实验历史</h2>
        <div className="row">
          <select
            aria-label="按档位筛选历史"
            value={filter ?? ''}
            disabled={!!action.busy}
            onChange={(e) => {
              setFilter((e.target.value as Experiment) || undefined)
              setPage(1)
            }}
          >
            <option value="">全部档位</option>
            {experiments.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
          <button disabled={history.loading || !!action.busy} onClick={history.refresh}>
            刷新历史
          </button>
        </div>
      </div>
      {history.error ? (
        <Notice>
          {history.error} <button onClick={history.refresh}>重试</button>
        </Notice>
      ) : !runs ? (
        <Skeleton />
      ) : (
        <>
          {!runs.items.length ? (
            <p>此页暂无实验记录。</p>
          ) : (
            <div className="tablewrap">
              <table>
                <thead>
                  <tr>
                    <th>实验 / 创建时间</th>
                    <th>靶场版本</th>
                    <th>档位</th>
                    <th>批次 / 状态</th>
                    <th>安全专项</th>
                    <th>消融对照</th>
                  </tr>
                </thead>
                <tbody>
                  {runs.items.map((r) => {
                    const selected = picks[r.experiment]?.run_id === r.run_id
                    const allowedPick = selected || canCompare(picks, r)
                    const mismatch = !!cohort(r) && !allowedPick
                    return (
                      <tr key={r.run_id}>
                        <td>
                          {r.run_id}
                          <p>{r.created_at}</p>
                        </td>
                        <td>
                          {r.suite} · {r.experiment_snapshot_json.dataset_version ?? '暂无版本'}
                        </td>
                        <td>{r.experiment}</td>
                        <td>
                          {r.batch_id ?? '无关联批次'} ·{' '}
                          {r.status ? statuses[r.status] : '状态未知'}
                          {r.batch_id && <OpenBatch id={r.batch_id} />}
                        </td>
                        <td>{security(r)}</td>
                        <td>
                          <button
                            disabled={!allowedPick}
                            aria-pressed={selected}
                            onClick={() => select(r)}
                          >
                            {selected ? '移除' : '加入对照'}
                          </button>
                          <p>
                            {mismatch
                              ? '版本或检查点口径不一致'
                              : !cohort(r)
                                ? r.reason || '暂无可比数据'
                                : r.reason || '可比'}
                          </p>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
          <Pager page={runs} change={setPage} locked={!!action.busy} />
          {!!runs.items.length && <h3>单次实验详情</h3>}
          {runs.items.map((r) => (
            <Details key={r.run_id} run={r} />
          ))}
        </>
      )}
      {runs && (
        <>
          <Matrix picks={picks} remove={remove} />
          <M2Matrix picks={picks} remove={remove} />
          <M3Matrix picks={picks} remove={remove} />
        </>
      )}
      <BlindGuide />
    </div>
  )
}

export function BlindGuide() {
  return (
    <details className="paper stack">
      <summary>独立真实项目盲测 · 本机只读</summary>
      <p>授权目录 → 前清单 → 离线扫描 → 后清单 → 人工复盘</p>
      <p>
        选择仓库外的独立授权样本和不重叠的独立空输出目录。不要使用靶场样本或包含符号链接的目录。在本机替换路径与样本编号后运行。
      </p>
      <pre>{'devaudit blind --root <只读目录> --out <独立空目录> --sample-id H01'}</pre>
      <p>
        核对 before.json 和 after.json 的全树 SHA-256 清单，新增、删除、修改均应为 0。检查
        outbound_count 和 privacy_hits 均为 0，再按 review.json 与 review.md
        模板复盘。结果不参与靶场统计。
      </p>
    </details>
  )
}
