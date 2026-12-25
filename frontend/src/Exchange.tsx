import { useEffect, useRef } from 'react'
import { api, Intent } from './api.ts'
import { Modal, Notice, useAction } from './ui.tsx'
import type { Auth, Config, LoginExchange, BlackboxPolicy } from './types.ts'
import {
  bindLogin,
  limits,
  policyKeys,
  policyDefaults,
  policyIssues,
  loginError,
} from './exchange.ts'

export function PolicyFields({
  config,
  change,
}: {
  config: Config
  change: (p: BlackboxPolicy | undefined) => void
}) {
  const policy = config.blackbox_policy
  const previous = useRef<BlackboxPolicy>(policyDefaults)
  const values: BlackboxPolicy = { ...policyDefaults, ...policy }
  const issues = policyIssues(config)
  return (
    <section className="stack paper">
      <label className="check">
        <input
          type="checkbox"
          checked={!!policy}
          onChange={(e) => {
            if (policy) previous.current = policy
            change(e.target.checked ? previous.current : undefined)
          }}
        />
        收紧黑盒 HTTP 请求限制
      </label>
      {policy && (
        <div className="fields policy-fields">
          {policyKeys.map((k) => {
            const [label, min, max] = limits[k]
            const error = issues.find((i) => i.field === k)
            return (
              <label key={k}>
                {label}
                <input
                  id={k}
                  type="number"
                  min={min}
                  max={max}
                  step={1}
                  required={k !== 'rate_limit_rps'}
                  aria-invalid={!!error}
                  value={Number.isNaN(values[k]) ? '' : (values[k] ?? '')}
                  onChange={(e) => {
                    const next = { ...values, [k]: e.target.valueAsNumber }
                    if (!e.target.value && k === 'rate_limit_rps') delete next.rate_limit_rps
                    change(next)
                  }}
                />
                {error && <span role="alert">{error.message}</span>}
              </label>
            )
          })}
        </div>
      )}
      <small>
        仅 GET/HEAD 可重试，写操作零重试。仅影响后续批次的目标 HTTP 请求，不涵盖浏览器、模型或登录。
      </small>
    </section>
  )
}
export function Declaration({
  x,
  update,
}: {
  x: LoginExchange
  update: (x: LoginExchange) => void
}) {
  const patch = (p: Partial<LoginExchange>) => update({ ...x, ...p })
  const t = x.body_template
  return (
    <div className="exchange stack">
      <div className="fields">
        <label>
          POST · 目标路径
          <input
            maxLength={256}
            value={x.endpoint_path}
            onChange={(e) => patch({ endpoint_path: e.target.value })}
          />
        </label>
        <label>
          请求格式
          <select
            value={x.content_type}
            onChange={(e) =>
              patch({ content_type: e.target.value as LoginExchange['content_type'] })
            }
          >
            <option>json</option>
            <option>form</option>
          </select>
        </label>
        <label>
          账号字段
          <input
            value={t.account_field}
            onChange={(e) => patch({ body_template: { ...t, account_field: e.target.value } })}
          />
        </label>
        <label>
          密文字段
          <input
            value={t.pass_field}
            onChange={(e) => patch({ body_template: { ...t, pass_field: e.target.value } })}
          />
        </label>
        <label>
          提取
          <select
            value={x.extract_from}
            onChange={(e) =>
              patch({
                extract_from: e.target.value as LoginExchange['extract_from'],
                extract_key: '',
              })
            }
          >
            <option value="json_path">JSON 路径</option>
            <option>header</option>
            <option>cookie</option>
          </select>
        </label>
        <label>
          提取名称或路径
          <input value={x.extract_key} onChange={(e) => patch({ extract_key: e.target.value })} />
        </label>
        <label>
          注入
          <select
            value={x.inject_as}
            onChange={(e) =>
              patch({
                inject_as: e.target.value as LoginExchange['inject_as'],
                inject_name: undefined,
              })
            }
          >
            <option value="bearer">Bearer</option>
            <option>header</option>
            <option>cookie</option>
          </select>
        </label>
        {x.inject_as !== 'bearer' && (
          <label>
            注入名称
            <input
              value={x.inject_name ?? ''}
              onChange={(e) => patch({ inject_name: e.target.value })}
            />
          </label>
        )}
      </div>
      <small>仅同源回环，不接受脚本。这里只填写字段名。</small>
      <Notice>{loginError(x)}</Notice>
    </div>
  )
}
export function ExchangeDialog({
  project,
  c,
  role,
  x,
  close,
  done,
}: {
  project: string
  c: Config
  role: string
  x: LoginExchange
  close: () => void
  done: (r: Auth) => void
}) {
  const account = useRef<HTMLInputElement>(null),
    pass = useRef<HTMLInputElement>(null)
  const action = useAction()
  useEffect(() => {
    const a = account.current,
      p = pass.current
    return () => {
      if (a) a.value = ''
      if (p) p.value = ''
    }
  }, [])
  function clear() {
    if (account.current) account.current.value = ''
    if (pass.current) pass.current.value = ''
  }
  function cancel() {
    clear()
    close()
  }
  function submit() {
    if (action.busy) return
    const value = { account_input: account.current!.value, pass_input: pass.current!.value }
    clear()
    if (Object.values(value).some((v) => !v.trim() || /[\r\n\0]/.test(v) || v.length > 4096)) {
      action.setError('请重新输入有效账号和密文。')
      return
    }
    void action.run(
      'exchange',
      async (live, signal) => {
        const pending = api.secret(
          { scope: 'login_exchange', project_id: project, role, value },
          signal,
        )
        value.account_input = value.pass_input = ''
        const login = await pending
        if (!live()) return
        const target = await api.loginExchange(
          project,
          { role, login_ref: login.secret_ref, login_exchange: x },
          new Intent(),
          signal,
        )
        if (live()) done(bindLogin(role, x, target.secret_ref))
      },
      () => account.current?.focus(),
    )
  }
  return (
    <Modal title="换取临时凭证" close={cancel} locked={!!action.busy}>
      <form
        autoComplete="off"
        className="stack"
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <p>
          {c.name} · {project} · {c.environment} · {role}
        </p>
        <code>
          {c.base_url} · POST {x.endpoint_path}
        </code>
        <label>
          账号
          <input
            ref={account}
            type="password"
            autoComplete="new-password"
            maxLength={4096}
            autoFocus
            disabled={!!action.busy}
          />
        </label>
        <label>
          密文
          <input
            ref={pass}
            type="password"
            autoComplete="new-password"
            maxLength={4096}
            disabled={!!action.busy}
          />
        </label>
        <small>仅本次会话使用。确认后将向已保存目标发送一次登录请求。</small>
        <Notice>{action.error}</Notice>
        <div className="row">
          <button type="button" disabled={!!action.busy} onClick={cancel}>
            取消
          </button>
          <button disabled={!!action.busy} className="primary">
            {action.busy ? '正在换取…' : '确认换取'}
          </button>
        </div>
      </form>
    </Modal>
  )
}
