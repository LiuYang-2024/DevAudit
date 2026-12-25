import { useEffect, useRef, useState } from 'react'
import { api, ApiError, explain, Intent } from './api.ts'
import { useGate, useSubmission, type Context } from './BatchUI.tsx'
import { batchLink, focusField, Icon, Modal, Notice, Skeleton, useAction, useLoad } from './ui.tsx'
import { aligned, canEdit, exportReason, saveFile } from './batchState.ts'
import {
  e2eScope,
  fuzzScope,
  validE2E,
  validFuzz,
  FieldError,
  initialDraft,
  paramState,
  planInput,
  prohibited,
  resumeBody,
  selectReadonly,
  writes,
  type Draft,
} from './planState.ts'
import { CaseEditor } from './CaseEditor.tsx'
import type { Plan } from './types.ts'

interface DraftSnapshot {
  plan: Plan
  fuzz: boolean
  e2eEnabled: boolean
  e2eProbeIds: string[]
  draft: Draft[]
}
function differences(old: DraftSnapshot, next: Plan) {
  const current = new Map(next.cases.map((c) => [c.case_id, c]))
  return old.plan.cases.flatMap((c, i) => {
    const n = current.get(c.case_id)
    const before = old.draft[i]
    const after = n
      ? {
          selected: n.selected,
          params: n.path_params,
          expected: n.custom_expected ? JSON.stringify(n.custom_expected, null, 2) : null,
          reason: n.override_reason ?? '',
        }
      : null
    return JSON.stringify(before) === JSON.stringify(after)
      ? []
      : [{ case_id: c.case_id, 原草稿: before, 当前计划: after }]
  })
}
export function PlanPage(ctx: Context) {
  if (!['WAITING_HUMAN', 'REPORT_READY'].includes(ctx.batch.status) || !ctx.batch.plan_revision)
    return (
      <div className="empty">
        <Icon name="checklist" />
        <p>当前阶段没有可查看的计划。</p>
      </div>
    )
  return <PlanLoader {...ctx} />
}

