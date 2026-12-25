import { useEffect, useRef, useState } from 'react'
import { api, ApiError, collect, Intent } from './api.ts'
import { RoutingPanel } from './RoutingPanel.tsx'
import {
  agentInput,
  agentMode,
  approved,
  available,
  requiresSecret,
  compatible,
  loopback,
  passed,
  profileBody,
  profileForm,
  validRoot,
} from './domain.ts'
import type {
  Agent,
  Catalog,
  Provider,
  Profile,
  ProfileInput,
  Preset,
  SelfCheck,
  ProjectRow,
  Secret,
} from './types.ts'
import { Icon, Notice, Skeleton, Title, focusField, useAction, useLoad } from './ui.tsx'
import { SecretDialog } from './Secrets.tsx'

const presets: Record<Preset, string> = {
  openai_compatible: 'OpenAI 兼容',
  gemini: 'Gemini 兼容',
  ollama: 'Ollama',
  custom: '自定义',
}
const checkLabels = { ok: '通过', failed: '失败', skipped: '跳过' }
function Results({
  check,
  loading,
  failed,
  history,
}: {
  check?: SelfCheck
  loading: boolean
  failed: boolean
  history: boolean
}) {
  const ok = check && passed(check)
  const tone =
    failed || check?.json_valid === false || check?.status === 'failed' || check?.error_code
      ? 'fail'
      : ok
        ? 'pass'
        : ''
  const sections = [
    [
      '连通与延迟',
      check && Number.isFinite(check.latency_ms) ? check.latency_ms + ' ms' : '未取得',
    ],
    [
      'JSON 结构',
      check?.json_valid === false || check?.error_code === 'INVALID_MODEL_JSON'
        ? '失败 · 非法 JSON'
        : check?.json_valid
          ? '结构有效'
          : '未取得',
    ],
    ['能力标签', check?.capability_tags?.join(' · ') || '未取得'],
  ]
  return (
    <div className="stack" aria-live="polite">
      <div className="between">
        <h3>{history ? '历史结果 · 待重检' : '自检结果'}</h3>
        {!loading && (failed || check) && (
          <span className={'badge ' + tone}>
            {failed || tone === 'fail'
              ? '失败'
              : ok
                ? '通过'
                : check?.status === 'skipped'
                  ? '已跳过'
                  : '未取得完整结果'}{' '}
            {check?.error_code}
          </span>
        )}
      </div>
      <div className="grid sm:grid-cols-3 gap-3">
        {sections.map(([label, text]) => (
          <div
            key={label}
            className={
              'result ' +
              (!loading && tone === 'fail' && (label === 'JSON 结构' || failed) ? 'fail' : '')
            }
          >
            <small>{label}</small>
            <div>{loading ? '检测中…' : text}</div>
          </div>
        ))}
      </div>
    </div>
  )
}

