import { useEffect, useState, useSyncExternalStore } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource/afacad-flux/latin-600.css'
import '@fontsource/instrument-sans/latin-400.css'
import '@fontsource/instrument-sans/latin-500.css'
import '@fontsource/instrument-sans/latin-600.css'
import '@fontsource/source-code-pro/latin-500.css'
import 'material-symbols/outlined.css'
import './styles.css'
import './batch.css'
import { authSignal } from './api.ts'
import { Icon, batchLink, settings } from './ui.tsx'
import { Overview } from './Overview.tsx'
import { ProjectEditor } from './ProjectEditor.tsx'
import { Models } from './Models.tsx'
import { BatchPage } from './BatchPage.tsx'

const sections = {
  workbench: '审查工作台',
  privacy: '单批隐私确认',
  plan: '人工确认',
  report: '验收报告',
}
type Section = keyof typeof sections
function subscribe(handler: () => void) {
  authSignal.addEventListener('abort', handler)
  return () => authSignal.removeEventListener('abort', handler)
}
function App() {
  const [route, setRoute] = useState(location.hash)
  const stopped = useSyncExternalStore(subscribe, () => authSignal.aborted)
  const match = route.match(
    /^#\/projects\/([\w-]+)\/batches\/([\w-]+)\/(workbench|privacy|plan|report)$/,
  )
  const edit = route.match(/^#\/projects\/([\w-]+)\/settings$/)?.[1]
  const p = match?.[1],
    b = match?.[2],
    tab = match?.[3] as Section | undefined
  const models = route === '#/models',
    create = route === '#/projects/new'
  const title = stopped
    ? '需要重新认证'
    : models
      ? '模型 API'
      : edit
        ? '项目设置'
        : create
          ? '新建项目'
          : tab
            ? sections[tab]
            : '项目总览'
  useEffect(() => {
    const change = () => {
      setRoute(location.hash)
      window.scrollTo(0, 0)
    }
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
  }, [])
  useEffect(() => {
    document.title = 'DevAudit · ' + title
  }, [title])
  if (stopped)
    return (
      <main className="max-w-xl mx-auto mt-20 panel stack">
        <h1>{authSignal.reason.status === 401 ? '本机会话已失效' : '来源未授权'}</h1>
        <p>
          请求已停止。请从本机启动入口重新打开
          DevAudit，完成一次性会话兑换后再读取资源。未完成的提交不会自动重放。
        </p>
        <button className="primary" onClick={() => location.reload()}>
          已重新认证，重新读取
        </button>
      </main>
    )
  function nav(icon: string, label: string, href?: string, current = false) {
    return href ? (
      <a
        className="square"
        href={href}
        title={label}
        aria-label={label}
        aria-current={current ? 'page' : undefined}
      >
        <Icon name={icon} />
      </a>
    ) : (
      <button className="square" disabled title={label + ' · 请先选择批次'} aria-label={label}>
        <Icon name={icon} />
      </button>
    )
  }
  return (
    <>
      <aside className="rail">
        <a href="#/" aria-label="DevAudit 首页" className="brand">
          DA
        </a>
        {nav('folder_open', '项目总览', '#/', !models && !tab)}
        {(['workbench', 'plan', 'report'] as const).map((t, i) => (
          <div key={t}>
            {nav(
              ['fact_check', 'checklist', 'summarize'][i],
              sections[t],
              p && b ? batchLink(p, b, t) : undefined,
              tab === t || (t === 'workbench' && tab === 'privacy'),
            )}
          </div>
        ))}
        <div className="mt-auto">{nav('tune', '模型 API', '#/models', models)}</div>
      </aside>
      <div className="ml-14">
        <header className="top">
          <nav aria-label="面包屑">
            <a href="#/" className="wordmark">
              DevAudit
            </a>
            {models ? <span>设置</span> : <a href="#/">项目总览</a>}
            {(edit || p) && <a href={settings((edit || p)!)}>{edit || p}</a>}
            {p && b && <a href={batchLink(p, b)}>批次 {b}</a>}
            {title !== '项目总览' && <strong>{title}</strong>}
          </nav>
          <span className="admin">
            <Icon name="admin_panel_settings" />
            本机管理员
          </span>
        </header>
        <main key={route} className={tab ? 'batch' : 'page stack'}>
          {models ? (
            <Models />
          ) : create || edit ? (
            <ProjectEditor id={edit} />
          ) : p && b && tab ? (
            <BatchPage p={p} b={b} tab={tab} />
          ) : (
            <Overview />
          )}
        </main>
      </div>
    </>
  )
}
// The local launcher exchanges the one-time credential and redirects (303).
// Never retain query parameters or treat one as an API token.
const hash = /^#\/[\w/-]*$/.test(location.hash) ? location.hash : ''
if (location.search || hash !== location.hash) history.replaceState(null, '', location.pathname + hash)
createRoot(document.getElementById('root')!).render(<App />)
