import type { ProjectRow, Batch, Finding, Page } from './types.ts'

type Entry = {
  kind: '项目' | '批次' | '发现' | '设置'
  title: string
  hint: string
  href: string
  project?: string
  batch?: string
  finding?: string
  page?: number
}
export function shortcut(
  event: Pick<
    KeyboardEvent,
    'ctrlKey' | 'metaKey' | 'key' | 'altKey' | 'isComposing' | 'defaultPrevented' | 'shiftKey'
  >,
  editing: boolean,
) {
  return (
    !editing &&
    !event.defaultPrevented &&
    !event.isComposing &&
    !event.altKey &&
    !event.shiftKey &&
    (event.ctrlKey || event.metaKey) &&
    event.key.toLowerCase() === 'k'
  )
}
export class SearchIndex {
  private entries = new Map<string, Entry>()
  private listeners = new Set<() => void>()
  private version = 0
  private enabled = true
  subscribe = (notify: () => void) => {
    this.listeners.add(notify)
    return () => {
      this.listeners.delete(notify)
    }
  }
  snapshot = () => this.version
  private update() {
    this.version++
    for (const f of this.listeners) f()
  }
  clear(lock = false) {
    this.enabled = !lock
    this.entries.clear()
    this.update()
  }
  remove(kind: 'projects' | 'batches' | 'findings', id: string) {
    for (const [key, e] of this.entries) {
      if ((kind === 'projects' ? e.project : kind === 'batches' ? e.batch : e.finding) === id)
        this.entries.delete(key)
    }
    this.update()
  }
  private batchRow(project: string, b: Pick<Batch, 'batch_id' | 'status' | 'version_ref'>) {
    const batch = b.batch_id
    this.entries.set('b' + batch, {
      kind: '批次',
      project,
      batch,
      title: batch,
      hint: [project, b.version_ref, b.status].join(' · '),
      href: '#/projects/' + project + '/batches/' + batch + '/workbench',
    })
  }
  projects(rows: ProjectRow[]) {
    if (!this.enabled) return
    for (const p of rows) {
      const project = p.project_id
      this.entries.set('p' + project, {
        kind: '项目',
        project,
        title: p.name,
        hint: project + ' · ' + p.version_ref,
        href: '#/projects/' + project + '/settings',
      })
      if (p.latest_batch) this.batchRow(project, p.latest_batch)
    }
    this.update()
  }
  batch(b: Batch) {
    if (!this.enabled) return
    this.batchRow(b.project_id, b)
    this.update()
  }
  findings(batch: string, result: Page<Finding>) {
    const parent = this.entries.get('b' + batch)
    if (!parent || !this.enabled) return
    for (const [key, e] of this.entries)
      if (e.batch === batch && e.page === result.page) this.entries.delete(key)
    for (const f of result.items) {
      const finding = f.finding_id
      const hint = [
        f.checkpoint_id,
        f.req_id,
        f.api_path,
        f.endpoint_path,
        f.path,
        f.location_ref,
        f.evidence_scope,
        batch,
        finding,
      ]
        .filter(Boolean)
        .join(' · ')
      this.entries.set('f' + finding, {
        kind: '发现',
        project: parent.project,
        batch,
        finding,
        title: f.title,
        hint,
        page: result.page,
        href: parent.href + '/findings/' + finding + '/' + result.page,
      })
    }
    this.update()
  }
  match(q: string) {
    if (!this.enabled) return []
    const rows: Entry[] = [
      ...this.entries.values(),
      { kind: '设置', title: '模型 API', hint: '本机 Agent · 按节点模型路由', href: '#/models' },
    ]
    const terms = q.trim().toLowerCase().split(/\s+/)
    return rows.filter((e) => {
      const text = [e.kind, e.title, e.hint].join(' ').toLowerCase()
      return terms.every((t) => text.includes(t))
    })
  }
}
export const index = new SearchIndex()