export function Models({ projectId, strict = false }: { projectId?: string; strict?: boolean }) {
  const profiles = useLoad((signal) => collect(api.profiles, signal))
  const projects = useLoad((signal) => collect(api.projects, signal))
  const [id, setId] = useState<string>()
  const [form, setForm] = useState<ProfileInput>(profileForm())
  const [project, setProject] = useState(projectId ?? '')
  const [offline, setOffline] = useState(strict)
  const [dialog, setDialog] = useState<'key' | 'recover'>()
  const [keyInfo, setKeyInfo] = useState<Secret>()
  const [check, setCheck] = useState<SelfCheck>()
  const [failed, setFailed] = useState(false)
  const [historical, setHistorical] = useState(false)
  const [notice, setNotice] = useState('')
  const intent = useRef(new Intent())
  const action = useAction()
  const detection = useAction()
  const [catalog, setCatalog] = useState<Catalog>()
  const agent = agentMode(form.provider_mode)
  const entry = catalog?.items.find(
    (a) => a.provider_mode === form.provider_mode && a.allowlist_id === form.allowlist_id,
  )
  const list = profiles.data ?? []
  const current = list.find((m) => m.id === id)
  const enabled = form.provider_mode === 'byom_api'
  const context = projects.data?.find((p) => p.project_id === project)
  const restricted =
    offline || !!context?.strict_offline || strict || !!(project && (!context || projects.error))
  const local = loopback(form.base_url)
  const receiverChanged =
    !!current &&
    ((enabled &&
      (current.base_url !== form.base_url || current.preset_type !== form.preset_type)) ||
      (agent && current.allowlist_id !== form.allowlist_id) ||
      current.provider_mode !== form.provider_mode)
  const oldMask = !receiverChanged ? current?.secret_mask : null
  const mask = keyInfo?.secret_mask ?? oldMask
  const badLocal = !compatible(form, restricted)
  const pending = profiles.loading || !!action.busy || !!detection.busy || projects.loading
  const body = profileBody(form, current)
  const dirty = !id || !current || !!Object.keys(body).length
  const needsKey = ((enabled && !local) || requiresSecret(entry)) && !mask
  const invalid = !form.label.trim()
    ? ['model-label', '请填写配置名称。']
    : agent && !approved(form, entry)
      ? ['agent-entry', '请先检测本机 Agent，选择可用目录项与核准模型。']
      : enabled && !validRoot(form.base_url)
        ? ['model-url', '请输入有效的模型服务根地址，不能带查询、片段或密件。']
        : enabled && !form.model_name?.trim()
          ? ['model-name', '请填写模型名。']
          : (enabled || agent) &&
              form.timeout_sec !== undefined &&
              (!Number.isSafeInteger(form.timeout_sec) || form.timeout_sec <= 0)
            ? ['model-time', '超时须为正整数。']
            : needsKey
              ? ['model-key', '请先为这个接收方提交新的 Key。']
              : undefined
  function select(item?: Profile) {
    setId(item?.id)
    setForm(profileForm(item))
    setKeyInfo(undefined)
    setDialog(undefined)
    setCheck(undefined)
    setFailed(false)
    setHistorical(false)
    setNotice('')
    action.setError('')
    intent.current.reset()
  }
  useEffect(() => {
    if (profiles.data && id && !current && !profiles.loading) select()
  }, [profiles.data, profiles.loading, id, current])
  function update(patch: Partial<ProfileInput>, reset = false) {
    setNotice('')
    action.setError('')
    if (reset) {
      setKeyInfo(undefined)
      setDialog(undefined)
    }
    setForm({
      ...form,
      ...patch,
      ...(reset ? { declared_strict_local: false, secret_ref: undefined } : {}),
    })
  }
  function switchMode(mode: Provider, item?: Agent) {
    if (!item && mode === form.provider_mode) return
    setKeyInfo(undefined)
    setDialog(undefined)
    action.setError('')
    setNotice('')
    setForm({
      label: form.label || item?.label || '',
      is_default: form.is_default,
      provider_mode: mode,
      ...(mode === 'byom_api' ? { preset_type: 'openai_compatible' } : {}),
      ...(item ? { allowlist_id: item.allowlist_id, model_name: item.models[0] } : {}),
    })
  }
  function detect() {
    if (agent && keyInfo) {
      setKeyInfo(undefined)
      setForm({ ...form, secret_ref: undefined })
    }
    setCatalog(undefined)
    detection.run('detect', async (live) => {
      const next = await api.detectLocal()
      if (live()) setCatalog(next)
    })
  }
  function save() {
    if (badLocal || pending) return
    if (invalid) {
      action.setError(invalid[1])
      focusField(invalid[0])
      return
    }
    action.run(
      'save',
      async (live) => {
        const input = agent ? agentInput(form, entry) : { ...form }
        if (enabled && !mask && local) input.secret_ref = null
        const item = current
          ? await api.updateProfile(current.id, profileBody(input, current))
          : await api.createProfile(profileBody(input), intent.current)
        if (!live()) return
        const previous = check
        select(item)
        setCheck(previous)
        setHistorical(!!previous || !!current?.last_check_at)
        setNotice(
          item.provider_mode === 'disabled' ? '纯规则配置已保存。' : '模型配置已保存，请重新自检。',
        )
        profiles.refresh()
      },
      (e) => {
        if (!(e instanceof ApiError) || e.status >= 500 || e.status === 409) profiles.refresh()
        if (e instanceof ApiError && e.status === 400)
          focusField(agent ? 'agent-entry' : 'model-label')
        if (
          e instanceof ApiError &&
          e.problem.code === 'SECRET_REAUTH_REQUIRED' &&
          id &&
          (!agent || requiresSecret(entry))
        )
          setDialog('recover')
      },
    )
  }
  function remove() {
    if (!id || !confirm('确认删除此配置和对应的会话凭证？')) return
    action.run(
      'delete',
      async (live) => {
        await api.deleteProfile(id)
        if (live()) {
          select()
          setNotice('已删除模型配置。')
          profiles.refresh()
        }
      },
      () => profiles.refresh(),
    )
  }
  function test() {
    if (!id || badLocal || pending || dirty || invalid) return
    setCheck(undefined)
    setFailed(false)
    setNotice('')
    setHistorical(false)
    action.run(
      'check',
      async (live) => {
        const result = await api.check(id, {
          ...(project ? { project_id: project } : {}),
          ...(offline || strict ? { strict_offline: true } : {}),
        })
        if (live()) {
          setCheck(result)
          profiles.refresh()
        }
      },
      (e) => {
        setFailed(true)
        profiles.refresh()
        if (
          e instanceof ApiError &&
          e.problem.code === 'SECRET_REAUTH_REQUIRED' &&
          e.problem.scope !== 'target' &&
          (!agent || requiresSecret(entry))
        )
          setDialog('recover')
      },
    )
  }
  return (
    <>
      <Title title="模型 API" subtitle="在本机管理模型服务。待测项目的 OpenAPI 在项目设置中配置。">
        <div className="row">
          <button
            disabled={pending}
            onClick={() => {
              profiles.refresh()
              projects.refresh()
            }}
          >
            <Icon name="refresh" />
            刷新
          </button>
          <button className="primary" disabled={pending} onClick={() => select()}>
            <Icon name="add" />
            新增
          </button>
        </div>
      </Title>
      <section className="panel stack">
        <div className="between">
          <h2>受管 Agent 目录</h2>
          <button id="detect-local" disabled={pending} onClick={detect}>
            {detection.busy ? '检测中…' : detection.error ? '重试检测' : '检测本机 Agent'}
          </button>
        </div>
        <p>
          防止远程命令执行。Web
          仅能选择预设或本机白名单，不能输入命令、参数或自定义地址。检测只读，不启动程序或联网。维护位置{' '}
          <code>~/.devaudit/cli_allowlist.yaml</code>
        </p>
        <Notice>{detection.error}</Notice>
        {detection.busy && <Skeleton />}
        {catalog && (
          <>
            {catalog.warnings.map((w, i) => (
              <Notice key={i} tone="missing">
                {w}
              </Notice>
            ))}
            {!catalog.items.some(available) && (
              <p>没有可用项。请在本机维护白名单及核准模型后重新检测。</p>
            )}
            {!!catalog.items.length && (
              <div className="tablewrap">
                <table>
                  <thead>
                    <tr>
                      <th>来源</th>
                      <th>名称</th>
                      <th>可用性</th>
                      <th>核准模型</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {catalog.items.map((a) => (
                      <tr key={a.provider_mode + a.allowlist_id}>
                        <td>
                          {a.source ?? (a.allowlist_id === 'gemini' ? '本机预设' : '本机白名单')} ·{' '}
                          {a.provider_mode}
                        </td>
                        <td>
                          {a.label} · {a.allowlist_id}
                        </td>
                        <td>{a.availability}</td>
                        <td>{a.models.join('、') || '未核准'}</td>
                        <td>
                          <button
                            disabled={pending || !available(a) || restricted}
                            onClick={() => {
                              select()
                              setForm({
                                label: a.label,
                                provider_mode: a.provider_mode,
                                allowlist_id: a.allowlist_id,
                                model_name: a.models[0],
                              })
                              focusField('model-label')
                            }}
                          >
                            选择
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
        {restricted && (
          <Notice tone="missing">
            严格离线已阻止 CLI/MCP。
            <button disabled={pending} onClick={() => switchMode('disabled')}>
              切换纯规则
            </button>
          </Notice>
        )}
      </section>
      <Notice>{profiles.error}</Notice>
      <div className="models grid gap-6">
        <section className="panel stack self-start">
          <h2>本机配置</h2>
          {profiles.loading ? (
            <Skeleton />
          ) : !list.length && !profiles.error ? (
            <p>尚未配置模型。可新增模型，也可直接使用纯规则。</p>
          ) : (
            list.map((item) => (
              <button
                className="model-item"
                aria-pressed={id === item.id}
                key={item.id}
                disabled={pending}
                onClick={() => select(item)}
              >
                <span>
                  {item.label} {item.is_default ? '· 默认' : ''}
                </span>
                <small>
                  {item.provider_mode === 'disabled' ? '纯规则' : (item.secret_mask ?? '免鉴权')} ·{' '}
                  {item.last_check_status ? checkLabels[item.last_check_status] : '未自检'}
                </small>
                {item.last_check_at && (
                  <small>{new Date(item.last_check_at).toLocaleString()}</small>
                )}
              </button>
            ))
          )}
        </section>
        <fieldset className="panel stack" disabled={pending || !!profiles.error}>
          <div className="between">
            <h2>{id ? '编辑配置' : '新增配置'}</h2>
            <div className="segments">
              {(['disabled', 'byom_api', 'local_cli_agent', 'http_mcp_agent'] as const).map(
                (mode, i) => (
                  <button
                    key={mode}
                    aria-pressed={form.provider_mode === mode}
                    onClick={() => switchMode(mode)}
                  >
                    {['纯规则', '自带 API', '本机 CLI', 'HTTP / MCP'][i]}
                  </button>
                ),
              )}
            </div>
          </div>
          <div className="fields">
            <label>
              名称 *
              <input
                id="model-label"
                value={form.label}
                onChange={(e) => update({ label: e.target.value })}
              />
            </label>
            {enabled && (
              <label>
                预设 *
                <select
                  value={form.preset_type}
                  onChange={(e) =>
                    update(
                      {
                        preset_type: e.target.value as Preset,
                        base_url: e.target.value === 'ollama' ? 'http://127.0.0.1:11434' : '',
                      },
                      true,
                    )
                  }
                >
                  {Object.entries(presets).map(([v, t]) => (
                    <option key={v} value={v}>
                      {t}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
          {enabled ? (
            <>
              <div className="fields">
                <label>
                  模型 Base URL *
                  <input
                    id="model-url"
                    value={form.base_url ?? ''}
                    onChange={(e) => update({ base_url: e.target.value }, true)}
                  />
                </label>
                <label>
                  模型名 *
                  <input
                    id="model-name"
                    value={form.model_name ?? ''}
                    onChange={(e) => update({ model_name: e.target.value })}
                  />
                </label>
                <div>
                  <span>API Key</span>
                  <div className="row mt-1">
                    <button
                      id="model-key"
                      onClick={() => setDialog('key')}
                      disabled={!validRoot(form.base_url)}
                    >
                      {mask ? '更换' : '填写'} Key
                    </button>
                    <small>{mask || (local ? '本机免鉴权可留空' : '未提供')}</small>
                  </div>
                </div>
                <label>
                  超时（秒）
                  <input
                    id="model-time"
                    type="number"
                    min="1"
                    placeholder="服务默认值"
                    value={form.timeout_sec ?? ''}
                    onChange={(e) =>
                      update({ timeout_sec: e.target.value ? Number(e.target.value) : undefined })
                    }
                  />
                </label>
              </div>
              <label className="check">
                <input
                  type="checkbox"
                  disabled={!local}
                  checked={!!form.declared_strict_local}
                  onChange={(e) => update({ declared_strict_local: e.target.checked })}
                />
                确认为纯本机离线推理、无上游云转发
              </label>
              {receiverChanged && (
                <Notice tone="missing">接收方已变化，旧凭证不会沿用。请为新接收方重新授权。</Notice>
              )}
            </>
          ) : agent ? (
            <>
              <div className="fields">
                <label>
                  受管目录 *
                  <select
                    id="agent-entry"
                    disabled={restricted || !catalog}
                    value={form.allowlist_id ?? ''}
                    onChange={(e) =>
                      switchMode(
                        form.provider_mode,
                        catalog?.items.find(
                          (a) =>
                            a.provider_mode === form.provider_mode &&
                            a.allowlist_id === e.target.value,
                        ),
                      )
                    }
                  >
                    <option value="" disabled>
                      请先检测并选择
                    </option>
                    {!entry && form.allowlist_id && (
                      <option disabled value={form.allowlist_id}>
                        {form.allowlist_id} · 待核对
                      </option>
                    )}
                    {catalog?.items
                      .filter((a) => a.provider_mode === form.provider_mode)
                      .map((a) => (
                        <option
                          key={a.allowlist_id}
                          value={a.allowlist_id}
                          disabled={!available(a)}
                        >
                          {a.label} · {a.allowlist_id} · {a.availability}
                        </option>
                      ))}
                  </select>
                </label>
                <label>
                  核准模型 *
                  <select
                    id="model-name"
                    value={form.model_name ?? ''}
                    disabled={restricted || !entry || !available(entry)}
                    onChange={(e) => update({ model_name: e.target.value })}
                  >
                    <option value="" disabled>
                      选择核准模型
                    </option>
                    {form.model_name && !entry?.models.includes(form.model_name) && (
                      <option disabled value={form.model_name}>
                        {form.model_name} · 待核对
                      </option>
                    )}
                    {entry?.models.map((m) => (
                      <option key={m}>{m}</option>
                    ))}
                  </select>
                </label>
                <label>
                  超时（秒）
                  <input
                    id="model-time"
                    type="number"
                    min="1"
                    placeholder="服务默认值"
                    value={form.timeout_sec ?? ''}
                    onChange={(e) =>
                      update({ timeout_sec: e.target.value ? Number(e.target.value) : undefined })
                    }
                  />
                </label>
                {form.provider_mode === 'http_mcp_agent' && (
                  <div>
                    受管端点 ·{' '}
                    <code>
                      {entry?.endpoint ??
                        entry?.base_url ??
                        ((!receiverChanged && current?.base_url) || '由服务端解析')}
                    </code>
                    {requiresSecret(entry) && (
                      <div className="row">
                        <button
                          id="model-key"
                          disabled={restricted || !approved(form, entry)}
                          onClick={() => setDialog('key')}
                        >
                          {mask ? '更换' : '填写'} Key
                        </button>
                        {mask}
                      </div>
                    )}
                  </div>
                )}
              </div>
              {!approved(form, entry) && (
                <p>
                  请检测本机 Agent 后核对可用目录与模型。<button onClick={detect}>重新检测</button>
                </p>
              )}
            </>
          ) : (
            <p>纯规则不调用外部模型。保留确定性检查，动态范围由项目规则决定。</p>
          )}
          <label className="check">
            <input
              type="checkbox"
              checked={!!form.is_default}
              onChange={(e) => update({ is_default: e.target.checked })}
            />
            设为工作区默认配置
          </label>
          <div className="between">
            <div>
              {id && (
                <button className="danger" onClick={remove}>
                  删除
                </button>
              )}
            </div>
            <button
              className="primary"
              onClick={save}
              disabled={!dirty || badLocal || (agent && !approved(form, entry))}
            >
              {action.busy === 'save' ? '保存中…' : '保存配置'}
            </button>
          </div>
          <Notice>{action.error}</Notice>
          <Notice tone="pass">{notice}</Notice>
          <hr />
          <div className="between">
            <h2>模型自检</h2>
            <button
              onClick={test}
              disabled={
                (!enabled && !agent) ||
                !!invalid ||
                dirty ||
                !!badLocal ||
                !!(project && !context) ||
                !!needsKey
              }
            >
              {action.busy === 'check' ? '检测中…' : '一键自检'}
            </button>
          </div>
          <p>自检将联系所选模型，仅发送微型检查，不授权任何批次外发。请先保存配置。</p>
          <div className="row">
            <select
              aria-label="自检项目"
              value={project}
              onChange={(e) => {
                setProject(e.target.value)
                setHistorical(!!check)
              }}
            >
              <option value="">不关联项目</option>
              {projects.data?.map((p: ProjectRow) => (
                <option key={p.project_id} value={p.project_id}>
                  {p.name}
                  {p.strict_offline ? ' · 严格离线' : ''}
                </option>
              ))}
            </select>
            <label className="check">
              <input
                type="checkbox"
                checked={restricted}
                disabled={strict || context?.strict_offline}
                onChange={(e) => {
                  setOffline(e.target.checked)
                  setHistorical(!!check)
                }}
              />
              严格离线
            </label>
          </div>
          <Notice>{projects.error}</Notice>
          {badLocal && (
            <Notice>
              {agent ? '严格离线已阻止 CLI/MCP。' : '严格离线仅允许已声明无云转发的回环模型。'}
              <button onClick={() => switchMode('disabled')}>切换纯规则</button>
            </Notice>
          )}
          <Results
            check={check}
            failed={failed}
            loading={action.busy === 'check'}
            history={historical || !!(dirty && (check || current?.last_check_at))}
          />
        </fieldset>
      </div>
      <section className="panel stack" id="routing">
        <div className="between">
          <h2 tabIndex={-1} id="routing-title">
            按节点模型路由
          </h2>
          <label>
            所属项目
            <select
              value={project}
              disabled={pending || !!projects.error}
              onChange={(e) => {
                setProject(e.target.value)
                setHistorical(!!check)
              }}
            >
              <option value="">请选择项目</option>
              {projects.data?.map((p) => (
                <option key={p.project_id} value={p.project_id}>
                  {p.name} · {p.project_id}
                  {p.strict_offline ? ' · 严格离线' : ''}
                </option>
              ))}
            </select>
          </label>
        </div>
        {projects.loading ? (
          <Skeleton />
        ) : projects.error ? (
          <Notice>
            {projects.error}
            <button onClick={projects.refresh}>重试</button>
          </Notice>
        ) : context ? (
          <RoutingPanel
            key={project}
            project={project}
            profiles={list}
            restricted={restricted}
            locked={pending || !!profiles.error}
          />
        ) : (
          <p>
            {projects.data?.length
              ? '请选择所属项目。自检也将使用此项目的离线策略。'
              : '暂无项目，请先创建项目。'}
          </p>
        )}
      </section>
      {dialog && (
        <SecretDialog
          binding={id && !receiverChanged ? { scope: 'ai', ai_profile_id: id } : { scope: 'ai' }}
          close={() => setDialog(undefined)}
          done={(value) => {
            setDialog(undefined)
            setKeyInfo(value)
            action.setError('')
            if (dialog === 'recover') {
              setNotice('凭证已补填，请重新自检。')
              profiles.refresh()
            } else update({ secret_ref: value.secret_ref })
          }}
        />
      )}
    </>
  )
}
