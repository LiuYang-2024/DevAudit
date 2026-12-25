import type {
  BrokenLink,
  GraphEdge,
  GraphNode,
  GraphNodeKind,
  GraphStats,
} from './types.ts'

export const graphNodeKinds: GraphNodeKind[] = [
  'requirement',
  'openapi_op',
  'code_route',
  'code_symbol',
  'test_case',
  'finding',
]

export const graphNodeKindLabels: Record<GraphNodeKind, string> = {
  requirement: '需求',
  openapi_op: '契约',
  code_route: '路由',
  code_symbol: '符号',
  test_case: '用例',
  finding: '发现',
}

export const brokenLinkLabels: Record<string, string> = {
  req_unmapped: '需求未映射',
  op_unimplemented: '契约未实现',
  route_undocumented: '路由未建档',
  restricted_untested: '受限未测',
  route_untested: '路由未测',
  finding_unverified: '发现未核',
}

export function brokenLinkLabel(type: string) {
  return brokenLinkLabels[type] ?? type
}

export const graphColumns: { id: string; title: string; kinds: GraphNodeKind[] }[] = [
  { id: 'requirement', title: '需求列', kinds: ['requirement'] },
  { id: 'openapi', title: '契约列', kinds: ['openapi_op'] },
  { id: 'code', title: '路由 / 符号列', kinds: ['code_route', 'code_symbol'] },
  { id: 'verify', title: '用例 / 发现列', kinds: ['test_case', 'finding'] },
]

export function isFutureScope(node: GraphNode) {
  return node.meta?.scope === 'future'
}

export function isBrokenNode(node: GraphNode) {
  return !!node.has_broken_link && !isFutureScope(node)
}

export function nodeDomId(nodeId: string) {
  return (
    'gnode-' +
    Array.from(nodeId)
      .map((ch) => (/^[A-Za-z0-9_-]$/.test(ch) ? ch : '_' + ch.codePointAt(0)!.toString(16)))
      .join('')
  )
}

export function buildNodeAriaLabel(node: GraphNode) {
  const parts = [graphNodeKindLabels[node.kind] ?? node.kind, node.label]
  if (node.location_ref) parts.push(node.location_ref)
  if (isFutureScope(node)) parts.push('未来范围，不计缺陷')
  else if (node.has_broken_link) parts.push('存在断链')
  return parts.join(' · ')
}

export function truncateLabel(text: string, max = 26) {
  return text.length <= max ? text : text.slice(0, max - 1) + '…'
}

export function matchLocalNodes(nodes: GraphNode[], keyword: string): Set<string> {
  const q = keyword.trim().toLowerCase()
  if (!q) return new Set()
  const terms = q.split(/\s+/)
  const hits = new Set<string>()
  for (const n of nodes) {
    const haystack = [
      n.id,
      n.label,
      n.req_id,
      n.location_ref,
      n.snippet,
      graphNodeKindLabels[n.kind],
    ]
      .filter(Boolean)
      .join(' ')
      .toLowerCase()
    if (terms.every((t) => haystack.includes(t))) hits.add(n.id)
  }
  return hits
}

export function totalBrokenLinks(stats?: GraphStats) {
  if (!stats?.broken_by_type) return 0
  return Object.values(stats.broken_by_type).reduce(
    (sum, n) => sum + (Number.isFinite(n) && n > 0 ? n : 0),
    0,
  )
}

export function nodeRelatedBrokenLinks(node: GraphNode, brokenLinks: BrokenLink[]) {
  return brokenLinks.filter(
    (bl) =>
      bl.source_node_id === node.id ||
      bl.target_node_id === node.id ||
      (!!node.finding_id && bl.related_finding_ids.includes(node.finding_id)),
  )
}

