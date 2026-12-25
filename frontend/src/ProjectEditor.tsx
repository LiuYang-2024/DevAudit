import { useEffect, useRef, useState } from 'react'
import { api, ApiError, collect, Intent } from './api.ts'
import type {
  Config,
  Profile,
  Environment,
  Mode,
  Severity,
  Category,
  RuntimeProbe,
  ContractProbe,
  ProbeSource,
} from './types.ts'
import {
  compatible,
  draft,
  serialize,
  samples,
  capabilities,
  conflicts,
  applyCorrections,
  validate,
  categories,
  modes,
  readonlyMethods,
  type Issue,
  type SampleRow,
} from './domain.ts'
import {
  Icon,
  Title,
  Modal,
  Notice,
  Skeleton,
  focusField,
  settings,
  useLoad,
  useAction,
} from './ui.tsx'
import { Materials } from './Materials.tsx'
import { Models } from './Models.tsx'

const steps = ['基线与模式', '材料与运行', '策略与核对']
type Change = (patch: Partial<Config>) => void

function Baseline({ c, change }: { c: Config; change: Change }) {
  return (
    <>
      <h2>项目基线</h2>
      <div className="fields">
        <label>
          项目名称 *
          <input
            required
            id="name"
            value={c.name}
            onChange={(e) => change({ name: e.target.value })}
          />
        </label>
        <label>
          声明版本 *
          <input
            required
            id="version_ref"
            placeholder="版本标签或提交号"
            value={c.version_ref}
            onChange={(e) => change({ version_ref: e.target.value })}
          />
        </label>
      </div>
      <label>
        描述
        <textarea
          rows={2}
          value={c.description ?? ''}
          onChange={(e) => change({ description: e.target.value })}
        />
      </label>
      <div className="fields">
        <label>
          环境 {c.mode !== 'static_only' && '*'}
          <select
            value={c.environment}
            onChange={(e) =>
              change({
                environment: e.target.value as Environment,
                confirm_prod: false,
                ...(e.target.value === 'prod' ? { allowed_methods: readonlyMethods } : {}),
              })
            }
          >
            {['local', 'dev', 'staging', 'prod'].map((v) => (
              <option value={v} key={v}>
                {v}
                {v === 'prod' ? ' · 默认禁止' : ''}
              </option>
            ))}
          </select>
        </label>
        <div>
          <div className="mb-1">审查模式 *</div>
          <div className="segments">
            {(Object.keys(modes) as Mode[]).map((mode) => (
              <button
                key={mode}
                aria-pressed={c.mode === mode}
                onClick={() =>
                  change({
                    mode,
                    confirm_prod: false,
                    confirm_remote: false,
                    allowed_methods: c.allowed_methods ?? readonlyMethods,
                  })
                }
              >
                {modes[mode]}
              </button>
            ))}
          </div>
        </div>
      </div>
      {c.environment === 'prod' && (
        <label className="check missing notice">
          <input
            type="checkbox"
            id="confirm_prod"
            checked={!!c.confirm_prod}
            onChange={(e) => change({ confirm_prod: e.target.checked })}
          />
          我确认使用生产环境，运行方法强制只读
        </label>
      )}
      <hr />
      <label className="check">
        <input
          type="checkbox"
          checked={!!c.strict_offline}
          onChange={(e) => change({ strict_offline: e.target.checked })}
        />
        严格离线
      </label>
      <p>仅允许回环目标和明确声明无云转发的本机模型。白盒和黑盒仍可核准确定性接口验证。</p>
    </>
  )
}
function Policy({
  c,
  change,
  profiles,
  open,
}: {
  c: Config
  change: Change
  profiles: Profile[]
  open: () => void
}) {
  const overrides = c.blocking_policy?.blocking_category_overrides ?? {}
  const threshold = c.blocking_policy?.blocking_min_severity ?? 'High'
  return (
    <>
      <h2>模型与策略</h2>
      <div className="row items-end">
        <label className="grow">
          模型选择 *
          <select
            id="ai_profile_id"
            value={c.ai_profile_id ?? ''}
            onChange={(e) =>
              change({
                ai_profile_id: e.target.value || null,
                ai_provider_mode:
                  profiles.find((m) => m.id === e.target.value)?.provider_mode ?? 'disabled',
              })
            }
          >
            <option value="">纯规则 · disabled</option>
            {c.ai_profile_id &&
              !profiles.some(
                (m) => m.id === c.ai_profile_id && m.provider_mode === c.ai_provider_mode,
              ) && (
                <option value={c.ai_profile_id} disabled>
                  原模型不可用，请重新选择
                </option>
              )}
            {profiles
              .filter(
                (m) =>
                  m.provider_mode !== 'disabled' &&
                  (m.id !== c.ai_profile_id || m.provider_mode === c.ai_provider_mode),
              )
              .map((m) => (
                <option key={m.id} value={m.id} disabled={!compatible(m, !!c.strict_offline)}>
                  {m.label} · {m.provider_mode} · {m.model_name}{' '}
                  {!compatible(m, !!c.strict_offline) && '· 严格离线不可用'}
                </option>
              ))}
          </select>
        </label>
        <button onClick={open}>管理模型</button>
      </div>
      <label>
        阻塞阈值
        <select
          value={threshold}
          onChange={(e) =>
            change({
              blocking_policy: {
                ...c.blocking_policy,
                blocking_min_severity: e.target.value as Severity,
              },
            })
          }
        >
          {['Critical', 'High', 'Medium', 'Low', 'Info'].map((s) => (
            <option key={s} value={s}>
              {s} 及以上
            </option>
          ))}
        </select>
      </label>
      <div>
        <h3>分类覆盖</h3>
        <p>默认 {threshold} 及以上阻塞。以下显式设置优先于阈值。</p>
      </div>
      <div className="fields">
        {(Object.keys(categories) as Category[]).map((k) => (
          <label key={k}>
            {categories[k]}
            <select
              value={String(overrides[k] ?? '')}
              onChange={(e) => {
                const next = { ...overrides }
                if (!e.target.value) delete next[k]
                else next[k] = e.target.value === 'true'
                change({
                  blocking_policy: { ...c.blocking_policy, blocking_category_overrides: next },
                })
              }}
            >
              <option value="">跟随阈值</option>
              <option value="true">始终阻塞</option>
              <option value="false">不阻塞</option>
            </select>
          </label>
        ))}
      </div>
      <label className="check">
        <input
          type="checkbox"
          checked={!!c.strong_build_check}
          onChange={(e) => change({ strong_build_check: e.target.checked })}
        />
        强构建核验
      </label>
      <p>开启后，构建未核验匹配将提示交付风险。保存只影响新批次。</p>
      <hr />
      <h3>核对输入</h3>
      <p>
        {c.name} · {c.version_ref} · {c.environment} · {modes[c.mode]}{' '}
        {c.strict_offline && ' · 严格离线'}
      </p>
      <code>{c.mode !== 'static_only' ? c.base_url : '不访问运行服务'}</code>
    </>
  )
}

