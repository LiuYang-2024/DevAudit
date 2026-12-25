import type { Auth, Config, LoginExchange, BlackboxPolicy } from './types.ts'
import { loopback } from './domain.ts'
export const defaultLogin: LoginExchange = {
  endpoint_path: '/login',
  method: 'POST',
  content_type: 'json',
  body_template: { account_field: 'username', pass_field: 'password' },
  extract_from: 'json_path',
  extract_key: 'data.token',
  inject_as: 'bearer',
}
export function sameTarget(c: Config, saved?: Config) {
  return (
    saved?.base_url === c.base_url &&
    saved?.mode === c.mode &&
    (saved.environment ?? 'local') === (c.environment ?? 'local')
  )
}
export function canExchange(c: Config, saved?: Config) {
  if (
    !sameTarget(c, saved) ||
    c.environment === 'prod' ||
    c.mode === 'static_only' ||
    !loopback(c.base_url)
  )
    return false
  return typeof location === 'undefined' || new URL(c.base_url!).origin !== location.origin
}
export function invalidateTarget(previous: Config, next: Config) {
  if (sameTarget(next, previous) || !next.auth_profiles) return next
  return {
    ...next,
    auth_profiles: next.auth_profiles.map((r) => (r.login_exchange ? { ...r, secret_ref: '' } : r)),
  }
}
export function bindLogin(role: string, x: LoginExchange, secret_ref = ''): Auth {
  const { inject_name, ...rest } = x
  return {
    role,
    secret_ref,
    type: x.inject_as === 'header' ? 'api_key_header' : x.inject_as,
    ...(x.inject_as === 'header' ? { header_name: inject_name } : {}),
    login_exchange: x.inject_as === 'bearer' ? rest : x,
  }
}
const identifier = /^[A-Za-z_][A-Za-z0-9_-]{0,63}$/
export const blockedHeader =
  /^(host|connection|transfer-encoding|content-length|upgrade|te|trailer|proxy-authorization)$/i
export function loginError(x: LoginExchange) {
  const { account_field: a, pass_field: p } = x.body_template
  if (!/^\/[A-Za-z0-9_/-]{0,255}$/.test(x.endpoint_path) || x.endpoint_path.includes('//'))
    return '请输入单斜杠开头的同源路径，仅允许英文字母、数字、下划线、短横和路径分隔符。'
  if (!identifier.test(a) || !identifier.test(p) || a === p)
    return '账号与密文字段须为两个不同的有效标识符。'
  const parts = x.extract_from === 'json_path' ? x.extract_key.split('.') : [x.extract_key]
  if (
    parts.length > 8 ||
    !parts.every((k) => identifier.test(k)) ||
    (x.extract_from === 'header' && /^(set-cookie|cookie|location)$/i.test(x.extract_key))
  )
    return '请核对提取名称或 JSON 路径（最多 8 层）。'
  if (
    x.inject_as !== 'bearer' &&
    (!identifier.test(x.inject_name ?? '') ||
      (x.inject_as === 'header' && blockedHeader.test(x.inject_name!)))
  )
    return '请填写允许的注入名称。'
  return ''
}
export const limits = {
  rate_limit_rps: ['每角色请求/秒（可空）', 1, 20],
  readonly_max_retries: ['只读重试', 0, 2],
  max_response_bytes: ['响应字节', 1024, 2000000],
  timeout_sec: ['超时（秒）', 1, 10],
} as const
export const policyKeys = Object.keys(limits) as (keyof BlackboxPolicy)[]
export const policyDefaults = {
  readonly_max_retries: 0,
  max_response_bytes: 2000000,
  timeout_sec: 10,
}
export function policyIssues(c: Config) {
  if (c.mode !== 'blackbox' || !c.blackbox_policy) return []
  const policy = c.blackbox_policy
  return policyKeys.flatMap((field) => {
    const [label, min, max] = limits[field],
      v = policy[field]
    return v !== undefined && (!Number.isInteger(v) || v < min || v > max)
      ? [{ field, step: 1, message: label + '须为 ' + min + ' 至 ' + max + ' 的整数' }]
      : []
  })
}