function PlanLoader(ctx: Context) {
  const { batch: b, epoch, refresh } = ctx
  const last = useRef<DraftSnapshot>(undefined)
  const [previous, setPrevious] = useState<DraftSnapshot>()
  const [message, setMessage] = useState('')
  // Retain the failed action's key while OP-18/24 reconcile an uncertain result.
  const [saveIntent] = useState(() => new Intent())
  const [runIntent] = useState(() => new Intent())
  const retry = useRef(false)
  const result = useLoad(async (signal) => {
    const plan = await api.plan(b.batch_id, signal)
    return { epoch, plan }
  }, String(epoch))
  const plan = result.data?.epoch === epoch ? result.data.plan : undefined
  const match = plan && aligned(b, plan)
  useEffect(() => {
    if (!plan || result.loading || result.error) return
    if (!match) {
      if (!retry.current) {
        retry.current = true
        void refresh()
      }
      return
    }
    retry.current = false
    if (last.current && last.current.plan !== plan) {
      setPrevious(last.current)
      if (last.current.plan.plan_digest !== plan.plan_digest)
        setMessage('计划已更新，请重新核对。旧确认已清除。')
      last.current = undefined
    }
  }, [match, plan, result.loading, result.error, refresh])
  if (result.error)
    return (
      <Notice>
        {result.error} <button onClick={refresh}>刷新批次与计划</button>
      </Notice>
    )
  if (result.loading || !plan) return <Skeleton />
  if (!match)
    return (
      <Notice>
        批次、修订、摘要或导出资格不一致，操作已锁定。<button onClick={refresh}>重新核对</button>
      </Notice>
    )
  const delta = previous ? differences(previous, plan) : []
  return (
    <>
      <div className="plan-info">
        <div className="between">
          <details>
            <summary>
              计划 r{plan.plan_revision} · {plan.plan_digest.slice(0, 12)}…
            </summary>
            <code>{plan.plan_digest}</code>
          </details>
          <span className="badge">
            {b.status === 'REPORT_READY'
              ? '只读回看'
              : b.cancel_requested
                ? '取消中 · 已锁定'
                : '人工核准'}
          </span>
        </div>
        <Notice tone="review">{message}</Notice>
        {previous && previous.fuzz !== !!plan.fuzz?.enabled && (
          <Notice tone="review">
            上次草稿的只读边界检测为{previous.fuzz ? '开启' : '关闭'}，请核对当前计划。
          </Notice>
        )}
        {previous &&
          (previous.e2eEnabled !== !!plan.e2e?.enabled ||
            JSON.stringify([...previous.e2eProbeIds].sort()) !==
              JSON.stringify(
                (
                  plan.e2e?.probes.filter((pr) => pr.selected).map((pr) => pr.probe_id) ?? []
                ).sort(),
              )) && (
            <Notice tone="review">
              上次草稿的 Playwright E2E 探测为
              {previous.e2eEnabled ? '开启（' + previous.e2eProbeIds.length + ' 项探针）' : '关闭'}
              ，请核对当前计划。
            </Notice>
          )}
        {!!delta.length && (
          <details>
            <summary>对照上次草稿与当前计划 · {delta.length} 项差异（未自动合并）</summary>
            <pre>{JSON.stringify(delta, null, 2)}</pre>
          </details>
        )}
      </div>
      <Editor
        key={epoch}
        saveIntent={saveIntent}
        runIntent={runIntent}
        {...ctx}
        plan={plan}
        remember={(draft, fuzz = false, e2eEnabled = false, e2eProbeIds = []) => {
          last.current = draft ? { plan, draft, fuzz, e2eEnabled, e2eProbeIds } : undefined
        }}
        inform={setMessage}
      />
    </>
  )
}
type Props = Context & {
  plan: Plan
  saveIntent: Intent
  runIntent: Intent
  remember: (d?: Draft[], fuzz?: boolean, e2eEnabled?: boolean, e2eProbeIds?: string[]) => void
  inform: (message: string) => void
}
function Editor({
  batch: b,
  plan: p,
  locked,
  refresh,
  remember,
  inform,
  saveIntent,
  runIntent,
  setSubmitting,
}: Props) {
  const [draft, setDraft] = useState(() => initialDraft(b, p))
  const [dirty, markDirty] = useState(() =>
    draft.some((d, i) => d.selected !== p.cases[i].selected),
  )
  const [index, select] = useState(0)
  const [fuzz, setFuzz] = useState(!!p.fuzz?.enabled)
  const [confirmFuzz, setConfirmFuzz] = useState(false)
  const [e2eEnabled, setE2EEnabled] = useState(() => !!(p.e2e?.available && p.e2e?.enabled))
  const [e2eProbeIds, setE2EProbeIds] = useState<string[]>(
    () => p.e2e?.probes.filter((pr) => pr.selected).map((pr) => pr.probe_id) ?? [],
  )
  const [confirmE2E, setConfirmE2E] = useState(false)
  const scope = fuzzScope(b, p, draft)
  const e2eInfo = e2eScope(b, p)
  const [approve, setApprove] = useState(false)
  const [modal, show] = useState(false)
  const [confirmed, confirm] = useState(false)
  const gate = useGate(b, runIntent)
  const action = useAction()
  useSubmission(action.busy, setSubmitting)
  const busy = locked || !!action.busy
  const editable = canEdit(b) && !busy
  const readOnly = b.status === 'REPORT_READY'
  const { cases } = p
  const selected = cases.filter((_, i) => draft[i].selected)
  const mutating = selected.filter(writes)
  const missing = cases.filter((c, i) => paramState(c, draft[i]) === 'missing')
  const noExport = exportReason(b, p, dirty || approve)
  const savedE2EEnabled = !!p.e2e?.enabled
  const dynamic = !gate.invalid && resumeBody(b, p, false, true, fuzz, savedE2EEnabled)
  function reset() {
    setConfirmFuzz(false)
    setConfirmE2E(false)
    setApprove(false)
    show(false)
    confirm(false)
  }
  function edit(next: Draft[], enabled = fuzz, nextE2E = e2eEnabled, nextE2EIds = e2eProbeIds) {
    setDraft(next)
    const nextFuzz = enabled && !fuzzScope(b, p, next).reason
    setFuzz(nextFuzz)
    const cleanE2E = nextE2E && !e2eInfo.reason
    setE2EEnabled(cleanE2E)
    setE2EProbeIds(nextE2EIds)
    remember(next, nextFuzz, cleanE2E, nextE2EIds)
    markDirty(true)
    reset()
    inform('')
    action.setError('')
  }
  function toggleE2E(checked: boolean) {
    if (!p.e2e) return
    const safeProbes = p.e2e.probes
      .filter((pr) => !pr.is_mutating && !(b.environment === 'prod' && pr.kind === 'login_check'))
      .map((pr) => pr.probe_id)
    const nextIds = checked ? (e2eProbeIds.length ? e2eProbeIds : safeProbes) : []
    edit(draft, fuzz, checked && nextIds.length > 0, nextIds)
  }
  function toggleE2EProbe(probeId: string, checked: boolean) {
    const nextIds = checked
      ? Array.from(new Set([...e2eProbeIds, probeId]))
      : e2eProbeIds.filter((id) => id !== probeId)
    edit(draft, fuzz, nextIds.length > 0, nextIds)
  }
  function open(i: number, field?: string) {
    select(i)
    if (field) focusField(field)
  }
  function failed(error: unknown) {
    reset()
    if (error instanceof ApiError && error.status === 400) {
      focusField(error.problem.message.toLowerCase().includes('e2e') ? 'e2e-enabled' : 'fuzz')
    }
    const code = error instanceof ApiError ? error.problem.code : ''
    if (!(error instanceof ApiError) || error.status >= 500 || error.status === 409) {
      remember(draft, fuzz, e2eEnabled, e2eProbeIds)
      inform(
        code === 'PLAN_MODIFIED' || code === 'BATCH_VERSION_CONFLICT'
          ? '计划已更新，请重新核对。未自动提交。'
          : code === 'STATE_CONFLICT'
            ? '已停止提交，请核对阶段。原绑定失效时请重建批次。'
            : explain(error) + ' 请核对最新批次和计划，操作未自动重试。',
      )
      void refresh()
    }
  }
  function save() {
    if (!editable) return
    let body: ReturnType<typeof planInput>
    try {
      body = planInput(b, p, draft, approve, fuzz, e2eEnabled, e2eProbeIds)
    } catch (e) {
      if (e instanceof FieldError) open(e.index, e.field)
      action.setError((e as Error).message)
      return
    }
    action.run(
      'save',
      async (live) => {
        const result = await api.savePlan(b.batch_id, body, saveIntent)
        if (!live()) return
        reset()
        remember()
        inform('计划已保存至 r' + result.plan_revision + '，已清除本地确认。')
        await refresh()
      },
      failed,
    )
  }
  function run(staticOnly: boolean) {
    if (!editable || dirty || approve || (!staticOnly && gate.invalid)) return
    const body = resumeBody(b, p, staticOnly, confirmed, confirmFuzz, confirmE2E)
    if (!body) return
    reset()
    action.run(
      'run',
      async (live) => {
        const result = await gate.submit(body)
        if (!live()) return
        if (!result) {
          gate.reset()
          return
        }
        if (result.batch_id === b.batch_id && result.project_id === b.project_id)
          location.hash = batchLink(b.project_id, b.batch_id)
        else void refresh()
      },
      failed,
    )
  }
  function download() {
    if (noExport || busy) return
    action.run(
      'zip',
      async (live) => {
        const blob = await api.downloadCases(b.batch_id)
        if (live()) {
          saveFile(blob, b.batch_id + '-r' + p.plan_revision + '-pytest.zip')
          inform('已下载已批准的只读 pytest 套件。')
        }
      },
      failed,
    )
  }
  const hasReadonly = cases.some((c) => !writes(c) && !prohibited(b, c))
  const allReadonly =
    hasReadonly && cases.every((c, i) => writes(c) || prohibited(b, c) || draft[i].selected)
  return (
    <>
      <div className="plan-info">
        <div className="between">
          <label className="check">
            <input
              type="checkbox"
              id="fuzz"
              checked={fuzz}
              disabled={!editable || (!fuzz && !!scope.reason)}
              onChange={(e) => {
                edit(draft, e.target.checked)
              }}
            />
            只读边界 Fuzzing · Schemathesis {dirty && <span className="badge missing">未保存</span>}
          </label>
          <small>
            {scope.reason ||
              '额外请求上限 ' + p.fuzz!.max_requests + ' 次 / 批，写操作全部排除，独立于导出'}
          </small>
        </div>
        {!dirty && !validFuzz(b, p) && (
          <Notice>已保存的范围或预算不合规，动态执行已锁定。请重读或关闭后保存。</Notice>
        )}
        <details>
          <summary>
            展开范围 · 符合条件 {scope.ids.length} · 已保存纳入 {p.fuzz?.case_ids.length ?? 0}
          </summary>
          <p>仅 GET、HEAD、OPTIONS。写确认不扩大范围。实际范围以保存后重读的计划为准。</p>
          {p.fuzz?.sample_digest && <code>已保存样本摘要 · {p.fuzz.sample_digest}</code>}
          <div className="tablewrap max-h-48">
            <table className="compact">
              <thead>
                <tr>
                  <th>请求</th>
                  <th>角色</th>
                  <th>当前草稿</th>
                  <th>已保存</th>
                </tr>
              </thead>
              <tbody>
                {scope.rows.map(({ item: c, reason }) => (
                  <tr key={c.case_id}>
                    <td>
                      <code>
                        {c.method} {c.path}
                      </code>
                    </td>
                    <td>{c.role}</td>
                    <td>{reason || (fuzz ? '拟纳入' : '开关关闭')}</td>
                    <td>{p.fuzz?.case_ids.includes(c.case_id) ? '已纳入' : '未纳入'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      </div>
      <section className="plan-info" aria-label="Playwright 前端页面 E2E 探测">
        <div className="between">
          <div className="row">
            <strong>Playwright 前端页面 E2E 探测（AC-22）</strong>
            {p.e2e ? (
              p.e2e.available ? (
                <span className="badge pass">就绪 · Chromium</span>
              ) : (
                <span className="badge">未安装 · 已优雅降级，不阻断 API 测试</span>
              )
            ) : (
              <span className="badge">未配置</span>
            )}
            {p.e2e?.target_url && <code>目标 · {p.e2e.target_url}</code>}
          </div>
          {p.e2e?.e2e_digest && <small>E2E 摘要 · {p.e2e.e2e_digest.slice(0, 12)}…</small>}
        </div>
        {!p.e2e ? (
          <small>本批未配置前端 E2E 探测。</small>
        ) : !p.e2e.available ? (
          <div className="notice">
            <div>{p.e2e.reason || '未检测到 playwright 或 Chromium 内核，已自动跳过 E2E。'}</div>
            <small>
              如需启用请执行：
              <code>
                pip install &apos;devaudit[e2e]&apos; &amp;&amp; playwright install chromium
              </code>
              （不影响既有 API 用例保存与执行）。
            </small>
          </div>
        ) : !p.e2e.probes.length ? (
          <small>本批未配置前端 E2E 探测（0 条候选探针）。</small>
        ) : (
          <>
            <label className="check">
              <input
                type="checkbox"
                id="e2e-enabled"
                checked={e2eEnabled}
                disabled={!editable || !!e2eInfo.reason}
                onChange={(e) => toggleE2E(e.target.checked)}
              />
              启用本批 Playwright E2E 探测（勾选变更将更新计划摘要，需重新确认）
              {dirty && <span className="badge missing">未保存</span>}
            </label>
            {!dirty && !validE2E(b, p) && (
              <Notice>已保存的 E2E 探测范围不合规，动态执行已锁定。请重读或关闭后保存。</Notice>
            )}
            <div className="tablewrap max-h-56">
              <table className="compact">
                <thead>
                  <tr>
                    <th>选</th>
                    <th>探针类型</th>
                    <th>页面路径</th>
                    <th>角色</th>
                    <th>写风险</th>
                    <th>说明</th>
                  </tr>
                </thead>
                <tbody>
                  {p.e2e.probes.map((pr) => {
                    const checked = e2eEnabled && e2eProbeIds.includes(pr.probe_id)
                    const prodLogin = b.environment === 'prod' && pr.kind === 'login_check'
                    const probeDisabled = !editable || pr.is_mutating || prodLogin
                    return (
                      <tr key={pr.probe_id}>
                        <td>
                          <input
                            type="checkbox"
                            aria-label={'选择 E2E 探针 ' + pr.probe_id}
                            checked={checked}
                            disabled={probeDisabled}
                            onChange={(e) => toggleE2EProbe(pr.probe_id, e.target.checked)}
                          />
                        </td>
                        <td>
                          <span className={'badge ' + (pr.kind === 'login_check' ? 'review' : '')}>
                            {pr.kind === 'login_check' ? '受控登录主流程' : '只读页面渲染'}
                          </span>
                        </td>
                        <td>
                          <code>{pr.path}</code>
                        </td>
                        <td>{pr.role}</td>
                        <td>
                          <span className={'badge ' + (pr.is_mutating ? 'fail' : 'pass')}>
                            {pr.is_mutating ? '写风险 · 禁止' : '无写'}
                          </span>
                        </td>
                        <td>
                          {pr.label}
                          {prodLogin && <small> · prod 环境禁止登录表单提交</small>}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            <small>安全声明：上下文全路由拦截非同源与云元数据地址；绝不执行外部注入脚本。</small>
            {!readOnly && savedE2EEnabled && !dirty && (
              <label className="check">
                <input
                  type="checkbox"
                  id="confirm-e2e"
                  checked={confirmE2E}
                  disabled={!editable}
                  onChange={(e) => setConfirmE2E(e.target.checked)}
                />
                确认包含 E2E 探测（已保存 {p.e2e.probes.filter((pr) => pr.selected).length}{' '}
                项探针，零写探针）
              </label>
            )}
          </>
        )}
      </section>
      <div className="split plan-split">
        <section className="list-side" aria-label="用例与角色">
          <div className="tools">
            <div className="row">
              <strong>已选只读 {selected.length - mutating.length}</strong>
              <span className="chip fail">已选写 {mutating.length}</span>
              <span className="chip missing">缺参 {missing.length}</span>
              {dirty && <span className="badge missing">待保存</span>}
            </div>
            {!readOnly && (
              <label className="check">
                <input
                  type="checkbox"
                  disabled={!editable || !hasReadonly}
                  checked={allReadonly}
                  onChange={(e) => edit(selectReadonly(b, cases, draft, e.target.checked))}
                />
                全选只读
              </label>
            )}
          </div>
          <div className="list-scroll">
            {!cases.length && <div className="empty">没有用例，仅可生成静态报告。</div>}
            {cases.map((c, i) => {
              const state = paramState(c, draft[i]),
                reason = prohibited(b, c)
              return (
                <div className="case-row" key={c.case_id} data-active={index === i}>
                  <input
                    type="checkbox"
                    checked={draft[i].selected}
                    aria-label={'选择 ' + c.case_id}
                    disabled={!editable || !!reason}
                    onChange={(e) =>
                      edit(
                        draft.map((d, j) => (j === i ? { ...d, selected: e.target.checked } : d)),
                      )
                    }
                  />
                  <button
                    className="record"
                    aria-pressed={index === i}
                    onClick={() => open(i, state === 'missing' ? 'param' : undefined)}
                  >
                    <code>
                      {c.method} {c.path}
                    </code>
                    <span className="row">
                      {c.role}
                      <span className={'badge ' + (writes(c) ? 'fail' : '')}>
                        {writes(c) ? '写操作' : '只读'}
                      </span>
                      <span className={'badge ' + (state === 'missing' ? 'missing' : '')}>
                        {state === 'missing' ? '缺参 · 定位输入' : state}
                      </span>
                    </span>
                    {reason && <small>{reason}</small>}
                  </button>
                </div>
              )
            })}
          </div>
        </section>
        <section className="detail stack" aria-label="用例详情">
          {cases[index] ? (
            <CaseEditor
              key={cases[index].case_id}
              item={cases[index]}
              draft={draft[index]}
              edit={(next) => edit(draft.map((d, i) => (i === index ? next : d)))}
              disabled={!editable || !!prohibited(b, cases[index])}
            />
          ) : (
            <p>暂无用例详情。</p>
          )}
        </section>
      </div>
      <footer className="bottom-bar">
        {!readOnly && <FrozenLimits batch={b} compact />}
        {gate.invalid && <Notice>原角色绑定失效，已停止执行。请重建批次。</Notice>}
        <Notice>{action.error}</Notice>
        <div className="between">
          <small>{noExport || '仅导出已批准、参数齐备的只读交集，凭证使用环境变量占位符。'}</small>
          {!readOnly && (!!cases.length || !!p.e2e?.probes.length) && (
            <div className="row">
              <label className="check">
                <input
                  type="checkbox"
                  checked={approve}
                  disabled={!editable}
                  onChange={(e) => setApprove(e.target.checked)}
                />
                确认只读导出
              </label>
              <button disabled={!editable} onClick={save}>
                保存计划
              </button>
            </div>
          )}
        </div>
        <div className="between">
          <button disabled={!!noExport || busy} onClick={download}>
            <Icon name="download" />
            导出已批准只读 pytest 套件
          </button>
          {action.busy && (
            <span role="status">{action.busy === 'zip' ? '正在下载…' : '正在提交…'}</span>
          )}
          {!readOnly && (
            <div className="row">
              <button disabled={!editable || dirty || approve} onClick={() => run(true)}>
                仅生成静态报告
              </button>
              <button
                className="primary"
                disabled={!editable || dirty || approve || !dynamic}
                onClick={() => {
                  if (mutating.length || fuzz || (savedE2EEnabled && !confirmE2E)) {
                    confirm(false)
                    show(true)
                  } else run(false)
                }}
              >
                执行接口验证
              </button>
            </div>
          )}
        </div>
      </footer>
      {modal && editable && (
        <Modal title="确认执行范围" close={reset}>
          <div className="stack">
            <p>
              {b.environment} · {b.target_base_url}
            </p>
            <FrozenLimits batch={b} />
            {fuzz && (
              <label className="check">
                <input
                  type="checkbox"
                  checked={confirmFuzz}
                  onChange={(e) => setConfirmFuzz(e.target.checked)}
                />
                确认执行 Schemathesis 已保存只读范围 · {p.fuzz?.case_ids.length} 个用例，最多{' '}
                {p.fuzz?.max_requests} 次额外请求
              </label>
            )}
            {savedE2EEnabled && (
              <label className="check">
                <input
                  id="modal-confirm-e2e"
                  type="checkbox"
                  checked={confirmE2E}
                  onChange={(e) => setConfirmE2E(e.target.checked)}
                />
                确认包含 E2E 探测 · 已保存 {p.e2e?.probes.filter((pr) => pr.selected).length ?? 0}{' '}
                项只读/受控登录探针（零写探针）
              </label>
            )}
            {!!mutating.length && (
              <>
                <p className="danger">
                  以下 {mutating.length}{' '}
                  个请求可能新增、修改或删除目标数据。取消不能撤回已派发请求。
                </p>
                <ul>
                  {mutating.map((c) => (
                    <li key={c.case_id}>
                      {c.method} {c.path} · {c.role}
                    </li>
                  ))}
                </ul>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={confirmed}
                    onChange={(e) => confirm(e.target.checked)}
                  />
                  确认执行以上写操作
                </label>
              </>
            )}
            <div className="row justify-end">
              <button onClick={reset}>取消</button>
              <button
                className="primary"
                disabled={
                  (!!mutating.length && !confirmed) ||
                  (fuzz && !confirmFuzz) ||
                  (savedE2EEnabled && !confirmE2E)
                }
                onClick={() => run(false)}
              >
                执行接口验证
              </button>
            </div>
          </div>
        </Modal>
      )}
      {gate.dialog}
    </>
  )
}

export function FrozenLimits({
  batch: b,
  compact = false,
}: {
  batch: Context['batch']
  compact?: boolean
}) {
  return (
    (b.mode === 'blackbox' || !!b.login_exchange_roles?.length) && (
      <section className={compact ? '' : 'paper stack'}>
        <strong>
          本批冻结 · 只读重试上限 {b.blackbox_policy?.readonly_max_retries ?? 0}
          {!!b.login_exchange_roles?.length && ' · 每角色至多换新一次（预期 401 不刷新）'}
        </strong>
        {!compact && !!b.login_exchange_roles?.length && (
          <p>换取角色 · {b.login_exchange_roles.join('、')}</p>
        )}
        {!compact && b.mode === 'blackbox' && (
          <p>
            每秒请求 {b.blackbox_policy?.rate_limit_rps ?? '不额外限制'} · 响应上限{' '}
            {b.blackbox_policy?.max_response_bytes ?? 2000000} 字节 · 超时{' '}
            {b.blackbox_policy?.timeout_sec ?? 10} 秒。写操作零重试。
          </p>
        )}
      </section>
    )
  )
}