export function ProjectEditor({ id }: { id?: string }) {
  const detail = useLoad(async (signal) => (id ? api.project(id, signal) : null))
  const profiles = useLoad((signal) => collect(api.profiles, signal))
  const [c, setConfig] = useState<Config>(() => draft())
  const [rows, setRows] = useState<SampleRow[]>([])
  const [step, setStep] = useState(0)
  const [manage, setManage] = useState(false)
  const [reconcile, setReconcile] = useState(false)
  const [saved, setSaved] = useState(false)
  const [contract, setContract] = useState<ContractProbe>()
  const [runtime, setRuntime] = useState<RuntimeProbe>()
  const intent = useRef(new Intent())
  const action = useAction()
  const original = detail.data?.config
  useEffect(() => {
    if (original) {
      setConfig(draft(original))
      setRows(samples(original))
    }
  }, [original])
  const models = profiles.data ?? []
  const missingModel =
    c.ai_profile_id &&
    profiles.data &&
    !models.some((m) => m.id === c.ai_profile_id && m.provider_mode === c.ai_provider_mode)

  const selected = models.find((m) => m.id === c.ai_profile_id)
  const blocked = conflicts(c, selected)
  const issues = validate(c, rows, models)
  const body = serialize(c, rows)
  if (body.exclude_globs) body.exclude_globs = body.exclude_globs.filter((s) => s.trim())
  const unchanged =
    !!original && JSON.stringify(body) === JSON.stringify(serialize(draft(original)))
  const preview = capabilities(
    c,
    !!runtime?.reachable && !!runtime.build_ref,
    !!(
      rows.some((r) => r.name && r.value) || c.scoped_samples?.some((r) => r.param_name && r.value)
    ),
  )
  const busy = !!action.busy || profiles.loading || detail.loading
  const canProbe = !!id && unchanged && !blocked.length && !profiles.error && !busy && !missingModel
  function change(patch: Partial<Config>) {
    if ('openapi_ref' in patch || 'base_url' in patch || 'mode' in patch) {
      setContract(undefined)
      setRuntime(undefined)
    }
    setConfig((current) => ({ ...current, ...patch }))
    setSaved(false)
    action.setError('')
  }
  function locate(issue: Issue) {
    setStep(issue.step)
    focusField(issue.field)
  }
  function fix() {
    const fixed = applyCorrections(c, blocked)
    setConfig(fixed)
    setSaved(false)
    action.setError('')
    if (fixed.base_url !== c.base_url || fixed.openapi_ref !== c.openapi_ref) {
      setRuntime(undefined)
      setContract(undefined)
    }
    locate(blocked.find((i) => i.step === 1) ?? blocked[0])
  }
  function locateError(e: unknown) {
    if (!(e instanceof ApiError)) return
    const text = e.problem.message + ' ' + (e.problem.suggestion ?? '')
    const field = [
      'name',
      'version_ref',
      'source_dir',
      'manual_api_doc_path',
      'requirements_path',
      'contract_rules_path',
      'arch_doc_path',
      'test_records_path',
      'openapi_ref',
      'base_url',
      'ai_profile_id',
    ].find((f) => text.includes(f))
    if (field)
      locate({
        step: field === 'ai_profile_id' ? 2 : field === 'name' || field === 'version_ref' ? 0 : 1,
        field,
        message: text,
      })
    else if (
      [
        'UNSAFE_PATH_OR_SSRF_BLOCKED',
        'STRICT_OFFLINE_CONFLICT',
        'PROJECT_POLICY_VIOLATION',
      ].includes(e.problem.code)
    )
      locate({
        step: 1,
        field:
          c.manual_api_doc_path !== original?.manual_api_doc_path
            ? 'manual_api_doc_path'
            : c.mode === 'blackbox'
              ? 'openapi_ref'
              : 'source_dir',
        message: text,
      })
  }
  function save() {
    if (issues.length) {
      locate(issues[0])
      return
    }
    action.run(
      'save',
      async (live) => {
        const project = id
          ? await api.saveProject(id, body)
          : await api.createProject(body, intent.current)
        if (!live()) return
        if (!id) {
          location.hash = settings(project.project_id)
          return
        }
        setSaved(true)
        detail.refresh()
      },
      (e) => {
        if (!(e instanceof ApiError) || e.status >= 500 || e.status === 409) {
          if (id) detail.refresh()
          else setReconcile(true)
        } else locateError(e)
      },
    )
  }
  function probe(source: ProbeSource | 'service') {
    if (!id || !canProbe) return
    action.run(
      'probe',
      async () => {
        if (source === 'service') {
          setRuntime(undefined)
          setRuntime(await api.probeRuntime(id))
        } else {
          setContract(undefined)
          setContract(await api.probeOpenapi(id, source))
        }
      },
      locateError,
    )
  }
  if (detail.loading) return <Skeleton />
  if (detail.error)
    return (
      <Notice>
        {detail.error} <button onClick={detail.refresh}>重试</button>
      </Notice>
    )
  return (
    <>
      <Title
        title={id ? '项目设置' : '新建项目'}
        subtitle={
          id
            ? '当前配置用于新批次，已有批次保留冻结输入。'
            : '先建立项目，再探测服务和绑定角色凭证。'
        }
      >
        <a className="btn" href="#/">
          取消
        </a>
      </Title>
      {profiles.error && (
        <Notice>
          {profiles.error} <button onClick={profiles.refresh}>重试模型列表</button>
        </Notice>
      )}
      <div className="editor grid gap-6 items-start">
        <fieldset disabled={busy} className="panel stack">
          <div className="steps">
            {steps.map((label, i) => (
              <button
                key={label}
                aria-current={step === i ? 'step' : undefined}
                onClick={() => setStep(i)}
              >
                <span>{i + 1}</span>
                {label}
              </button>
            ))}
          </div>
          {step === 0 ? (
            <Baseline c={c} change={change} />
          ) : step === 1 ? (
            <Materials
              {...{
                c,
                change,
                project: id,
                rows,
                setRows: (r) => {
                  setRows(r)
                  setSaved(false)
                },
                canProbe,
                probe,
                contract,
                runtime,
              }}
            />
          ) : (
            <>
              <Policy c={c} change={change} profiles={models} open={() => setManage(true)} />
              {id ? (
                <a
                  className="btn"
                  href={'#/models/' + id}
                  onClick={(e) => {
                    if (!unchanged && !confirm('未保存的更改将丢失，继续配置项目路由？'))
                      e.preventDefault()
                  }}
                >
                  按节点模型路由 · {id}
                </a>
              ) : (
                <p>先创建项目，再配置四节点模型路由。</p>
              )}
            </>
          )}
          {blocked.length > 0 && (
            <Notice>
              <div className="stack">
                {blocked.map((i) => (
                  <div key={i.field}>{i.message}</div>
                ))}
                <div className="row">
                  <button onClick={fix}>应用修正</button>
                  {blocked.some((i) => i.field === 'ai_profile_id') && (
                    <>
                      <button
                        onClick={() =>
                          change({ ai_provider_mode: 'disabled', ai_profile_id: null })
                        }
                      >
                        切换纯规则
                      </button>
                      <button onClick={() => setManage(true)}>管理模型</button>
                    </>
                  )}
                </div>
              </div>
            </Notice>
          )}
          <Notice>{action.error}</Notice>
          {reconcile && (
            <Notice tone="missing">
              创建结果未确认，请先核对已存在项目。
              <button
                onClick={() =>
                  action.run('verify', async (live) => {
                    const projects = await collect(api.projects, new AbortController().signal)
                    if (!live()) return
                    const same = projects.filter(
                      (p) => p.name === c.name && p.version_ref === c.version_ref,
                    )
                    setReconcile(false)
                    if (!same.length) {
                      action.setError('未查到同名同版本项目，请核对草稿再保存。')
                    } else
                      action.setError(
                        '已有同名同版本项目 ' +
                          same.map((p) => p.project_id).join('、') +
                          '，请返回总览核对。',
                      )
                  })
                }
              >
                查询项目
              </button>
              <a href="#/" className="btn">
                返回总览
              </a>
            </Notice>
          )}
          {saved && <Notice tone="pass">项目已保存。</Notice>}
          {action.busy && (
            <p role="status">{action.busy === 'probe' ? '正在探测…' : '正在保存…'}</p>
          )}
          <div className="between border-t pt-4">
            <button disabled={!step} onClick={() => setStep(step - 1)}>
              上一步
            </button>
            <div className="row">
              {id && step === 1 && (
                <button disabled={!!blocked.length || !!profiles.error} onClick={save}>
                  保存配置
                </button>
              )}
              {step < 2 ? (
                <button className="primary" onClick={() => setStep(step + 1)}>
                  下一步
                  <Icon name="arrow_forward" />
                </button>
              ) : (
                <button
                  className="primary"
                  disabled={reconcile || !!blocked.length || !!profiles.error}
                  onClick={save}
                >
                  {id ? '保存配置' : '创建项目'}
                </button>
              )}
            </div>
          </div>
        </fieldset>
        <aside className="panel stack preview">
          <h2>能力预览</h2>
          {issues.length > 0 && (
            <div className="stack">
              <h3>待完善 · {issues.length}</h3>
              {issues.map((i, n) => (
                <button className="jump" key={n} onClick={() => locate(i)}>
                  {i.message}
                  <Icon name="arrow_outward" />
                </button>
              ))}
            </div>
          )}
          {(
            [
              ['可检查', preview.can],
              ['材料与风险', preview.gaps],
              ['未测范围', preview.untested],
              ['已保存配置提示', detail.data?.warnings ?? []],
            ] as const
          ).map(
            ([title, items]) =>
              items.length > 0 && (
                <div key={title}>
                  <h3>{title}</h3>
                  <ul>
                    {items.map((t) => (
                      <li key={t}>{t}</li>
                    ))}
                  </ul>
                </div>
              ),
          )}
          <div className="notice missing">
            <h3>建议上限 · 预估</h3>
            {preview.ceiling}
          </div>
          <small>以服务端校验和实际报告为准。</small>
        </aside>
      </div>
      {manage && (
        <Modal
          title="管理模型"
          close={() => {
            setManage(false)
            profiles.refresh()
          }}
        >
          <Models projectId={id} strict={c.strict_offline} />
        </Modal>
      )}
    </>
  )
}
