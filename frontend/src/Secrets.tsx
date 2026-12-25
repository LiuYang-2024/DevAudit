import { Declaration, ExchangeDialog } from './Exchange.tsx'
import { bindLogin, blockedHeader, canExchange, defaultLogin, loginError } from './exchange.ts'
import type { Config, LoginExchange } from './types.ts'
import { useRef, useState } from 'react'
import { api, ApiError } from './api.ts'
import type { Secret, Auth } from './types.ts'
import { Modal, Notice, useAction } from './ui.tsx'

export type Recovery =
  { scope: 'ai'; ai_profile_id: string } | { scope: 'target'; batch_id: string; roles: string[] }
type Binding =
  | Recovery
  | { scope: 'ai'; ai_profile_id?: never }
  | { scope: 'target'; project_id: string; role: string; secret_ref?: string }
export function SecretDialog({
  binding,
  close,
  done,
  onInvalid,
}: {
  binding: Binding
  close: () => void
  done: (secret: Secret) => void
  onInvalid?: () => void
}) {
  const [index, setIndex] = useState(0)
  const input = useRef<HTMLInputElement>(null)
  const action = useAction()
  const [blocked, block] = useState(false)
  const batch = binding.scope === 'target' && 'batch_id' in binding
  const role =
    binding.scope === 'target' ? (batch ? binding.roles[index] : binding.role) : undefined
  const missing =
    binding.scope === 'target'
      ? !role || !(batch ? binding.batch_id : binding.project_id)
      : 'ai_profile_id' in binding && !binding.ai_profile_id
  function submit() {
    const value = input.current!.value
    input.current!.value = ''
    if (!value.trim()) {
      action.setError('请输入凭证。')
      input.current!.focus()
      return
    }
    action.run(
      'secret',
      async (live) => {
        const result = await api.secret(
          batch
            ? { scope: 'target', batch_id: binding.batch_id, role: binding.roles[index], value }
            : { ...binding, value },
        )
        if (!live()) return
        if (batch && index + 1 < binding.roles.length) {
          setIndex(index + 1)
          input.current?.focus()
        } else done(result)
      },
      (e) => {
        if (batch && e instanceof ApiError && e.problem.code === 'STATE_CONFLICT') {
          block(true)
          onInvalid?.()
        } else input.current?.focus()
      },
    )
  }
  return (
    <Modal
      title={role ? '补填角色凭证 · ' + role : '模型 API Key'}
      close={close}
      locked={!!action.busy}
    >
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <p>
          {batch
            ? '仅更新批次 ' + binding.batch_id + ' 冻结的角色绑定。'
            : '凭证仅用于本机会话，提交后输入将清空。'}
        </p>
        {binding.scope === 'ai' && binding.ai_profile_id && (
          <p>
            模型原绑定 · <code>{binding.ai_profile_id}</code>
          </p>
        )}
        {missing ? (
          <Notice>缺少明确的凭证绑定，请返回核对原操作。</Notice>
        ) : blocked ? (
          <Notice>原绑定已失效，已停止补填。请重建批次。</Notice>
        ) : (
          <>
            <label>
              凭证
              <input
                key={index}
                ref={input}
                type="password"
                autoComplete="new-password"
                autoFocus
                required
                disabled={!!action.busy}
              />
            </label>
            <Notice>{action.error}</Notice>
          </>
        )}
        <div className="row justify-end">
          <button type="button" disabled={!!action.busy} onClick={close}>
            取消
          </button>
          <button type="submit" className="primary" disabled={missing || blocked || !!action.busy}>
            {action.busy ? '提交中…' : batch ? '补填并继续' : '提交凭证'}
          </button>
        </div>
      </form>
    </Modal>
  )
}

