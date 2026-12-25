import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource/afacad-flux/latin-600.css'
import '@fontsource/instrument-sans/latin-400.css'
import '@fontsource/instrument-sans/latin-500.css'
import '@fontsource/instrument-sans/latin-600.css'
import '@fontsource/source-code-pro/latin-500.css'
import 'material-symbols/outlined.css'
import './styles.css'
import './batch.css'
import { QuickSearch } from './QuickSearch.tsx'
import { Evaluation, BlindGuide } from './Evaluation.tsx'
import { authSignal, workspaceChanged } from './api.ts'
import { Icon, batchLink, settings } from './ui.tsx'
import { Overview } from './Overview.tsx'
import { ProjectEditor } from './ProjectEditor.tsx'
import { Models } from './Models.tsx'
import { BatchPage } from './BatchPage.tsx'
import { graphFocusParam, sanitizeHash } from './graphState.ts'

const sections = {
  workbench: '审查工作台',
  graph: '关系图谱',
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
  const dirty = useRef(false)
  const [route, setRoute] = useState(location.hash)
  const [jump, setJump] = useState(0)
  const stopped = useSyncExternalStore(subscribe, () => authSignal.aborted)
  const routePath = route.split('?')[0]
  const match = routePath.match(
    /^#\/projects\/([\w-]+)\/batches\/([\w-]+)\/(workbench|graph|privacy|plan|report)(?:\/findings\/([\w-]+)(?:\/([1-9]\d*))?)?$/,
  )
  const edit = routePath.match(/^#\/projects\/([\w-]+)\/settings$/)?.[1]
  const p = match?.[1],
    b = match?.[2],
    tab = match?.[3] as Section | undefined
  const focus = tab === 'graph' ? graphFocusParam(route) : undefined
  const modelProject = routePath.match(/^#\/models\/([\w-]+)$/)?.[1]
  const evaluation = routePath === '#/evaluation'
  const models = routePath === '#/models' || !!modelProject,
    create = routePath === '#/projects/new'
  const title = stopped
    ? '需要重新认证'
    : evaluation
      ? '评估中心'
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
      if (location.hash === route) return
      if (dirty.current && !window.confirm('项目设置有未保存的草稿。放弃草稿并离开？')) {
        history.replaceState(null, '', location.pathname + route)
        return
      }
      dirty.current = false
      setRoute(location.hash)
      if (!location.hash.startsWith('#/models/')) window.scrollTo(0, 0)
    }
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
  }, [route])
  useEffect(() => {
    document.title = 'DevAudit · ' + title
  }, [title])
  useEffect(() => {
    if (!jump && !modelProject) return
    const focus = () => {
      const title = document.querySelector<HTMLElement>(
        modelProject
          ? '#routing-title'
          : match?.[4]
            ? '.detail h2, .detail [role=alert]'
            : 'main h1,main h2,main [role=alert]',
      )
      if (!title) return false
      title.tabIndex = -1
      title.focus()
      title.scrollIntoView({ block: 'nearest' })
      return true
    }
    if (focus()) return
    const observer = new MutationObserver(() => {
      if (focus()) observer.disconnect()
    })
    observer.observe(document.body, { childList: true, subtree: true })
    return () => observer.disconnect()
  }, [jump, route])
  if (stopped)
    return (
      <main className="max-w-xl mx-auto mt-20 panel stack">
        {evaluation && <BlindGuide />}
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
        {nav('folder_open', '项目总览', '#/', !models && !tab && !evaluation)}
        {(['workbench', 'graph', 'plan', 'report'] as const).map((t, i) => (
          <div key={t}>
            {nav(
              ['fact_check', 'account_tree', 'checklist', 'summarize'][i],
              sections[t],
              p && b ? batchLink(p, b, t) : undefined,
              tab === t || (t === 'workbench' && tab === 'privacy'),
            )}
          </div>
        ))}
        {nav('science', '评估中心', '#/evaluation', evaluation)}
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
          <QuickSearch
            key={route}
            navigate={(href) => {
              if (dirty.current) {
                if (href !== route) location.hash = href
                return
              }
              location.hash = href
              setRoute(href)
              setJump((n) => n + 1)
            }}
          />
          <span className="admin">
            <Icon name="admin_panel_settings" />
            本机管理员
          </span>
        </header>
        <main key={route + ':' + jump} className={tab ? 'batch' : 'page stack'}>
          {evaluation ? (
            <Evaluation />
          ) : models ? (
            <Models projectId={modelProject} />
          ) : create || edit ? (
            <ProjectEditor id={edit} dirty={dirty} />
          ) : p && b && tab ? (
            <BatchPage
              p={p}
              b={b}
              tab={tab}
              finding={match?.[4]}
              page={match?.[5] ? Number(match[5]) : undefined}
              focus={focus}
            />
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
const hash = sanitizeHash(location.hash)
if (location.search || hash !== location.hash)
  history.replaceState(null, '', location.pathname + hash)
// The host may switch in place or navigate to a new local session.
window.addEventListener('workspacechange', workspaceChanged)
window.addEventListener('devaudit:workspace-changed', workspaceChanged)
window.addEventListener('pagehide', workspaceChanged)
window.addEventListener('pageshow', (e) => {
  if (e.persisted) location.reload()
})
createRoot(document.getElementById('root')!).render(<App />)
