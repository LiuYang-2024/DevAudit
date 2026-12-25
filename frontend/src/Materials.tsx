import type {
  Config,
  Method,
  ScopedSample,
  ProbeSource,
  ContractProbe,
  RuntimeProbe,
} from './types.ts'
import {
  allowsOpenapiUrl,
  methods,
  readonlyMethods,
  networkRef,
  loopback,
  type SampleRow,
} from './domain.ts'
import { PolicyFields } from './Exchange.tsx'
import { RoleEditor } from './Secrets.tsx'
import { Notice } from './ui.tsx'
type Change = (patch: Partial<Config>) => void
interface Inputs {
  saved?: Config
  c: Config
  change: Change
  project?: string
  rows: SampleRow[]
  setRows: (rows: SampleRow[]) => void
  canProbe: boolean
  probe: (source: ProbeSource | 'service') => void
  contract?: ContractProbe
  runtime?: RuntimeProbe
}
function Samples({ c, rows, change, setRows }: Pick<Inputs, 'c' | 'rows' | 'change' | 'setRows'>) {
  const scoped = c.scoped_samples ?? []
  const update = (i: number, patch: Partial<ScopedSample>) =>
    change({ scoped_samples: scoped.map((s, j) => (j === i ? { ...s, ...patch } : s)) })
  return (
    <>
      <div className="between">
        <h3>路径参数样本</h3>
        <div className="row">
          <button onClick={() => setRows([...rows, { name: '', value: '' }])}>＋ 全局样本</button>
          <button
            onClick={() =>
              change({
                scoped_samples: [...scoped, { method: 'GET', path: '', param_name: '', value: '' }],
              })
            }
          >
            ＋ 限定接口
          </button>
        </div>
      </div>
      <p>
        按参数名精确绑定，同名时优先使用方法、路径与参数名都匹配的限定样本。填入后仍待前置核验。
      </p>
      {rows.map((r, i) => (
        <div key={i} className="sample">
          <input
            id={'sample' + i}
            aria-label="参数名"
            value={r.name}
            placeholder="report_id"
            onChange={(e) =>
              setRows(rows.map((x, j) => (i === j ? { ...r, name: e.target.value } : x)))
            }
          />
          <input
            aria-label="样本值"
            value={r.value}
            placeholder="样本值"
            onChange={(e) =>
              setRows(rows.map((x, j) => (i === j ? { ...r, value: e.target.value } : x)))
            }
          />
          <button onClick={() => setRows(rows.filter((_, j) => j !== i))}>移除</button>
        </div>
      ))}
      {scoped.map((s, i) => (
        <div key={i} className="sample">
          <select
            aria-label="限定方法"
            value={s.method}
            onChange={(e) => update(i, { method: e.target.value as Method })}
          >
            {methods.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
          <input
            id={'scope' + i}
            aria-label="限定路径"
            placeholder="/reports/{report_id}"
            value={s.path}
            onChange={(e) => update(i, { path: e.target.value })}
          />
          <input
            aria-label="限定参数名"
            placeholder="report_id"
            value={s.param_name}
            onChange={(e) => update(i, { param_name: e.target.value })}
          />
          <input
            aria-label="限定值"
            placeholder="样本值"
            value={s.value}
            onChange={(e) => update(i, { value: e.target.value })}
          />
          <button onClick={() => change({ scoped_samples: scoped.filter((_, j) => i !== j) })}>
            移除
          </button>
        </div>
      ))}
    </>
  )
}
export function Materials(props: Inputs) {
  const { c, change, project, canProbe, probe, contract, runtime } = props
  const staticOnly = c.mode === 'static_only'
  const remote = !!c.base_url && !loopback(c.base_url)
  function path(
    key:
      | 'source_dir'
      | 'requirements_path'
      | 'openapi_ref'
      | 'contract_rules_path'
      | 'arch_doc_path'
      | 'test_records_path',
    label: string,
    required = false,
  ) {
    return (
      <label>
        {label}
        {required ? ' *' : ''}
        <input
          id={key}
          aria-required={required}
          placeholder={
            key === 'openapi_ref' && allowsOpenapiUrl(c)
              ? '相对路径或 HTTP(S) 地址'
              : '授权根相对路径'
          }
          value={c[key] ?? ''}
          onChange={(e) => change({ [key]: e.target.value })}
        />
      </label>
    )
  }
  return (
    <>
      <h2>审查材料</h2>
      {staticOnly && <p>至少提供源码或本地 OpenAPI 文件，纯静态不访问目标服务。</p>}
      <div className="fields">
        {c.mode !== 'blackbox' &&
          path('source_dir', '源码目录（只读）', c.mode === 'whitebox' || !c.openapi_ref)}
        {path('openapi_ref', 'OpenAPI', c.mode === 'blackbox' || (staticOnly && !c.source_dir))}
        <div className="row items-end col-span-full">
          <label className="grow">
            手工 Markdown 接口文档（可选）
            <input
              id="manual_api_doc_path"
              placeholder="docs/api.md"
              value={c.manual_api_doc_path ?? ''}
              onChange={(e) => change({ manual_api_doc_path: e.target.value })}
            />
          </label>
          <button
            disabled={c.manual_api_doc_path == null}
            onClick={() => change({ manual_api_doc_path: null })}
          >
            清空
          </button>
        </div>
        {path('requirements_path', '需求文档（业务判断必填）')}
        {path('contract_rules_path', '契约规范')}
        {path('arch_doc_path', '架构文档')}
        {path('test_records_path', '历史测试记录')}
        {c.mode !== 'blackbox' && (
          <div className="row items-end col-span-full">
            <label className="grow">
              目标项目分层契约（.importlinter，可选 · 只读 AST 解析）
              <input
                id="linter_config_path"
                placeholder="./.importlinter"
                value={c.linter_config_path ?? ''}
                onChange={(e) => change({ linter_config_path: e.target.value })}
              />
            </label>
            <button
              type="button"
              disabled={c.linter_config_path == null}
              onClick={() => change({ linter_config_path: null })}
            >
              清空
            </button>
          </div>
        )}
      </div>
      <label>
        额外排除项（每行一个）
        <textarea
          rows={2}
          value={c.exclude_globs?.join('\n') ?? ''}
          onChange={(e) => change({ exclude_globs: e.target.value.split('\n') })}
        />
      </label>
      <small>始终排除 .env*、*.pem 和 secrets/。</small>
      <div className="row">
        <button disabled={!canProbe || !c.openapi_ref} onClick={() => probe('declared_openapi')}>
          探测声明契约
        </button>
        {!staticOnly && (
          <>
            <button disabled={!canProbe || !c.base_url} onClick={() => probe('runtime_openapi')}>
              探测运行契约
            </button>
            <button disabled={!canProbe} onClick={() => probe('auto')}>
              自动探测
            </button>
          </>
        )}
      </div>
      <p>
        {!canProbe ? '请先保存有效配置后再探测。' : ''}
        {allowsOpenapiUrl(c) && networkRef(c.openapi_ref)
          ? '远程契约必须手动探测缓存，静态扫描不联网。'
          : ''}{' '}
        两个来源独立缓存，单源不能证明一致。
      </p>
      {contract && (
        <Notice tone="review">
          操作 {contract.operations} · {contract.duration_ms} ms · 缓存槽{' '}
          {contract.probed_slots?.join('、') || '未返回'}
          <code className="block">{contract.digest}</code>
        </Notice>
      )}
      {!staticOnly && (
        <>
          <hr />
          <h2>运行服务</h2>
          <div className="row items-end">
            <label className="grow">
              目标根地址 *
              <input
                id="base_url"
                placeholder="http://127.0.0.1:8000"
                value={c.base_url ?? ''}
                onChange={(e) => change({ base_url: e.target.value, confirm_remote: false })}
              />
            </label>
            <button disabled={!canProbe} onClick={() => probe('service')}>
              检查服务
            </button>
          </div>
          {remote && !c.strict_offline && (
            <label className="check">
              <input
                id="confirm_remote"
                type="checkbox"
                checked={!!c.confirm_remote}
                onChange={(e) => change({ confirm_remote: e.target.checked })}
              />
              确认已获授权访问此非回环目标
            </label>
          )}
          {runtime && (
            <Notice tone={runtime.reachable ? 'pass' : 'fail'}>
              {runtime.reachable ? '服务可达' : '服务不可达'} · {runtime.duration_ms} ms · 构建指纹{' '}
              {runtime.build_ref ?? '未取得'}
            </Notice>
          )}
          <div className="row items-end">
            <label className="grow">
              前端 E2E 探测地址（可选，留空默认复用目标根地址 base_url）
              <input
                id="frontend_url"
                placeholder="http://127.0.0.1:8000"
                value={c.frontend_url ?? ''}
                onChange={(e) => change({ frontend_url: e.target.value })}
              />
            </label>
            <button
              type="button"
              disabled={c.frontend_url == null}
              onClick={() => change({ frontend_url: null })}
            >
              清空
            </button>
          </div>
          <small>严格沿用回环与 SSRF 拦截，仅在 P5 人工核准后执行。</small>
          <h3>允许方法 {c.environment === 'prod' ? '· 生产只读' : ''}</h3>
          <div className="row">
            {methods.map((m, i) => {
              const selected = c.allowed_methods ?? []
              return (
                <label key={m} className="check">
                  <input
                    id={!i ? 'allowed_methods' : undefined}
                    type="checkbox"
                    disabled={c.environment === 'prod' && !readonlyMethods.includes(m)}
                    checked={selected.includes(m)}
                    onChange={(e) =>
                      change({
                        allowed_methods: e.target.checked
                          ? [...selected, m]
                          : selected.filter((v) => v !== m),
                      })
                    }
                  />
                  {m}
                </label>
              )
            })}
          </div>
          <hr />
          <Samples {...props} />
          <hr />
          {c.mode === 'blackbox' && (
            <PolicyFields config={c} change={(blackbox_policy) => change({ blackbox_policy })} />
          )}
          <h3>目标角色与认证</h3>
          <RoleEditor
            project={project}
            config={c}
            saved={props.saved}
            change={(auth_profiles) => change({ auth_profiles })}
          />
        </>
      )}
    </>
  )
}
