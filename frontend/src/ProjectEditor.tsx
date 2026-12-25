import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { api, ApiError, authSignal, collect, explain, Intent } from './api.ts'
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
  RetrievalConfig,
  E2EConfig,
  E2ELoginFlow,
  E2ERoute,
  CrossVerifyConfig,
  Routing,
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
  normalizeRetrieval,
  normalizeE2E,
  normalizeCrossVerify,
  defaultE2ELoginFlow,
  supportsCodeRag,
  supportsLinter,
  supportsE2E,
  supportsCrossVerify,
  type Issue,
  type SampleRow,
} from './domain.ts'
import {
  crossVerifyConflict,
  crossVerifyRoutePreview,
  embeddingConflict,
  fallbackCrossVerifyRoutes,
  fallbackEmbeddingRoutes,
  retrievalModePreview,
  type EmbeddingConflict,
} from './routing.ts'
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

import { ManageRules } from './MemoryRules.tsx'
import { invalidateTarget, policyIssues, sameTarget } from './exchange.ts'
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
  projectId,
  routing,
  embConflict,
  cvConflict,
  onFallbackEmbedding,
  onFallbackCrossVerify,
  routingNotice,
  busy,
}: {
  c: Config
  change: Change
  profiles: Profile[]
  open: () => void
  projectId?: string
  routing?: Routing
  embConflict: EmbeddingConflict | null
  cvConflict: EmbeddingConflict | null
  onFallbackEmbedding: () => void
  onFallbackCrossVerify: () => void
  routingNotice: string
  busy: boolean
}) {
  const overrides = c.blocking_policy?.blocking_category_overrides ?? {}
  const threshold = c.blocking_policy?.blocking_min_severity ?? 'High'
  const rc = normalizeRetrieval(c.retrieval_config)
  const canCodeRag = supportsCodeRag(c)
  const modePreview = retrievalModePreview(c, routing, profiles)
  const canLinter = supportsLinter(c)
  const canE2E = supportsE2E(c)
  const canCrossVerify = supportsCrossVerify(c)
  const e2e = normalizeE2E(c.e2e_config)
  const cv = normalizeCrossVerify(c.cross_verify_config)
  const cvRouteText = crossVerifyRoutePreview(c, routing, profiles)
  const isProd = c.environment === 'prod'
  function updateRetrieval(patch: Partial<RetrievalConfig>) {
    change({
      retrieval_config: {
        ...rc,
        ...patch,
      },
    })
  }
  function updateE2E(patch: Partial<E2EConfig>) {
    change({
      e2e_config: {
        ...e2e,
        timeout_sec: c.e2e_config?.timeout_sec ?? e2e.timeout_sec,
        ...patch,
      },
    })
  }
  function updateRoute(i: number, patch: Partial<E2ERoute>) {
    updateE2E({
      routes: e2e.routes.map((r, j) => (j === i ? { ...r, ...patch } : r)),
    })
  }
  function updateLoginFlow(patch: Partial<E2ELoginFlow>) {
    const base = e2e.login_flow ?? defaultE2ELoginFlow
    updateE2E({ login_flow: { ...base, ...patch } })
  }
  function updateCrossVerify(patch: Partial<CrossVerifyConfig>) {
    change({
      cross_verify_config: {
        ...cv,
        max_candidates: c.cross_verify_config?.max_candidates ?? cv.max_candidates,
        ...patch,
      },
    })
  }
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
      <section className="stack" aria-label="知识检索与图谱（M2）">
        <div>
          <h3>知识检索与图谱（M2 · 默认关闭，仅影响新批次）</h3>
          <p>按需开启代码语义分块检索或跨层关系图谱，默认关闭以保持既有项目行为零变化。</p>
        </div>
        <label className="check">
          <input
            type="checkbox"
            id="code_rag_enabled"
            disabled={!canCodeRag}
            checked={canCodeRag && rc.code_rag_enabled}
            onChange={(e) => updateRetrieval({ code_rag_enabled: e.target.checked })}
          />
          启用 Code RAG（AST 语义分块 + 需求↔代码检索）
        </label>
        {!canCodeRag && <small>黑盒或无源码目录不支持代码分块，可独立启用轻量 GraphRAG。</small>}
        <label>
          Top-K 召回上限（1–20，开启 Code RAG 时可编辑）
          <input
            id="top_k"
            type="number"
            min={1}
            max={20}
            step={1}
            disabled={!canCodeRag || !rc.code_rag_enabled}
            value={c.retrieval_config?.top_k ?? rc.top_k}
            onChange={(e) => {
              const raw = e.target.value
              updateRetrieval({ top_k: raw === '' ? 5 : Number(raw) })
            }}
          />
        </label>
        <label className="check">
          <input
            type="checkbox"
            id="graph_rag_enabled"
            checked={rc.graph_rag_enabled}
            onChange={(e) => updateRetrieval({ graph_rag_enabled: e.target.checked })}
          />
          启用轻量 GraphRAG（SQLite + NetworkX 跨层关系图谱与断链定位）
        </label>
        <p>
          当前生效检索模式：<strong>{modePreview.modeText}</strong>
        </p>
        {modePreview.externalNotice && <Notice tone="review">{modePreview.externalNotice}</Notice>}
        {embConflict && (
          <Notice tone="fail">
            <div className="stack">
              <div>
                严格离线已启用，但 <code>embedding</code> 节点当前绑定外部模型（
                {embConflict.label}）。请先回退为纯本地词法检索或改绑声明无云转发的本机回环模型。
              </div>
              <div className="row">
                <button
                  id="embedding-fallback"
                  disabled={busy || !projectId || !routing}
                  onClick={onFallbackEmbedding}
                >
                  回退纯本地词法检索
                </button>
                {projectId && (
                  <a className="btn" href={'#/models/' + projectId}>
                    前往配置节点路由 →
                  </a>
                )}
              </div>
            </div>
          </Notice>
        )}
        <Notice tone="pass">{routingNotice}</Notice>
      </section>
      <hr />
      <section className="stack" aria-label="架构分层、前端 E2E 与多 Agent 复核（M3）">
        <div>
          <h3>架构分层、前端 E2E 与多 Agent 复核（M3 · 默认全关，仅影响新批次）</h3>
          <p>按需开启目标分层静态检查、Playwright 前端页面 E2E 与多 Agent 独立交叉复核。</p>
        </div>
        <label className="check">
          <input
            type="checkbox"
            id="linter_enabled"
            disabled={!canLinter}
            checked={canLinter && !!c.linter_enabled}
            onChange={(e) => change({ linter_enabled: e.target.checked })}
          />
          启用目标项目分层检查（AC-12 · 纯静态 AST，零目标代码执行）
        </label>
        <small>
          {canLinter
            ? '需在步骤 2 指定 .importlinter；与 DevAudit 自身门禁独立。'
            : '黑盒或无源码目录不支持目标项目分层检查，请补充源码目录。'}
        </small>
        <label className="check">
          <input
            type="checkbox"
            id="e2e_enabled"
            disabled={!canE2E}
            checked={canE2E && e2e.enabled}
            onChange={(e) => updateE2E({ enabled: e.target.checked })}
          />
          启用 Playwright 前端页面 E2E 探测（AC-22 · 可选依赖组）
        </label>
        {!canE2E && <small>纯静态模式不支持 Playwright 前端 E2E 探测。</small>}
        {canE2E && e2e.enabled && (
          <div className="paper stack">
            <div className="between">
              <label className="check">
                <input
                  type="checkbox"
                  id="e2e_capture_screenshots"
                  checked={e2e.capture_screenshots}
                  onChange={(e) => updateE2E({ capture_screenshots: e.target.checked })}
                />
                捕获脱敏视口截图（自动遮罩密码框）
              </label>
              <label>
                超时（秒，5–60）
                <input
                  id="e2e_timeout_sec"
                  type="number"
                  min={5}
                  max={60}
                  step={1}
                  value={c.e2e_config?.timeout_sec ?? e2e.timeout_sec}
                  onChange={(e) => {
                    const raw = e.target.value
                    updateE2E({ timeout_sec: raw === '' ? 15 : Number(raw) })
                  }}
                />
              </label>
            </div>
            <div className="between">
              <strong>核心只读路由（最多 8 条）</strong>
              <button
                type="button"
                id="e2e_add_route"
                disabled={e2e.routes.length >= 8}
                onClick={() =>
                  updateE2E({
                    routes: [
                      ...e2e.routes,
                      {
                        path: '/',
                        label: '',
                        requires_auth: false,
                        role: 'anonymous',
                        expected_text: '',
                      },
                    ],
                  })
                }
              >
                ＋ 添加路由
              </button>
            </div>
            {!e2e.routes.length ? (
              <small id="e2e_routes">点击添加核心只读路由（例如 /ui/login、/ui/reports）。</small>
            ) : (
              <div className="stack" id="e2e_routes">
                {e2e.routes.map((r, i) => (
                  <div key={i} className="sample">
                    <input
                      id={'e2e_route_' + i}
                      aria-label={'第 ' + (i + 1) + ' 条路由路径'}
                      placeholder="/ui/reports"
                      value={r.path}
                      onChange={(e) => updateRoute(i, { path: e.target.value })}
                    />
                    <input
                      aria-label={'第 ' + (i + 1) + ' 条路由标签'}
                      placeholder="报表列表"
                      value={r.label ?? ''}
                      onChange={(e) => updateRoute(i, { label: e.target.value })}
                    />
                    <input
                      aria-label={'第 ' + (i + 1) + ' 条路由角色'}
                      placeholder="anonymous / normal_user"
                      value={r.role ?? 'anonymous'}
                      onChange={(e) => {
                        const roleVal = e.target.value
                        updateRoute(i, {
                          role: roleVal,
                          requires_auth: !!roleVal.trim() && roleVal.trim() !== 'anonymous',
                        })
                      }}
                    />
                    <input
                      aria-label={'第 ' + (i + 1) + ' 条路由预期文本'}
                      placeholder="预期可见文本"
                      value={r.expected_text ?? ''}
                      onChange={(e) => updateRoute(i, { expected_text: e.target.value })}
                    />
                    <button
                      type="button"
                      aria-label={'移除第 ' + (i + 1) + ' 条路由'}
                      onClick={() => updateE2E({ routes: e2e.routes.filter((_, j) => j !== i) })}
                    >
                      移除
                    </button>
                  </div>
                ))}
              </div>
            )}
            <label className="check">
              <input
                type="checkbox"
                id="e2e_login_enabled"
                disabled={isProd}
                checked={!isProd && !!e2e.login_flow}
                onChange={(e) =>
                  updateE2E({ login_flow: e.target.checked ? { ...defaultE2ELoginFlow } : null })
                }
              />
              包含受控登录主流程验证（prod 环境自动禁用 · 凭证仅读会话内存）
            </label>
            {isProd && <small>生产环境自动禁用受控登录表单提交。</small>}
            {!isProd && e2e.login_flow && (
              <div className="fields">
                <label>
                  登录路径 *
                  <input
                    id="e2e_login_path"
                    placeholder="/ui/login"
                    value={e2e.login_flow.login_path}
                    onChange={(e) => updateLoginFlow({ login_path: e.target.value })}
                  />
                </label>
                <label>
                  展示账号（脱敏标识）
                  <input
                    id="e2e_account_label"
                    placeholder="demo_normal"
                    value={e2e.login_flow.account_label ?? ''}
                    onChange={(e) => updateLoginFlow({ account_label: e.target.value })}
                  />
                </label>
                <label>
                  登录角色 *
                  <input
                    id="e2e_login_role"
                    placeholder="normal_user"
                    value={e2e.login_flow.role}
                    onChange={(e) => updateLoginFlow({ role: e.target.value })}
                  />
                </label>
                <label>
                  账号框选择器 *
                  <input
                    id="e2e_username_selector"
                    placeholder="#login-user"
                    value={e2e.login_flow.username_selector}
                    onChange={(e) => updateLoginFlow({ username_selector: e.target.value })}
                  />
                </label>
                <label>
                  密文框选择器 *
                  <input
                    id="e2e_pass_field_selector"
                    placeholder="#login-pass"
                    value={e2e.login_flow.pass_field_selector}
                    onChange={(e) => updateLoginFlow({ pass_field_selector: e.target.value })}
                  />
                </label>
                <label>
                  提交按钮选择器 *
                  <input
                    id="e2e_submit_selector"
                    placeholder="#login-submit"
                    value={e2e.login_flow.submit_selector}
                    onChange={(e) => updateLoginFlow({ submit_selector: e.target.value })}
                  />
                </label>
                <label>
                  登录成功前缀
                  <input
                    id="e2e_success_path_prefix"
                    placeholder="/ui/reports"
                    value={e2e.login_flow.success_path_prefix ?? ''}
                    onChange={(e) => updateLoginFlow({ success_path_prefix: e.target.value })}
                  />
                </label>
              </div>
            )}
          </div>
        )}
        <label className="check">
          <input
            type="checkbox"
            id="cross_verify_enabled"
            disabled={!canCrossVerify}
            checked={canCrossVerify && cv.enabled}
            onChange={(e) => updateCrossVerify({ enabled: e.target.checked })}
          />
          启用多 Agent 交叉验证（AC-18 · 独立盲审复核，严禁输出终裁）
        </label>
        {!canCrossVerify && (
          <small>当前模型为纯规则（disabled），请先选择模型后再启用多 Agent 交叉验证。</small>
        )}
        <div className="fields">
          <label className="check">
            <input
              type="checkbox"
              id="cross_verify_independent_prompt"
              disabled={!canCrossVerify || !cv.enabled}
              checked={cv.independent_prompt}
              onChange={(e) => updateCrossVerify({ independent_prompt: e.target.checked })}
            />
            使用独立反证复核提示词
          </label>
          <label>
            候选上限（1–32）
            <input
              id="cross_verify_max_candidates"
              type="number"
              min={1}
              max={32}
              step={1}
              disabled={!canCrossVerify || !cv.enabled}
              value={c.cross_verify_config?.max_candidates ?? cv.max_candidates}
              onChange={(e) => {
                const raw = e.target.value
                updateCrossVerify({ max_candidates: raw === '' ? 16 : Number(raw) })
              }}
            />
          </label>
        </div>
        <div className="between">
          <small>
            当前 <code>cross_verify</code> 路由：<strong>{cvRouteText}</strong>
          </small>
          {projectId && (
            <a className="btn" href={'#/models/' + projectId}>
              配置节点路由 →
            </a>
          )}
        </div>
        <small>复核包提前冻结进 D2 隐私清单；未获单批授权外部出站为 0。</small>
        {cvConflict && (
          <Notice tone="fail">
            <div className="stack">
              <div>
                严格离线已启用，但 <code>cross_verify</code> 节点当前绑定外部模型（
                {cvConflict.label}）。请先回退继承本机主模型或前往修改节点路由。
              </div>
              <div className="row">
                <button
                  type="button"
                  id="cross-verify-fallback"
                  disabled={busy || !projectId || !routing}
                  onClick={onFallbackCrossVerify}
                >
                  回退继承本机主模型
                </button>
                {projectId && (
                  <a className="btn" href={'#/models/' + projectId}>
                    前往配置节点路由 →
                  </a>
                )}
              </div>
            </div>
          </Notice>
        )}
      </section>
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

function subscribeAuth(handler: () => void) {
  authSignal.addEventListener('abort', handler)
  return () => {
    authSignal.removeEventListener('abort', handler)
  }
}

export function ProjectEditor({ id, dirty }: { id?: string; dirty?: { current: boolean } }) {
  const detail = useLoad(async (signal) => {
    if (!id) return null
    const project = await api.project(id, signal)
    if (project.project_id !== id)
      throw new ApiError(404, { code: 'NOT_FOUND', message: '项目不可用' })
    return project
  }, id ?? '')
  const profiles = useLoad((signal) => collect(api.profiles, signal))
  const stopped = useSyncExternalStore(subscribeAuth, () => authSignal.aborted)
  const [c, setConfig] = useState<Config>(() => draft())
  const [rows, setRows] = useState<SampleRow[]>([])
  const [step, setStep] = useState(0)
  const [manage, setManage] = useState(false)
  const [reconcile, setReconcile] = useState(false)
  const [saved, setSaved] = useState(false)
  const [routingOverride, setRoutingOverride] = useState<Routing>()
  const [routingNotice, setRoutingNotice] = useState('')
  const [contract, setContract] = useState<ContractProbe>()
  const [runtime, setRuntime] = useState<RuntimeProbe>()
  const intent = useRef(new Intent())
  const currentId = useRef(id)
  currentId.current = id
  const action = useAction()
  const preserve = useRef<Config | undefined>(undefined)
  const [conflicting, setConflicting] = useState<string[]>([])
  const unbound = useRef<AuthDraft[]>([])
  type AuthDraft = { index: number; row: NonNullable<Config['auth_profiles']>[number] }
  const original = detail.data?.config
  const routing = routingOverride ?? detail.data?.routing
  useEffect(() => {
    setRoutingOverride(undefined)
    setRoutingNotice('')
    if (!id) {
      setConfig(draft())
      setRows([])
    }
  }, [id])
  useEffect(() => {
    if (original) {
      const latest = draft(original)
      const base = preserve.current
      preserve.current = undefined
      if (base) {
        const merged = { ...latest }
        const changed: string[] = []
        for (const key of Object.keys({ ...base, ...c }) as (keyof Config)[]) {
          const old = JSON.stringify(base[key]),
            local = JSON.stringify(c[key]),
            remote = JSON.stringify(latest[key])
          if (local === old) continue
          Object.assign(merged, { [key]: c[key] })
          if (remote !== old && local !== remote) changed.push(key)
        }
        if (
          JSON.stringify(rows) !== JSON.stringify(samples(base)) &&
          JSON.stringify(samples(base)) !== JSON.stringify(samples(latest)) &&
          JSON.stringify(rows) !== JSON.stringify(samples(latest))
        )
          changed.push('sample_vars')
        setConflicting(changed)
        setConfig(invalidateTarget(c, merged))
        if (JSON.stringify(rows) === JSON.stringify(samples(base))) setRows(samples(latest))
      } else {
        if (unbound.current.length) {
          latest.auth_profiles = [...(latest.auth_profiles ?? [])]
          for (const { index, row } of unbound.current) latest.auth_profiles.splice(index, 0, row)
          unbound.current = []
        }
        setConfig(latest)
        setRows(samples(original))
      }
      setRoutingOverride(undefined)
    }
  }, [original])
  useEffect(() => {
    if (stopped) {
      setManage(false)
      setRoutingOverride(undefined)
      setRoutingNotice('')
      setConfig((current) => {
        if (!current.auth_profiles?.length && !current.e2e_config?.login_flow) return current
        return {
          ...current,
          auth_profiles: [],
          ...(current.e2e_config
            ? { e2e_config: { ...current.e2e_config, login_flow: null } }
            : {}),
        }
      })
    }
  }, [stopped])
  const models = profiles.data ?? []
  const missingModel =
    c.ai_profile_id &&
    profiles.data &&
    !models.some((m) => m.id === c.ai_profile_id && m.provider_mode === c.ai_provider_mode)

  const selected = models.find((m) => m.id === c.ai_profile_id)
  const embConflict = embeddingConflict(c, routing, models)
  const cvConflict = crossVerifyConflict(c, routing, models)
  const routingConflict = embConflict || cvConflict
  const blocked = conflicts(c, selected)
  const issues = [...validate(c, rows, models), ...policyIssues(c)]
  const pending = (c.auth_profiles ?? []).flatMap((row, index) =>
    row.secret_ref ? [] : [{ index, row }],
  )
  const savingTarget = !!id && !!original && !sameTarget(c, original)
  if (c.mode !== 'static_only' && !savingTarget && pending.length)
    issues.push({
      step: 1,
      field: 'role-' + pending[0].index,
      message: '请为角色补填或重新换取凭证，或移除未绑定角色。',
    })
  const body = serialize(c, rows)
  if (body.exclude_globs) body.exclude_globs = body.exclude_globs.filter((s) => s.trim())
  const unchanged =
    !!original && JSON.stringify(body) === JSON.stringify(serialize(draft(original)))
  useEffect(() => {
    if (!dirty || detail.loading || detail.error) return
    dirty.current = id
      ? !unchanged
      : JSON.stringify(c) !== JSON.stringify(draft()) || rows.length > 0
  }, [dirty, id, unchanged, c, rows, detail.loading, detail.error])
  const preview = capabilities(
    c,
    !!runtime?.reachable && !!runtime.build_ref,
    !!(
      rows.some((r) => r.name && r.value) || c.scoped_samples?.some((r) => r.param_name && r.value)
    ),
  )
  const busy = !!action.busy || profiles.loading || detail.loading || stopped
  const canProbe =
    !!id &&
    unchanged &&
    !blocked.length &&
    !routingConflict &&
    !profiles.error &&
    !busy &&
    !missingModel
  function change(patch: Partial<Config>) {
    if ('openapi_ref' in patch || 'base_url' in patch || 'mode' in patch) {
      setContract(undefined)
      setRuntime(undefined)
    }
    setConfig((current) => {
      const next = { ...current, ...patch }
      if (!supportsCodeRag(next) && next.retrieval_config?.code_rag_enabled) {
        next.retrieval_config = { ...next.retrieval_config, code_rag_enabled: false }
      }
      if (!supportsLinter(next) && next.linter_enabled) {
        next.linter_enabled = false
      }
      if (!supportsE2E(next) && next.e2e_config?.enabled) {
        next.e2e_config = { ...next.e2e_config, enabled: false }
      }
      if (next.environment === 'prod' && next.e2e_config?.login_flow) {
        next.e2e_config = { ...next.e2e_config, login_flow: null }
      }
      if (!supportsCrossVerify(next) && next.cross_verify_config?.enabled) {
        next.cross_verify_config = { ...next.cross_verify_config, enabled: false }
      }
      return invalidateTarget(current, next)
    })
    setSaved(false)
    setRoutingNotice('')
    action.setError('')
  }
  function fallbackRoute(node: 'embedding' | 'cross_verify') {
    if (!id || !routing || busy) return
    const projectId = id
    const currentRouting = routing
    setRoutingNotice('')
    action.run('fallback', async (live, signal) => {
      try {
        const nextRouting = await api.saveRouting({
          project_id: projectId,
          expected_revision: currentRouting.revision,
          routes:
            node === 'embedding'
              ? fallbackEmbeddingRoutes(currentRouting)
              : fallbackCrossVerifyRoutes(currentRouting),
        })
        if (!live() || authSignal.aborted || currentId.current !== projectId) return
        setRoutingOverride(nextRouting)
        setRoutingNotice(
          node === 'embedding'
            ? '已解除外部 embedding 绑定，检索模式已回退为纯本地词法/AST 检索。'
            : '已解除外部 cross_verify 绑定，交叉复核路由已回退继承主模型。',
        )
      } catch (e) {
        if (!(e instanceof ApiError) || e.status !== 409) throw e
        if (!live() || authSignal.aborted || currentId.current !== projectId) return
        try {
          const latest = await api.project(projectId, signal)
          if (!live() || authSignal.aborted || currentId.current !== projectId) return
          if (latest.routing) setRoutingOverride(latest.routing)
          action.setError(
            '节点路由版本已变化（409 STATE_CONFLICT），已重读最新路由，请核对后再确认。',
          )
        } catch (refreshErr) {
          if (!live() || authSignal.aborted || currentId.current !== projectId) return
          if (
            refreshErr instanceof ApiError &&
            (refreshErr.status === 401 || refreshErr.status === 403)
          ) {
            throw refreshErr
          }
          action.setError(
            '节点路由版本已变化（409 STATE_CONFLICT），但重读最新路由失败：' + explain(refreshErr),
          )
        }
      }
    })
  }
  function locate(issue: Issue) {
    setStep(issue.step)
    focusField(issue.field)
  }
  function fix() {
    const fixed = applyCorrections(c, blocked)
    setConfig(invalidateTarget(c, fixed))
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
      'linter_config_path',
      'requirements_path',
      'contract_rules_path',
      'arch_doc_path',
      'test_records_path',
      'openapi_ref',
      'base_url',
      'frontend_url',
      'ai_profile_id',
      'code_rag_enabled',
      'graph_rag_enabled',
      'top_k',
      'linter_enabled',
      'e2e_config',
      'cross_verify_config',
      'cross_verify',
      'embedding',
    ].find((f) => text.includes(f))
    if (field)
      locate({
        step: [
          'ai_profile_id',
          'code_rag_enabled',
          'graph_rag_enabled',
          'top_k',
          'linter_enabled',
          'e2e_config',
          'cross_verify_config',
          'cross_verify',
          'embedding',
        ].includes(field)
          ? 2
          : field === 'name' || field === 'version_ref'
            ? 0
            : 1,
        field:
          field === 'embedding'
            ? 'embedding-fallback'
            : field === 'cross_verify'
              ? 'cross-verify-fallback'
              : field === 'e2e_config'
                ? 'e2e_enabled'
                : field === 'cross_verify_config'
                  ? 'cross_verify_enabled'
                  : field,
        message: text,
      })
    else if (e.problem.code === 'STRICT_OFFLINE_CONFLICT' && embConflict)
      locate({ step: 2, field: 'embedding-fallback', message: text })
    else if (e.problem.code === 'STRICT_OFFLINE_CONFLICT' && cvConflict)
      locate({ step: 2, field: 'cross-verify-fallback', message: text })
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
          c.linter_config_path !== original?.linter_config_path
            ? 'linter_config_path'
            : c.frontend_url !== original?.frontend_url
              ? 'frontend_url'
              : c.manual_api_doc_path !== original?.manual_api_doc_path
                ? 'manual_api_doc_path'
                : c.mode === 'blackbox'
                  ? 'openapi_ref'
                  : 'source_dir',
        message: text,
      })
  }
  function save() {
    if (embConflict) {
      locate({ step: 2, field: 'embedding-fallback', message: '严格离线与外部 embedding 路由冲突' })
      return
    }
    if (cvConflict) {
      locate({
        step: 2,
        field: 'cross-verify-fallback',
        message: '严格离线与外部 cross_verify 路由冲突',
      })
      return
    }
    if (issues.length) {
      locate(issues[0])
      return
    }
    if (conflicting.length) {
      focusField('resolve-config')
      return
    }
    if (pending.length && savingTarget && body.auth_profiles) {
      if (
        !window.confirm(
          '目标已变更。保存将解除未绑定角色的原凭证，保留本地角色草稿，之后需重新绑定。继续保存？',
        )
      )
        return
      body.auth_profiles = body.auth_profiles.filter((r) => r.secret_ref)
    }
    action.run(
      'save',
      async (live, signal) => {
        const project = id
          ? await api.saveProject(id, body, signal)
          : await api.createProject(body, intent.current, signal)
        if (!live()) return
        if (!id) {
          if (dirty) dirty.current = false
          location.hash = settings(project.project_id)
          return
        }
        if (savingTarget && body.auth_profiles) unbound.current = pending
        setSaved(true)
        detail.refresh()
      },
      (e) => {
        if (!(e instanceof ApiError) || e.status >= 500 || e.status === 409) {
          if (id) {
            preserve.current = original && draft(original)
            detail.refresh()
          } else setReconcile(true)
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
        {id && <ManageRules project={id} />}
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
                saved: original,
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
              <Policy
                c={c}
                change={change}
                profiles={models}
                open={() => setManage(true)}
                projectId={id}
                routing={routing}
                embConflict={embConflict}
                cvConflict={cvConflict}
                onFallbackEmbedding={() => fallbackRoute('embedding')}
                onFallbackCrossVerify={() => fallbackRoute('cross_verify')}
                routingNotice={routingNotice}
                busy={busy}
              />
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
          {embConflict && step !== 2 && (
            <Notice>
              <div className="between">
                <span>
                  严格离线已启用，但 <code>embedding</code> 节点绑定了外部模型（{embConflict.label}
                  ）。
                </span>
                <button
                  onClick={() =>
                    locate({ step: 2, field: 'embedding-fallback', message: 'embedding 冲突' })
                  }
                >
                  前往步骤 3 处理
                </button>
              </div>
            </Notice>
          )}
          {cvConflict && step !== 2 && (
            <Notice>
              <div className="between">
                <span>
                  严格离线已启用，但 <code>cross_verify</code> 节点绑定了外部模型（
                  {cvConflict.label}）。
                </span>
                <button
                  onClick={() =>
                    locate({
                      step: 2,
                      field: 'cross-verify-fallback',
                      message: 'cross_verify 冲突',
                    })
                  }
                >
                  前往步骤 3 处理
                </button>
              </div>
            </Notice>
          )}
          {!!conflicting.length && (
            <Notice tone="review">
              服务端与本地同时修改了 {conflicting.join('、')}。请核对后选择。
              <div className="fields">
                {[c, original].map((side, i) => (
                  <div key={i}>
                    <strong>{i ? '服务端配置' : '本地草稿'}</strong>
                    {conflicting.map((k) => {
                      const value = side?.[k as keyof Config]
                      return (
                        <p key={k}>
                          {k} ·{' '}
                          {k === 'auth_profiles'
                            ? side?.auth_profiles?.map((r) => r.role + ' / ' + r.type).join('、') ||
                              '无'
                            : k === 'blackbox_policy' ||
                                typeof value === 'number' ||
                                typeof value === 'boolean' ||
                                ['mode', 'name', 'environment', 'version_ref'].includes(k)
                              ? (JSON.stringify(value) ?? '未设置')
                              : '内容有变更'}
                        </p>
                      )
                    })}
                  </div>
                ))}
              </div>
              <button id="resolve-config" onClick={() => setConflicting([])}>
                保留本地修改
              </button>
              <button
                onClick={() => {
                  if (original) {
                    setConfig(draft(original))
                    setRows(samples(original))
                    setConflicting([])
                  }
                }}
              >
                放弃草稿，使用服务端配置
              </button>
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
          <div className="between border-t pt-4 editor-actions">
            <button disabled={!step} onClick={() => setStep(step - 1)}>
              上一步
            </button>
            <div className="row">
              {id && step === 1 && (
                <button
                  disabled={!!blocked.length || !!routingConflict || !!profiles.error}
                  onClick={save}
                >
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
                  disabled={reconcile || !!blocked.length || !!routingConflict || !!profiles.error}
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
