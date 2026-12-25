import { useEffect, useState } from 'react'
import { api, ApiError, authSignal, explain } from './api.ts'
import type { Context } from './BatchUI.tsx'
import type { BatchGraph, GraphNodeKind } from './types.ts'
import {
  brokenLinkLabel,
  buildNodeAriaLabel,
  computeGraphLayout,
  graphNodeKindLabels,
  graphNodeKinds,
  isBrokenNode,
  isFutureScope,
  matchLocalNodes,
  nodeDomId,
  nodeEdgesByOrigin,
  nodeRelatedBrokenLinks,
  nodeRelatedFindings,
  stepGraphFocus,
  totalBrokenLinks,
  truncateLabel,
} from './graphState.ts'
import { batchLink, Icon, Notice, settings } from './ui.tsx'

export function GraphPage({ batch, epoch, refresh, focus }: Context & { focus?: string }) {
  const [kind, setKind] = useState<GraphNodeKind | undefined>()
  const [onlyBroken, setOnlyBroken] = useState(false)
  const [reqId, setReqId] = useState('')
  const [keyword, setKeyword] = useState('')
  const [selectedId, setSelectedId] = useState(focus ?? '')
  const [knownReqs, setKnownReqs] = useState<string[]>([])
  const [revision, setRevision] = useState(0)
  const [graph, setGraph] = useState<BatchGraph>()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<{ status?: number; code?: string; message: string } | null>(
    null,
  )

  const queryKey = [batch.batch_id, epoch, kind ?? '', onlyBroken, reqId, revision].join('|')

  useEffect(() => {
    setKnownReqs([])
    setSelectedId(focus ?? '')
  }, [batch.batch_id])

  useEffect(() => {
    if (authSignal.aborted) {
      setGraph(undefined)
      setSelectedId('')
      setKnownReqs([])
      return
    }
    const c = new AbortController()
    setLoading(true)
    setError(null)
    api
      .graph(
        batch.batch_id,
        {
          kind,
          only_broken: onlyBroken,
          req_id: reqId || undefined,
        },
        c.signal,
      )
      .then((result) => {
        if (c.signal.aborted || authSignal.aborted) return
        setGraph(result)
        const discovered = new Set<string>()
        for (const n of result.nodes) {
          if (n.req_id) discovered.add(n.req_id)
        }
        for (const bl of result.broken_links) {
          if (bl.req_id) discovered.add(bl.req_id)
        }
        if (discovered.size > 0) {
          setKnownReqs((prev) => Array.from(new Set([...prev, ...discovered])).sort())
        }
      })
      .catch((e) => {
        if (c.signal.aborted) return
        if (e instanceof ApiError && (e.status === 401 || e.status === 403)) {
          setGraph(undefined)
          setSelectedId('')
          setKnownReqs([])
        } else if (e instanceof ApiError && e.status === 404) {
          setGraph(undefined)
          setSelectedId('')
        }
        setError({
          status: e instanceof ApiError ? e.status : undefined,
          code: e instanceof ApiError ? e.problem.code : undefined,
          message: explain(e),
        })
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false)
      })
    return () => {
      c.abort()
    }
  }, [queryKey])

  // Auto-focus and scroll to ?focus={node_id} with safe block-body useEffect (anti-MD-01).
  useEffect(() => {
    if (!focus || !graph?.graph_ready) return
    const hit = graph.nodes.find((n) => n.id === focus)
    if (!hit) return
    setSelectedId(hit.id)
    const frame = requestAnimationFrame(() => {
      const el = document.getElementById(nodeDomId(hit.id))
      if (el) {
        el.focus()
        el.scrollIntoView({ block: 'nearest', inline: 'center' })
      }
    })
    return () => {
      cancelAnimationFrame(frame)
    }
  }, [focus, graph])

  function reloadGraph() {
    setRevision((n) => n + 1)
  }

  function clearFilters() {
    setKind(undefined)
    setOnlyBroken(false)
    setReqId('')
    setKeyword('')
  }

  const nodes = graph?.nodes ?? []
  const edges = graph?.edges ?? []
  const brokenLinks = graph?.broken_links ?? []
  const matchedIds = matchLocalNodes(nodes, keyword)
  const hasSearch = keyword.trim().length > 0
  const layout = computeGraphLayout(nodes, edges)
  const selectedNode = nodes.find((n) => n.id === selectedId)
  const nodeLabelMap = new Map(nodes.map((n) => [n.id, n.label]))

  function focusNodeById(nodeId: string) {
    setSelectedId(nodeId)
    requestAnimationFrame(() => {
      const el = document.getElementById(nodeDomId(nodeId))
      if (el) {
        el.focus()
        el.scrollIntoView({ block: 'nearest', inline: 'center' })
      }
    })
  }

  function jumpToFirstSearchMatch() {
    if (!hasSearch || matchedIds.size === 0) return
    const ordered = layout.nodes.map((p) => p.node.id).filter((id) => matchedIds.has(id))
    if (!ordered.length) return
    const idx = ordered.indexOf(selectedId)
    const nextId = ordered[(idx + 1) % ordered.length]
    focusNodeById(nextId)
  }

  const brokenCount = totalBrokenLinks(graph?.stats)
  const brokenBreakdown = Object.entries(graph?.stats.broken_by_type ?? {}).filter(
    ([, count]) => count > 0,
  )

  return (
    <div className="graph-page">
      <div className="tools graph-toolbar">
        <div className="between">
          <div className="row" aria-label="图谱统计条">
            <h1 className="text-lg">跨层关系图谱</h1>
            {graph?.graph_ready && (
              <>
                <span className="badge">需求 {graph.stats.nodes_by_kind.requirement ?? 0}</span>
                <span className="badge">契约 {graph.stats.nodes_by_kind.openapi_op ?? 0}</span>
                <span className="badge">路由 {graph.stats.nodes_by_kind.code_route ?? 0}</span>
                <span className="badge">符号 {graph.stats.nodes_by_kind.code_symbol ?? 0}</span>
                <span className="badge">用例 {graph.stats.nodes_by_kind.test_case ?? 0}</span>
                <span className="badge">发现 {graph.stats.nodes_by_kind.finding ?? 0}</span>
                <span className={'chip ' + (brokenCount > 0 ? 'missing' : 'pass')}>
                  断链 {brokenCount}
                  {brokenBreakdown.length > 0 &&
                    '（' +
                      brokenBreakdown.map(([t, c]) => brokenLinkLabel(t) + ' ' + c).join(' · ') +
                      '）'}
                </span>
                <small>
                  确定性边 {graph.stats.edges_by_origin.deterministic ?? 0} · RAG 检索边{' '}
                  {graph.stats.edges_by_origin.retrieved ?? 0}
                </small>
              </>
            )}
          </div>
          <div className="row">
            <button disabled={loading} onClick={reloadGraph}>
              <Icon name="refresh" />
              刷新图谱
            </button>
          </div>
        </div>

        <fieldset disabled={loading} className="graph-filters">
          <div className="row" role="group" aria-label="按节点类型筛选">
            <button
              type="button"
              className="chip"
              aria-pressed={!kind}
              onClick={() => setKind(undefined)}
            >
              全部
            </button>
            {graphNodeKinds.map((k) => (
              <button
                type="button"
                key={k}
                className="chip"
                aria-pressed={kind === k}
                onClick={() => setKind(kind === k ? undefined : k)}
              >
                {graphNodeKindLabels[k]}
              </button>
            ))}
          </div>
          <div className="between">
            <div className="row">
              <label className="check">
                <input
                  type="checkbox"
                  checked={onlyBroken}
                  onChange={(e) => setOnlyBroken(e.target.checked)}
                />
                仅看断链
              </label>
              <select
                aria-label="按需求过滤"
                value={reqId}
                onChange={(e) => setReqId(e.target.value)}
              >
                <option value="">全部需求</option>
                {knownReqs.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
              <input
                type="search"
                aria-label="定位节点关键词"
                placeholder="定位节点关键词…（回车定位）"
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault()
                    jumpToFirstSearchMatch()
                  }
                }}
              />
              {hasSearch && (
                <small role="status">
                  本地命中 {matchedIds.size} 项
                  {matchedIds.size > 0 && ' · 回车切换'}
                </small>
              )}
            </div>
            <div className="row graph-legend" aria-label="边来源图例">
              <span className="row">
                <svg width="26" height="10" aria-hidden="true">
                  <line x1="0" y1="5" x2="26" y2="5" stroke="#94A3B8" strokeWidth="2" />
                </svg>
                <small>确定性 (deterministic)</small>
              </span>
              <span className="row">
                <svg width="26" height="10" aria-hidden="true">
                  <line
                    x1="0"
                    y1="5"
                    x2="26"
                    y2="5"
                    stroke="#2563EB"
                    strokeWidth="2"
                    strokeDasharray="4 3"
                  />
                </svg>
                <small>RAG 检索 (retrieved)</small>
              </span>
            </div>
          </div>
        </fieldset>

        {graph?.graph_ready && graph.purged && (
          <Notice tone="review">
            本批临时代码片段已清理，以下保留只读拓扑与断链摘要。
          </Notice>
        )}
      </div>

      <div className="graph-split">
        <section className="graph-canvas-pane" aria-label="跨层拓扑画布">
          {loading ? (
            <div className="graph-skeleton" role="status" aria-label="正在加载关系图谱">
              {[0, 1, 2, 3].map((col) => (
                <div key={col} className="stack">
                  <div className="animate-pulse h-6 rounded bg-light-surface-container" />
                  <div className="animate-pulse h-20 rounded-md bg-light-surface-container" />
                  <div className="animate-pulse h-20 rounded-md bg-light-surface-container" />
                </div>
              ))}
            </div>
          ) : error ? (
            <div className="empty">
              <Notice>
                {error.status === 409
                  ? '批次尚未进入可查询图谱阶段（409 STATE_CONFLICT）。请返回工作台查看批次状态。'
                  : error.message}
              </Notice>
              <div className="row">
                <button onClick={reloadGraph}>重试</button>
                <a className="btn" href={batchLink(batch.project_id, batch.batch_id)}>
                  返回工作台
                </a>
              </div>
            </div>
          ) : !graph?.graph_ready ? (
            <div className="empty">
              <Icon name="account_tree" />
              <h2>图谱尚未就绪</h2>
              <p>{graph?.reason || '本批次未启用轻量图谱或仍在静态扫描构建中。'}</p>
              <div className="row">
                <button
                  onClick={() => {
                    void refresh()
                    reloadGraph()
                  }}
                >
                  <Icon name="refresh" />
                  刷新图谱
                </button>
                <a className="btn primary" href={settings(batch.project_id)}>
                  去项目设置开启
                </a>
              </div>
            </div>
          ) : !nodes.length ? (
            <div className="empty">
              <Icon name="check_circle" />
              <h2>
                {onlyBroken
                  ? '当前筛选无断链（不代表动态全通过）'
                  : '当前筛选条件下无匹配节点'}
              </h2>
              <p>
                {onlyBroken
                  ? '未检测到满足当前筛选条件的静态断链，请结合工作台与动态验收报告确认运行表现。'
                  : '可清空筛选条件查看全图节点。'}
              </p>
              <button onClick={clearFilters}>
                {onlyBroken ? '显示全部节点' : '清空筛选'}
              </button>
            </div>
          ) : (
            <div className="graph-canvas-wrap">
              <svg
                className="graph-svg"
                width={layout.width}
                height={layout.height}
                viewBox={`0 0 ${layout.width} ${layout.height}`}
                role="region"
                aria-label="跨层关系拓扑图"
              >
                <defs>
                  <marker
                    id="arrow-det"
                    viewBox="0 0 10 10"
                    refX="9"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 1 L 10 5 L 0 9 z" fill="#94A3B8" />
                  </marker>
                  <marker
                    id="arrow-det-active"
                    viewBox="0 0 10 10"
                    refX="9"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 1 L 10 5 L 0 9 z" fill="#0F172A" />
                  </marker>
                  <marker
                    id="arrow-rag"
                    viewBox="0 0 10 10"
                    refX="9"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 1 L 10 5 L 0 9 z" fill="#2563EB" />
                  </marker>
                </defs>

                {layout.columns.map((col) => (
                  <g key={col.id}>
                    <rect
                      x={col.x - 8}
                      y={8}
                      width={col.width + 16}
                      height={layout.height - 16}
                      rx="8"
                      fill="#FAFAFA"
                      stroke="#E4E4E7"
                    />
                    <text
                      x={col.x + 4}
                      y={30}
                      fontSize="12"
                      fontWeight="600"
                      fill="#52525B"
                    >
                      {col.title}（{col.count}）
                    </text>
                  </g>
                ))}

                <g aria-label="拓扑边">
                  {layout.edges.map(({ edge, path }) => {
                    const isRag = edge.origin === 'retrieved'
                    const connected =
                      !!selectedId &&
                      (edge.source === selectedId || edge.target === selectedId)
                    const stroke = isRag ? '#2563EB' : connected ? '#0F172A' : '#94A3B8'
                    const marker = isRag
                      ? 'url(#arrow-rag)'
                      : connected
                        ? 'url(#arrow-det-active)'
                        : 'url(#arrow-det)'
                    const edgeTip = isRag
                      ? `${edge.relation} · RAG 检索 · score=${edge.score ?? '—'}${edge.chunk_id ? ' · ' + edge.chunk_id : ''}`
                      : `${edge.relation} · 确定性边`
                    return (
                      <path
                        key={edge.id}
                        d={path}
                        fill="none"
                        stroke={stroke}
                        strokeWidth={connected ? 2.2 : 1.5}
                        strokeDasharray={isRag ? '4 3' : undefined}
                        markerEnd={marker}
                        opacity={selectedId && !connected ? 0.35 : 0.92}
                        data-origin={edge.origin}
                        data-relation={edge.relation}
                      >
                        <title>{edgeTip}</title>
                      </path>
                    )
                  })}
                </g>

                <g aria-label="拓扑节点">
                  {layout.nodes.map(({ node, x, y, width, height }) => {
                    const isSel = selectedId === node.id
                    const future = isFutureScope(node)
                    const broken = isBrokenNode(node)
                    const isHit = hasSearch && matchedIds.has(node.id)
                    const dimmed = hasSearch && !isHit
                    const stroke = isSel
                      ? '#0F172A'
                      : isHit
                        ? '#3730A3'
                        : broken
                          ? node.kind === 'finding'
                            ? '#DC2626'
                            : '#B45309'
                          : '#E4E4E7'
                    const fill = isSel ? '#F8FAFC' : '#FFFFFF'
                    return (
                      <g
                        key={node.id}
                        id={nodeDomId(node.id)}
                        data-node-id={node.id}
                        data-kind={node.kind}
                        data-broken={broken ? 'true' : 'false'}
                        role="button"
                        tabIndex={0}
                        aria-pressed={isSel}
                        aria-label={buildNodeAriaLabel(node)}
                        opacity={dimmed ? 0.42 : 1}
                        className="graph-node"
                        onClick={() => setSelectedId(node.id)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' || e.key === ' ') {
                            e.preventDefault()
                            setSelectedId(node.id)
                            return
                          }
                          const next = stepGraphFocus(e.key, node.id, layout)
                          if (next && next !== node.id) {
                            e.preventDefault()
                            focusNodeById(next)
                          }
                        }}
                      >
                        <title>
                          {node.label}
                          {node.location_ref ? '\n' + node.location_ref : ''}
                        </title>
                        <rect
                          x={x}
                          y={y}
                          width={width}
                          height={height}
                          rx="8"
                          fill={fill}
                          stroke={stroke}
                          strokeWidth={isSel || isHit ? 2 : broken ? 1.8 : 1}
                        />
                        <text x={x + 10} y={y + 18} fontSize="11" fontWeight="600" fill="#52525B">
                          {graphNodeKindLabels[node.kind]}
                        </text>
                        {future ? (
                          <g>
                            <rect
                              x={x + width - 66}
                              y={y + 6}
                              width={56}
                              height={18}
                              rx="9"
                              fill="#F4F4F5"
                            />
                            <text
                              x={x + width - 38}
                              y={y + 18}
                              textAnchor="middle"
                              fontSize="10"
                              fontWeight="600"
                              fill="#52525B"
                            >
                              未来范围
                            </text>
                          </g>
                        ) : broken ? (
                          <g>
                            <rect
                              x={x + width - 48}
                              y={y + 6}
                              width={38}
                              height={18}
                              rx="9"
                              fill={node.kind === 'finding' ? '#FEF2F2' : '#FFFBEB'}
                            />
                            <text
                              x={x + width - 29}
                              y={y + 18}
                              textAnchor="middle"
                              fontSize="10"
                              fontWeight="600"
                              fill={node.kind === 'finding' ? '#DC2626' : '#B45309'}
                            >
                              断链
                            </text>
                          </g>
                        ) : null}
                        <text x={x + 10} y={y + 40} fontSize="13" fontWeight="600" fill="#0F172A">
                          {truncateLabel(node.label, 22)}
                        </text>
                        <text
                          x={x + 10}
                          y={y + 60}
                          fontSize="11"
                          fontFamily="'Source Code Pro', monospace"
                          fill="#71717A"
                        >
                          {truncateLabel(node.location_ref || node.id, 28)}
                        </text>
                      </g>
                    )
                  })}
                </g>
              </svg>
            </div>
          )}
        </section>

        <aside className="detail stack graph-drawer" aria-label="节点详情抽屉">
          {loading ? (
            <div className="stack" role="status" aria-label="正在加载节点详情">
              <div className="animate-pulse h-6 rounded bg-light-surface-container" />
              <div className="animate-pulse h-24 rounded-md bg-light-surface-container" />
            </div>
          ) : !graph?.graph_ready || error ? (
            <p>图谱就绪后可在此查看脱敏节点详情、分源边与断链建议。</p>
          ) : !selectedNode ? (
            <div className="stack">
              <p>点击任意节点或断链查看脱敏详情与证据入口。</p>
              {brokenLinks.length > 0 && (
                <div className="stack">
                  <h3>当前断链清单（{brokenLinks.length}）</h3>
                  {brokenLinks.map((bl) => {
                    const targetId = nodes.some((n) => n.id === bl.source_node_id)
                      ? bl.source_node_id
                      : bl.target_node_id ?? ''
                    return (
                      <button
                        key={bl.id}
                        type="button"
                        className="paper stack text-left"
                        onClick={() => {
                          if (targetId) focusNodeById(targetId)
                        }}
                      >
                        <div className="row">
                          <span className="chip missing">{brokenLinkLabel(bl.type)}</span>
                          {bl.req_id && <code>{bl.req_id}</code>}
                        </div>
                        <span>{bl.reason}</span>
                        <small>建议：{bl.recommended_action}</small>
                      </button>
                    )
                  })}
                </div>
              )}
            </div>
          ) : (
            <NodeDetail
              node={selectedNode}
              graph={graph}
              batchProjectId={batch.project_id}
              batchId={batch.batch_id}
              nodeLabelMap={nodeLabelMap}
              onSelectNode={focusNodeById}
            />
          )}
        </aside>
      </div>
    </div>
  )
}

