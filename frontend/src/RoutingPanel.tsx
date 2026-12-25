import { useEffect, useState } from 'react'
import { api, ApiError } from './api.ts'
import { Notice, Skeleton, focusField, settings, useAction, useLoad } from './ui.tsx'
import type { Profile, Routes } from './types.ts'
import { nodes, emptyRoutes, routeCompatible } from './routing.ts'

export function RoutingPanel({
  project,
  profiles,
  restricted,
  locked,
}: {
  project: string
  profiles: Profile[]
  restricted: boolean
  locked: boolean
}) {
  const detail = useLoad((s) => api.project(project, s))
  const [draft, setDraft] = useState<Routes>()
  const [notice, setNotice] = useState('')
  const action = useAction()
  const saved = detail.data?.routing
  useEffect(() => {
    setDraft(undefined)
  }, [detail.data])
  if (detail.loading) return <Skeleton />
  if (!detail.data || detail.error)
    return (
      <Notice>
        {detail.error} <button onClick={detail.refresh}>重新读取项目路由</button>
      </Notice>
    )
  const config = detail.data.config
  const offline = restricted || !!config.strict_offline
  const off = !config.ai_provider_mode || config.ai_provider_mode === 'disabled'
  const routes = draft ?? saved?.routes ?? emptyRoutes
  const get = (id?: string | null) => profiles.find((m) => m.id === id)
  const blocked = nodes.find(
    (n) => routes[n] && (!get(routes[n]) || !routeCompatible(n, get(routes[n])!, offline)),
  )
  const dirty = nodes.some((n) => routes[n] !== (saved?.routes[n] ?? null))
  function save() {
    if (blocked || !dirty || locked || action.busy) return
    action.run(
      'save',
      async (live) => {
        const next = await api.saveRouting({
          project_id: project,
          expected_revision: saved?.revision ?? 0,
          routes,
        })
        if (!live()) return
        setNotice('路由已保存至 r' + next.revision + '，仅影响后续批次。')
        setDraft(undefined)
        detail.refresh()
      },
      (e) => {
        if (e instanceof ApiError && e.status === 400) {
          focusField('route-' + (nodes.find((n) => e.message.includes(n)) ?? nodes[0]))
          return
        }
        setDraft(undefined)
        setNotice('已停止提交。请核对重新读取的当前版本，按需重新选择。')
        detail.refresh()
      },
    )
  }
  return (
    <>
      <div className="between">
        <p>
          已保存 r{saved?.revision ?? 0} ·{' '}
          {off ? '项目总开关已关闭' : '项目默认 ' + config.ai_profile_id} ·{' '}
          {offline ? '严格离线' : '按项目策略'} · 仅影响新批次
        </p>
        <a className="btn" href={settings(project)}>
          项目设置
        </a>
      </div>
      {!profiles.length && (
        <Notice tone="missing">暂无候选。请先新增配置，纯规则配置可用于关闭单个节点。</Notice>
      )}
      <div className="tablewrap">
        <table>
          <thead>
            <tr>
              <th>节点</th>
              <th>绑定配置</th>
              <th>已保存生效来源</th>
              <th>本期可执行</th>
            </tr>
          </thead>
          <tbody>
            {nodes.map((n) => {
              const id = saved?.effective[n]
              const explicit = saved?.routes[n]
              const explicitProfile = explicit ? get(explicit) : undefined
              const cvEnabled = !!config.cross_verify_config?.enabled
              return (
                <tr key={n}>
                  <td>
                    <div className="row">
                      <code>{n}</code>
                      {n === 'cross_verify' && (
                        <span className={'badge ' + (cvEnabled ? 'pass' : 'review')}>M3 生效</span>
                      )}
                    </div>
                    {n === 'cross_verify' && !cvEnabled && (
                      <small>项目未开启交叉验证（步骤 3 可启用）</small>
                    )}
                  </td>
                  <td>
                    <select
                      id={'route-' + n}
                      aria-label={n}
                      value={routes[n] ?? ''}
                      disabled={locked || !!action.busy}
                      onChange={(e) => {
                        setDraft({ ...routes, [n]: e.target.value || null })
                        setNotice('')
                        action.setError('')
                      }}
                    >
                      <option value="">继承默认</option>
                      {routes[n] && !get(routes[n]) && (
                        <option disabled value={routes[n]!}>
                          不可用 · {routes[n]}
                        </option>
                      )}
                      {profiles.map((m) => {
                        const ok = routeCompatible(n, m, offline)
                        return (
                          <option key={m.id} value={m.id} disabled={!ok}>
                            {m.label} ·{' '}
                            {m.provider_mode === 'disabled' ? '关闭节点' : m.provider_mode}{' '}
                            {!ok &&
                              (n === 'embedding' &&
                              (m.provider_mode === 'local_cli_agent' ||
                                m.provider_mode === 'http_mcp_agent')
                                ? '· embedding 仅支持 BYOM/关闭'
                                : '· 离线不可用')}
                          </option>
                        )
                      })}
                    </select>
                  </td>
                  <td>
                    {off && !(n === 'embedding' && config.retrieval_config?.code_rag_enabled && id)
                      ? '项目已关闭'
                      : !saved
                        ? '尚无快照'
                        : explicitProfile?.provider_mode === 'disabled'
                          ? '显式跳过（disabled）· ' + explicitProfile.label
                          : id
                            ? (explicit ? '显式' : '继承') +
                              ' · ' +
                              (get(id)?.label ?? id) +
                              ' (' +
                              id +
                              ')'
                            : '未启用'}
                  </td>
                  <td>
                    {(!off || (n === 'embedding' && !!config.retrieval_config?.code_rag_enabled)) &&
                    saved?.active_nodes.includes(n)
                      ? '是'
                      : '否'}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {blocked && <Notice>{blocked} 绑定不可用，请选择兼容配置或继承默认。</Notice>}
      <Notice>{action.error}</Notice>
      <Notice tone="review">{notice}</Notice>
      <div className="row justify-end">
        {dirty && <small>未保存</small>}
        <button
          disabled={!!action.busy || locked}
          onClick={() => {
            setDraft(undefined)
            detail.refresh()
          }}
        >
          重读路由
        </button>
        <button
          className="primary"
          onClick={save}
          disabled={!!blocked || !dirty || locked || !!action.busy}
        >
          {action.busy ? '保存中…' : '保存路由'}
        </button>
      </div>
    </>
  )
}