export function RoleEditor({
  project,
  config,
  saved,
  change,
}: {
  project?: string
  config: Config
  saved?: Config
  change: (rows: Auth[]) => void
}) {
  const rows = config.auth_profiles ?? []
  const drafts = useRef(new Map<string, LoginExchange>())
  const [editing, setEditing] = useState<number>()
  if (!project) return <p>先保存项目取得标识，再为角色绑定凭证。</p>
  const allowed = canExchange(config, saved)
  return (
    <>
      {rows.map((r, i) => {
        const x = r.login_exchange
        const invalid =
          !r.role.trim() ||
          r.role !== r.role.trim() ||
          r.role.toLowerCase() === 'anonymous' ||
          rows.some((v, j) => i !== j && v.role === r.role)
        const header = r.header_name ?? ''
        const badHeader =
          r.type === 'api_key_header' &&
          (!/^[A-Za-z0-9_-]+$/.test(header) || blockedHeader.test(header))
        const stored =
          !!r.secret_ref &&
          saved?.auth_profiles?.some((v) => v.role === r.role && v.secret_ref === r.secret_ref)
        function update(row: Auth) {
          change(rows.map((v, j) => (i === j ? row : v)))
        }
        function done(row: Auth) {
          update(row)
          setEditing(undefined)
        }
        return (
          <section key={i} className="paper stack">
            <div className="between">
              <label>
                角色
                <input
                  id={'role-' + i}
                  aria-label="角色"
                  placeholder="唯一角色名，不能是 anonymous"
                  value={r.role}
                  onChange={(e) => update({ ...r, role: e.target.value, secret_ref: '' })}
                />
              </label>
              <div className="segments">
                <button
                  aria-pressed={!x}
                  onClick={() => {
                    if (x) {
                      drafts.current.set(r.role, x)
                      update({ role: r.role, type: 'bearer', secret_ref: '' })
                    }
                  }}
                >
                  手工凭证
                </button>
                <button
                  aria-pressed={!!x}
                  onClick={() => {
                    if (!x) update(bindLogin(r.role, drafts.current.get(r.role) ?? defaultLogin))
                  }}
                >
                  声明式换取
                </button>
              </div>
              <button
                onClick={() => {
                  drafts.current.delete(r.role)
                  change(rows.filter((_, j) => i !== j))
                }}
              >
                移除
              </button>
            </div>
            {invalid && <small>请填写唯一非匿名角色名，首尾不能有空格。</small>}
            {x ? (
              <>
                <Declaration x={x} update={(v) => update(bindLogin(r.role, v))} />
                {!allowed && <small>请先保存目标。仅非生产环境的已保存回环目标可换取。</small>}
                <button
                  disabled={!allowed || invalid || !!loginError(x)}
                  onClick={() => setEditing(i)}
                >
                  输入并换取
                </button>
                {editing === i && allowed && (
                  <ExchangeDialog
                    project={project}
                    c={config}
                    role={r.role}
                    x={x}
                    close={() => setEditing(undefined)}
                    done={done}
                  />
                )}
              </>
            ) : (
              <div className="row">
                <select
                  value={r.type}
                  aria-label="认证方式"
                  onChange={(e) =>
                    update({ role: r.role, type: e.target.value as Auth['type'], secret_ref: '' })
                  }
                >
                  <option value="bearer">Bearer</option>
                  <option value="cookie">Cookie</option>
                  <option value="api_key_header">API Key Header</option>
                </select>
                {r.type === 'api_key_header' && (
                  <input
                    aria-label="自定义头名称"
                    placeholder="自定义头名称"
                    value={header}
                    onChange={(e) => update({ ...r, header_name: e.target.value, secret_ref: '' })}
                  />
                )}
                <button disabled={invalid || badHeader} onClick={() => setEditing(i)}>
                  {r.secret_ref ? '更换凭证' : '补填凭证'}
                </button>
                {editing === i && (
                  <SecretDialog
                    binding={{
                      scope: 'target',
                      project_id: project,
                      role: r.role,
                      secret_ref: r.secret_ref || undefined,
                    }}
                    close={() => setEditing(undefined)}
                    done={(s) => done({ ...r, secret_ref: s.secret_ref })}
                  />
                )}
              </div>
            )}
            <small role="status">
              {stored
                ? '*** · 已保存'
                : r.secret_ref
                  ? x
                    ? '已换取 *** · 尚未保存'
                    : '*** · 尚未保存'
                  : x
                    ? '待换取，尚未绑定'
                    : '待补填凭证'}
            </small>
          </section>
        )
      })}
      <button onClick={() => change([...rows, { role: '', type: 'bearer', secret_ref: '' }])}>
        添加角色
      </button>
    </>
  )
}