function NodeDetail({
  node,
  graph,
  batchProjectId,
  batchId,
  nodeLabelMap,
  onSelectNode,
}: {
  node: BatchGraph['nodes'][number]
  graph: BatchGraph
  batchProjectId: string
  batchId: string
  nodeLabelMap: Map<string, string>
  onSelectNode: (nodeId: string) => void
}) {
  const { deterministic, retrieved } = nodeEdgesByOrigin(node.id, graph.edges)
  const relatedBroken = nodeRelatedBrokenLinks(node, graph.broken_links)
  const findingIds = nodeRelatedFindings(node, graph.broken_links)
  const future = isFutureScope(node)

  return (
    <>
      <div className="stack">
        <div className="row">
          <span className="badge">{graphNodeKindLabels[node.kind]}</span>
          {node.req_id && <code>{node.req_id}</code>}
          {future && <span className="badge">未来范围 · 不计缺陷</span>}
          {isBrokenNode(node) && <span className="chip missing">存在断链</span>}
        </div>
        <h2>{node.label}</h2>
        <code>{node.id}</code>
        <p>
          位置：<code>{node.location_ref ?? '暂无相对位置'}</code>
        </p>
      </div>

      <section className="paper stack">
        <h3>脱敏摘要</h3>
        {graph.purged || node.snippet === null ? (
          <small>代码片段已清理</small>
        ) : (
          <pre>{node.snippet}</pre>
        )}
      </section>

      <section className="paper stack">
        <h3>确定性边（{deterministic.length}）</h3>
        {deterministic.length ? (
          deterministic.map(({ edge, direction, peerId }) => (
            <button
              key={edge.id}
              type="button"
              className="jump"
              onClick={() => onSelectNode(peerId)}
            >
              <span>
                {direction === 'out' ? '→' : '←'} <code>{edge.relation}</code> ·{' '}
                {nodeLabelMap.get(peerId) ?? peerId}
              </span>
            </button>
          ))
        ) : (
          <small>暂无确定性关联边。</small>
        )}
      </section>

      <section className="paper stack">
        <div className="between">
          <h3>RAG 检索边（{retrieved.length}）</h3>
          <span className="badge review">仅候选参考</span>
        </div>
        {retrieved.length ? (
          retrieved.map(({ edge, direction, peerId }) => (
            <button
              key={edge.id}
              type="button"
              className="jump"
              onClick={() => onSelectNode(peerId)}
            >
              <span>
                {direction === 'out' ? '→' : '←'} <code>{edge.relation}</code>
                {edge.score !== null && ` (${edge.score.toFixed(2)})`} ·{' '}
                {nodeLabelMap.get(peerId) ?? peerId}
              </span>
              {edge.chunk_id && <code>{edge.chunk_id}</code>}
            </button>
          ))
        ) : (
          <small>暂无 RAG 检索关联边。</small>
        )}
      </section>

      {relatedBroken.length > 0 && (
        <section className="paper stack">
          <h3>关联断链（{relatedBroken.length}）</h3>
          {relatedBroken.map((bl) => (
            <div key={bl.id} className="stack border-t pt-2 first:border-t-0 first:pt-0">
              <div className="row">
                <span className="chip missing">{brokenLinkLabel(bl.type)}</span>
                {bl.req_id && <code>{bl.req_id}</code>}
              </div>
              <p>{bl.reason}</p>
              <small>建议：{bl.recommended_action}</small>
            </div>
          ))}
        </section>
      )}

      {findingIds.length > 0 && (
        <div className="stack">
          {findingIds.map((fid) => (
            <a
              key={fid}
              className="btn primary"
              href={`${batchLink(batchProjectId, batchId, 'workbench')}/findings/${fid}/1`}
            >
              查看 D1 证据详情 · {fid}
              <Icon name="arrow_forward" />
            </a>
          ))}
        </div>
      )}
    </>
  )
}
