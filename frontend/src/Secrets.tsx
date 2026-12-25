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
  rows,
  change,
}: {
  project?: string
  rows: Auth[]
  change: (rows: Auth[]) => void
}) {
  const [role, setRole] = useState('')
  const [type, setType] = useState<Auth['type']>('bearer')
  const [header, setHeader] = useState('')
  const [edit, setEdit] = useState<Omit<Auth, 'secret_ref'> & { secret_ref?: string }>()
  const [masks, setMasks] = useState<Record<string, string>>({})
  if (!project) return <p>先保存项目取得标识，再为角色绑定凭证。</p>
  const invalid =
    !role.trim() ||
    role.trim() === 'anonymous' ||
    rows.some((row) => row.role === role.trim()) ||
    (type === 'api_key_header' &&
      (!/^[A-Za-z0-9_-]+$/.test(header) ||
        /^(host|connection|transfer-encoding|content-length|upgrade|te|trailer|proxy-authorization)$/i.test(
          header,
        )))
  return (
    <>
      {rows.map((row) => (
        <div className="between" key={row.role}>
          <span>
            {row.role} · {row.type} {row.header_name} · {masks[row.role] ?? '已引用'}
          </span>
          <div className="row">
            <button onClick={() => setEdit(row)}>更换凭证</button>
            <button onClick={() => change(rows.filter((r) => r !== row))}>移除</button>
          </div>
        </div>
      ))}
      <div className="row">
        <input
          className="grow"
          aria-label="角色"
          placeholder="唯一角色名，不能是 anonymous"
          value={role}
          onChange={(e) => setRole(e.target.value)}
        />
        <select
          value={type}
          aria-label="认证方式"
          onChange={(e) => setType(e.target.value as Auth['type'])}
        >
          <option value="bearer">Bearer</option>
          <option value="cookie">Cookie</option>
          <option value="api_key_header">API Key Header</option>
        </select>
        {type === 'api_key_header' && (
          <input
            aria-label="自定义头名称"
            placeholder="自定义头名称"
            value={header}
            onChange={(e) => setHeader(e.target.value)}
          />
        )}
        <button
          disabled={invalid}
          onClick={() =>
            setEdit({
              role: role.trim(),
              type,
              ...(type === 'api_key_header' ? { header_name: header } : {}),
            })
          }
        >
          补填凭证
        </button>
      </div>
      {edit && (
        <SecretDialog
          binding={{
            scope: 'target',
            project_id: project,
            role: edit.role,
            secret_ref: edit.secret_ref,
          }}
          close={() => setEdit(undefined)}
          done={(secret) => {
            const row = { ...edit, secret_ref: secret.secret_ref }
            change(
              edit.secret_ref ? rows.map((r) => (r.role === edit.role ? row : r)) : [...rows, row],
            )
            setMasks({ ...masks, [edit.role]: secret.secret_mask })
            setEdit(undefined)
            setRole('')
            setHeader('')
          }}
        />
      )}
    </>
  )
}