export function nodeRelatedFindings(node: GraphNode, brokenLinks: BrokenLink[]) {
  const ids = new Set<string>()
  if (node.finding_id) ids.add(node.finding_id)
  for (const bl of nodeRelatedBrokenLinks(node, brokenLinks)) {
    for (const fid of bl.related_finding_ids) {
      if (fid) ids.add(fid)
    }
  }
  return Array.from(ids)
}

export interface NodeEdgeItem {
  edge: GraphEdge
  direction: 'in' | 'out'
  peerId: string
}

export function nodeEdgesByOrigin(nodeId: string, edges: GraphEdge[]) {
  const deterministic: NodeEdgeItem[] = []
  const retrieved: NodeEdgeItem[] = []
  for (const edge of edges) {
    if (edge.source !== nodeId && edge.target !== nodeId) continue
    const item: NodeEdgeItem = {
      edge,
      direction: edge.source === nodeId ? 'out' : 'in',
      peerId: edge.source === nodeId ? edge.target : edge.source,
    }
    if (edge.origin === 'retrieved') retrieved.push(item)
    else deterministic.push(item)
  }
  return { deterministic, retrieved }
}

export interface PositionedNode {
  node: GraphNode
  col: number
  row: number
  x: number
  y: number
  width: number
  height: number
}

export interface PositionedEdge {
  edge: GraphEdge
  path: string
  labelX: number
  labelY: number
}

export interface GraphLayout {
  width: number
  height: number
  columns: { id: string; title: string; x: number; width: number; count: number }[]
  nodes: PositionedNode[]
  edges: PositionedEdge[]
}

const PAD_X = 24
const PAD_Y = 18
const HEADER_H = 38
const COL_W = 228
const COL_GAP = 84
const NODE_H = 76
const NODE_GAP_Y = 16

const kindOrder: Record<GraphNodeKind, number> = {
  requirement: 0,
  openapi_op: 1,
  code_route: 2,
  code_symbol: 3,
  test_case: 4,
  finding: 5,
}

function columnIndex(kind: GraphNodeKind) {
  if (kind === 'requirement') return 0
  if (kind === 'openapi_op') return 1
  if (kind === 'code_route' || kind === 'code_symbol') return 2
  return 3
}

