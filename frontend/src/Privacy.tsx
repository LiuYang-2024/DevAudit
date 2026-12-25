import { useEffect, useState, useRef } from 'react'
import { api, ApiError } from './api.ts'
import { activeChoice, canAllow, canDecide, saveFile, type Choice } from './batchState.ts'
import { Pager, useGate, useSubmission, type Context } from './BatchUI.tsx'
import { batchLink, Icon, Notice, Skeleton, useAction, useLoad } from './ui.tsx'

export function Privacy(ctx: Context) {
  if (ctx.batch.status !== 'WAITING_PRIVACY')
    return (
      <div className="empty">
        <p>当前阶段没有待确认的外发请求。</p>
      </div>
    )
  return <Preview {...ctx} />
}
function Preview({ batch: b, locked, refresh, epoch, setSubmitting }: Context) {
  const [page, setPage] = useState(1)
  const [choice, choose] = useState<Choice>()
  const [message, setMessage] = useState('')
  const action = useAction()
  useSubmission(action.busy, setSubmitting)
  const gate = useGate(b)
  const home = batchLink(b.project_id, b.batch_id)
  const key = epoch + '-' + page
  const data = useLoad(
    async (signal) => ({
      key,
      preview: await api.preview(
        b.batch_id,
        { include_payload: true, page, page_size: 20 },
        signal,
      ),
    }),
    key,
  )
  const preview = data.data?.key === key ? data.data.preview : undefined
  const digest = preview?.payload_digest
  const previous = useRef<string>(undefined)
  const decision = activeChoice(choice, digest, epoch)
  useEffect(() => {
    const changed = digest && previous.current && previous.current !== digest
    if (digest) previous.current = digest
    if (changed || (choice && digest && choice.digest !== digest)) {
      choose(undefined)
      gate.reset()
      setMessage('待发摘要已变化，已清除选择。请从第一页重新核对。')
      setPage(1)
    }
  }, [digest, choice])
  const busy = locked || !!action.busy || data.loading || !!data.error
  const blocked = busy || !canDecide(b)
  const allow =
    preview && canAllow(preview, b) && !b.missing_ai_profile_ids?.length && !gate.invalid
  const hasCodeChunk = !!preview?.categories.includes('code_chunk')
  const hasLinterSummary = !!preview?.categories.includes('linter_summary')
  const hasEmbeddingReceiver = !!preview?.receivers.some((r) => r.nodes?.includes('embedding'))
  const hasCrossVerifyReceiver = !!preview?.receivers.some((r) => r.nodes?.includes('cross_verify'))
  const codeChunkItems =
    preview?.payload?.items.filter(
      (item) => item.category === 'code_chunk' || item.type === 'code_chunk',
    ).length ?? 0
  const formatCategory = (cat: string) =>
    cat === 'code_chunk'
      ? 'code_chunk（脱敏代码分块）'
      : cat === 'linter_summary'
        ? 'linter_summary（脱敏分层摘要）'
        : cat
  function decide() {
    if (!digest || !decision || blocked || (!allow && decision === 'allow_once')) return
    action.run(
      'submit',
      async (live) => {
        const result = await gate.submit({
          expected_version: b.version,
          payload_digest: digest,
          decision,
        })
        if (!live()) return
        if (!result) {
          choose(undefined)
          gate.reset()
          return
        }
        if (result.batch_id === b.batch_id && result.project_id === b.project_id)
          location.hash = home
        else void refresh()
      },
      (e) => {
        choose(undefined)
        setPage(1)
        setMessage('')
        if (e instanceof ApiError && e.status === 409) gate.reset()
        void refresh()
      },
    )
  }
  function download() {
    action.run('download', async (live) => {
      const file = await api.downloadPreview(b.batch_id)
      if (live()) {
        saveFile(file, b.batch_id + '-preview.json')
        setMessage('已下载全量脱敏 JSON。下载不授予外发权限。')
      }
    })
  }
  return (
    <section className="sheet stack">
      <div className="between">
        <div>
          <h1>核对待发内容</h1>
          <p>
            项目 {b.project_id} · 批次 {b.batch_id} · 关闭页面不会授权
          </p>
        </div>
        <button disabled={busy || !preview} onClick={download}>
          <Icon name="download" />
          下载全量脱敏 JSON
        </button>
      </div>
      <Notice tone="review">{message}</Notice>
      <Notice>{action.error}</Notice>
      {data.loading || (!preview && !data.error) ? (
        <Skeleton />
      ) : data.error || !preview ? (
        <Notice>
          {data.error} <button onClick={refresh}>重新预览</button>
        </Notice>
      ) : (
        <>
          <div className="paper stack">
            <div>
              <div className="between">
                <h3>全部接收方与模型</h3>
                <span className="badge">已预冻结，执行中不改包体</span>
              </div>
              {preview.receivers.length ? (
                preview.receivers.map((r, i) => (
                  <div key={i} className="row mt-2">
                    <Icon name="dns" />
                    <code>{r.host}</code>
                    <span className="badge">{r.model || '模型缺失'}</span>
                    <code>nodes · {r.nodes?.join('、') || '未披露'}</code>
                    {r.nodes?.includes('embedding') && (
                      <span className="badge review">embedding · 外部向量化</span>
                    )}
                    {r.nodes?.includes('cross_verify') && (
                      <span className="badge review">cross_verify · 独立盲审复核</span>
                    )}
                    <code>ai_profile_id · {r.ai_profile_id || '未披露'}</code>
                  </div>
                ))
              ) : (
                <p>暂无接收方。</p>
              )}
            </div>
            <div className="row">
              <span>类别 · {preview.categories.map(formatCategory).join('、') || '无'}</span>
              <span className="badge">片段 {preview.fragments}</span>
              {hasCodeChunk && (
                <span className="badge review">
                  含 code_chunk 脱敏代码分块
                  {codeChunkItems > 0 ? '（本页 ' + codeChunkItems + ' 条）' : ''}
                </span>
              )}
              {hasLinterSummary && (
                <span className="badge review">含 linter_summary 脱敏分层摘要</span>
              )}
              <span className="badge">已过滤 {preview.filtered}</span>
            </div>
            {(hasCodeChunk || hasEmbeddingReceiver) && (
              <Notice tone="review">
                {hasEmbeddingReceiver
                  ? '本次外发包含外部 embedding 向量化接收方，待向量化的脱敏代码分块（code_chunk）已完整纳入本次摘要；未获本次授权前外部出站为 0。'
                  : '本次外发包含脱敏代码分块（code_chunk），请逐项核对后再决定是否仅允许本批外发。'}
              </Notice>
            )}
            {hasCrossVerifyReceiver && (
              <Notice tone="review">
                本次外发包含 cross_verify 多 Agent 独立复核节点，脱敏复核包已预冻结，执行中不改包体；未获本次授权前外部出站为 0。
              </Notice>
            )}
            <div>
              待发摘要 <code>{digest}</code>
            </div>
          </div>
          {!allow && (
            <Notice tone="missing">
              {b.missing_ai_profile_ids?.length
                ? '请逐个补填缺失的模型凭证。'
                : '接收方、节点、绑定或预览不完整，暂不能允许外发。'}
            </Notice>
          )}
          <h2>实际脱敏请求</h2>
          {preview.payload?.items.length ? (
            preview.payload.items.map((item, i) => (
              <pre className="paper" key={i}>
                {JSON.stringify(item, null, 2)}
              </pre>
            ))
          ) : (
            <Notice tone="missing">本页无可核对内容，不能允许外发。</Notice>
          )}
          {preview.payload && <Pager page={preview.payload} locked={busy} change={setPage} />}
          <div className="bottom-bar stack">
            <div className="row">
              {(['allow_once', 'fallback_deterministic'] as const).map((d) => (
                <label key={d} className="check">
                  <input
                    type="radio"
                    name="consent"
                    disabled={blocked || (d === 'allow_once' && !allow)}
                    checked={decision === d}
                    onChange={() => choose({ digest: preview.payload_digest, decision: d, epoch })}
                  />
                  {d === 'allow_once' ? '仅允许本批' : '改用确定性检查'}
                </label>
              ))}
            </div>
            <small>
              选择「改用确定性检查」将保持零外部模型与零外部 embedding 及交叉复核出站（外部出站 =
              0），并完整保留纯本地词法/AST 检索、确定性关系图谱、目标分层检查与后续人工核准的
              Playwright E2E。
            </small>
            <div className="between">
              <a className="btn" href={home}>
                关闭，不授权
              </a>
              <button
                className="primary"
                disabled={blocked || !decision || (decision === 'allow_once' && !allow)}
                onClick={decide}
              >
                {action.busy === 'submit' ? '正在提交…' : '确认本次决定'}
              </button>
            </div>
          </div>
        </>
      )}
      {gate.dialog}
    </section>
  )
}
