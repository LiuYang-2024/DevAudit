import { useEffect, useRef, useState } from 'react'
import { api, ApiError, collect, Intent } from './api.ts'
import { localModel, loopback, passed, profileBody, profileForm, validRoot } from './domain.ts'
import type { Profile, ProfileInput, Preset, SelfCheck, ProjectRow, Secret } from './types.ts'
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
    ['连通与延迟', check && Number.isFinite(check.latency_ms) ? check.latency_ms + ' ms' : '未取得'],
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
  const list = profiles.data ?? []
  const current = list.find((m) => m.id === id)
  const enabled = form.provider_mode === 'byom_api'
  const context = projects.data?.find((p) => p.project_id === project)
  const restricted = offline || !!context?.strict_offline || strict
  const local = loopback(form.base_url)
  const receiverChanged =
    !!current &&
    (current.base_url !== form.base_url ||
      current.preset_type !== form.preset_type ||
      current.provider_mode !== form.provider_mode)
  const oldMask = !receiverChanged ? current?.secret_mask : null
  const mask = keyInfo?.secret_mask ?? oldMask
  const badLocal = enabled && restricted && !localModel(form)
  const pending = profiles.loading || !!action.busy
  const body = profileBody(form, current)
  const dirty = !id || !current || !!Object.keys(body).length
  const needsKey = enabled && !local && !mask
  const invalid = !form.label.trim()
    ? ['model-label', '请填写配置名称。']
    : enabled && !validRoot(form.base_url)
      ? ['model-url', '请输入有效的模型服务根地址，不能带查询、片段或密件。']
      : enabled && !form.model_name?.trim()
        ? ['model-name', '请填写模型名。']
        : enabled &&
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
  function save() {
    if (invalid) {
      action.setError(invalid[1])
      focusField(invalid[0])
      return
    }
    action.run(
      'save',
      async (live) => {
        const input = { ...form }
        if (enabled && !mask && local) input.secret_ref = null
        const item = current
          ? await api.updateProfile(current.id, profileBody(input, current))
          : await api.createProfile(profileBody(input), intent.current)
        if (!live()) return
        const previous = check
        select(item)
        setCheck(previous)
        setHistorical(!!previous || !!current?.last_check_at)
        setNotice('模型配置已保存。')
        profiles.refresh()
      },
      (e) => {
        if (e instanceof ApiError && e.problem.code === 'SECRET_REAUTH_REQUIRED' && id)
          setDialog('recover')
      },
    )
  }
  function remove() {
    if (!id || !confirm('确认删除此配置和对应的会话凭证？')) return
    action.run('delete', async (live) => {
      await api.deleteProfile(id)
      if (live()) {
        select()
        setNotice('已删除模型配置。')
        profiles.refresh()
      }
    })
  }
  function test() {
    if (!id) return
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
        if (
          e instanceof ApiError &&
          e.problem.code === 'SECRET_REAUTH_REQUIRED' &&
          e.problem.scope !== 'target'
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
                {item.last_check_at && <small>{new Date(item.last_check_at).toLocaleString()}</small>}
              </button>
            ))
          )}
        </section>
        <fieldset className="panel stack" disabled={pending || !!profiles.error}>
          <div className="between">
            <h2>{id ? '编辑配置' : '新增配置'}</h2>
            <div className="segments">
              <button
                aria-pressed={!enabled}
                onClick={() =>
                  enabled &&
                  update(
                    {
                      provider_mode: 'disabled',
                      base_url: undefined,
                      preset_type: undefined,
                      model_name: undefined,
                      timeout_sec: undefined,
                    },
                    true,
                  )
                }
              >
                纯规则
              </button>
              <button
                aria-pressed={enabled}
                onClick={() =>
                  !enabled &&
                  update({ provider_mode: 'byom_api', preset_type: 'openai_compatible' }, true)
                }
              >
                自带 API
              </button>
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
            <button className="primary" onClick={save} disabled={!dirty || badLocal}>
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
              disabled={!enabled || dirty || !!badLocal || !!(project && !context) || !!needsKey}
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
            <Notice>严格离线仅允许已声明无云转发的回环模型。请修正地址和声明，或切换纯规则。</Notice>
          )}
          <Results
            check={check}
            failed={failed}
            loading={action.busy === 'check'}
            history={historical || !!(dirty && (check || current?.last_check_at))}
          />
        </fieldset>
      </div>
      {dialog && (
        <SecretDialog
          binding={id ? { scope: 'ai', ai_profile_id: id } : { scope: 'ai' }}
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