export function computeGraphLayout(nodes: GraphNode[], edges: GraphEdge[]): GraphLayout {
  const buckets: GraphNode[][] = [[], [], [], []]
  for (const node of nodes) {
    buckets[columnIndex(node.kind)].push(node)
  }
  for (const list of buckets) {
    list.sort((a, b) => {
      const brokenDiff = Number(isBrokenNode(b)) - Number(isBrokenNode(a))
      if (brokenDiff !== 0) return brokenDiff
      const reqA = a.req_id ?? '~~~'
      const reqB = b.req_id ?? '~~~'
      if (reqA !== reqB) return reqA.localeCompare(reqB)
      const kindDiff = kindOrder[a.kind] - kindOrder[b.kind]
      if (kindDiff !== 0) return kindDiff
      return a.id.localeCompare(b.id)
    })
  }

  const columns = graphColumns.map((col, idx) => ({
    id: col.id,
    title: col.title,
    x: PAD_X + idx * (COL_W + COL_GAP),
    width: COL_W,
    count: buckets[idx].length,
  }))

  const positionedNodes: PositionedNode[] = []
  const byId = new Map<string, PositionedNode>()
  let maxRows = 0

  buckets.forEach((list, col) => {
    if (list.length > maxRows) maxRows = list.length
    const x = columns[col].x
    list.forEach((node, row) => {
      const y = HEADER_H + PAD_Y + row * (NODE_H + NODE_GAP_Y)
      const item: PositionedNode = { node, col, row, x, y, width: COL_W, height: NODE_H }
      positionedNodes.push(item)
      byId.set(node.id, item)
    })
  })

  const positionedEdges: PositionedEdge[] = []
  for (const edge of edges) {
    const s = byId.get(edge.source)
    const t = byId.get(edge.target)
    if (!s || !t) continue
    if (s.col === t.col) {
      // Curve neatly along the right edge of the column for same-column links (e.g. DEPENDS_ON).
      const x1 = s.x + s.width
      const y1 = s.y + s.height / 2
      const x2 = t.x + t.width
      const y2 = t.y + t.height / 2
      const bulge = Math.min(44, 24 + Math.abs(t.row - s.row) * 6)
      const cx = x1 + bulge
      positionedEdges.push({
        edge,
        path: `M ${x1} ${y1} C ${cx} ${y1}, ${cx} ${y2}, ${x2} ${y2}`,
        labelX: cx + 4,
        labelY: (y1 + y2) / 2,
      })
    } else if (s.col < t.col) {
      const x1 = s.x + s.width
      const y1 = s.y + s.height / 2
      const x2 = t.x
      const y2 = t.y + t.height / 2
      const dx = Math.max(32, (x2 - x1) * 0.45)
      positionedEdges.push({
        edge,
        path: `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`,
        labelX: (x1 + x2) / 2,
        labelY: (y1 + y2) / 2 - 4,
      })
    } else {
      const x1 = s.x
      const y1 = s.y + s.height / 2
      const x2 = t.x + t.width
      const y2 = t.y + t.height / 2
      const dx = Math.max(32, (x1 - x2) * 0.45)
      positionedEdges.push({
        edge,
        path: `M ${x1} ${y1} C ${x1 - dx} ${y1}, ${x2 + dx} ${y2}, ${x2} ${y2}`,
        labelX: (x1 + x2) / 2,
        labelY: (y1 + y2) / 2 - 4,
      })
    }
  }

  const width = PAD_X * 2 + 4 * COL_W + 3 * COL_GAP
  const height = Math.max(340, HEADER_H + PAD_Y * 2 + maxRows * (NODE_H + NODE_GAP_Y))
  return { width, height, columns, nodes: positionedNodes, edges: positionedEdges }
}

export function stepGraphFocus(key: string, currentId: string, layout: GraphLayout): string | null {
  const current = layout.nodes.find((n) => n.node.id === currentId)
  if (!current) return layout.nodes[0]?.node.id ?? null
  if (key === 'ArrowDown' || key === 'ArrowUp') {
    const colNodes = layout.nodes.filter((n) => n.col === current.col)
    const idx = colNodes.findIndex((n) => n.node.id === currentId)
    const nextIdx =
      key === 'ArrowDown'
        ? Math.min(idx + 1, colNodes.length - 1)
        : Math.max(idx - 1, 0)
    return colNodes[nextIdx]?.node.id ?? null
  }
  if (key === 'ArrowRight' || key === 'ArrowLeft') {
    const dir = key === 'ArrowRight' ? 1 : -1
    for (let col = current.col + dir; col >= 0 && col < 4; col += dir) {
      const colNodes = layout.nodes.filter((n) => n.col === col)
      if (colNodes.length) {
        return colNodes[Math.min(current.row, colNodes.length - 1)].node.id
      }
    }
  }
  return null
}

export function sanitizeHash(raw: string): string {
  const qIndex = raw.indexOf('?')
  const path = qIndex >= 0 ? raw.slice(0, qIndex) : raw
  if (!/^#\/[\w/-]*$/.test(path)) return ''
  if (qIndex < 0) return path
  if (!/^#\/projects\/[\w-]+\/batches\/[\w-]+\/graph$/.test(path)) return path
  const params = new URLSearchParams(raw.slice(qIndex + 1))
  const focus = params.get('focus')?.trim()
  if (!focus || focus.length > 256) return path
  return path + '?focus=' + encodeURIComponent(focus)
}

export function graphFocusParam(hash: string): string | undefined {
  const qIndex = hash.indexOf('?')
  if (qIndex < 0) return undefined
  const focus = new URLSearchParams(hash.slice(qIndex + 1)).get('focus')?.trim()
  return focus || undefined
}
