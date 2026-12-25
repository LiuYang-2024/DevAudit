import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { api, ApiError, authSignal, explain } from './api.ts'
import type {
  CrossVerifySummary,
  E2EEvidence,
  E2EScreenshot,
  Evidence,
  LinterEvidence,
} from './types.ts'
import { Icon } from './ui.tsx'

function subscribeAuth(handler: () => void) {
  authSignal.addEventListener('abort', handler)
  return () => {
    authSignal.removeEventListener('abort', handler)
  }
}

const defectLabels: Record<string, string> = {
  login_failed: '登录失败',
  api_request_failed: '接口请求失败',
  blank_page: '页面白屏',
  console_error: '控制台错误',
  page_error: '页面运行时异常',
  missing_expected_text: '预期文本缺失',
  navigation_failed: '页面导航失败',
}

const cvStatusMeta: Record<string, [string, string]> = {
  consensus: ['pass', '达成共识'],
  challenged: ['missing', '存在质疑'],
  supplemented: ['review', '补充线索'],
  conflict: ['missing', '发现冲突'],
}

const stanceLabels: Record<string, string> = {
  agree: '赞同 agree',
  challenge: '质疑 challenge',
  supplement: '补充 supplement',
}

export function LinterEvidenceSection({
  checkpointId,
  locationRef,
  evidence: le,
}: {
  checkpointId: string
  locationRef: string | null
  evidence: LinterEvidence
}) {
  const chain = le.import_chain?.length
    ? le.import_chain
    : [le.source_module, le.target_module].filter((s): s is string => !!s)
  const loc =
    le.location_ref ??
    (le.file_path ? le.file_path + (le.line != null ? ':' + le.line : '') : locationRef) ??
    '暂无定位'
  const ignoredCount = le.ignored_imports_count ?? le.ignored_imports?.length ?? 0
  return (
    <details open className="paper stack" aria-label="目标项目分层违规证据">
      <summary className="row">
        <strong>目标项目分层违规证据（deterministic_linter · {checkpointId}）</strong>
        <span className="badge">{le.contract_type}</span>
      </summary>
      <div className="stack">
        <div className="row">
          <span>
            契约：<strong>{le.contract_name}</strong>（{le.contract_type}）
          </span>
          <span className={'badge ' + (ignoredCount > 0 ? 'missing' : '')}>
            忽略规则数：{ignoredCount}
          </span>
        </div>
        <div>
          位置：<code>{loc}</code>
        </div>
        {!!chain.length && (
          <div>
            导入链：<code>{chain.join(' ──▶ ')}</code>
          </div>
        )}
        {le.statement && (
          <div>
            语句：<code>{le.statement}</code>
          </div>
        )}
        {!!le.ignored_imports?.length && (
          <details>
            <summary>已披露的 ignore_imports（{le.ignored_imports.length}）</summary>
            <ul>
              {le.ignored_imports.map((item, i) => (
                <li key={i}>
                  <code>{item}</code>
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </details>
  )
}

function ScreenshotLightbox({
  url,
  shot,
  onClose,
}: {
  url: string
  shot: E2EScreenshot
  onClose: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current
    const prevFocus = document.activeElement
    if (dialog && typeof dialog.showModal === 'function') {
      dialog.showModal()
    }
    return () => {
      if (dialog && typeof dialog.close === 'function') {
        dialog.close()
      }
      if (prevFocus instanceof HTMLElement && typeof prevFocus.focus === 'function') {
        prevFocus.focus()
      }
    }
  }, [])
  return (
    <dialog
      ref={ref}
      className="e2e-lightbox"
      aria-label={'脱敏视口截图预览 · ' + shot.route_path}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
    >
      <div className="between mb-4">
        <div>
          <h2>脱敏视口截图预览</h2>
          <small>
            {shot.route_path} · {shot.width}×{shot.height} · 已遮罩密码字段 · 零绝对路径
          </small>
        </div>
        <button type="button" className="square" aria-label="关闭灯箱" onClick={onClose}>
          <Icon name="close" />
        </button>
      </div>
      <div className="e2e-lightbox-body">
        <img
          src={url}
          alt={'脱敏视口截图 ' + shot.route_path + ' (' + shot.width + '×' + shot.height + ')'}
        />
      </div>
      <div className="row justify-end mt-4">
        <button type="button" onClick={onClose}>
          关闭
        </button>
      </div>
    </dialog>
  )
}

export function E2EScreenshotCard({
  batchId,
  shot,
  purged,
}: {
  batchId: string
  shot: E2EScreenshot
  purged: boolean
}) {
  const stopped = useSyncExternalStore(subscribeAuth, () => authSignal.aborted)
  const isPurged = purged || shot.purged
  const [status, setStatus] = useState<'loading' | 'ready' | 'missing' | 'error'>(
    isPurged ? 'missing' : 'loading',
  )
  const [errorText, setErrorText] = useState('')
  const [thumbUrl, setThumbUrl] = useState<string | null>(null)
  const [blob, setBlob] = useState<Blob | null>(null)
  const [lightboxUrl, setLightboxUrl] = useState<string | null>(null)
  const [retryKey, setRetryKey] = useState(0)
  const lightboxUrlRef = useRef<string | null>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (stopped || isPurged) {
      if (lightboxUrlRef.current) {
        URL.revokeObjectURL(lightboxUrlRef.current)
        lightboxUrlRef.current = null
      }
      setLightboxUrl(null)
      setBlob(null)
      setThumbUrl(null)
      return
    }
    const ac = new AbortController()
    let createdThumbUrl: string | null = null
    setStatus('loading')
    setErrorText('')
    setThumbUrl(null)
    setBlob(null)
    api
      .e2eArtifact(batchId, shot.artifact_id, ac.signal)
      .then((nextBlob) => {
        if (ac.signal.aborted || authSignal.aborted) return
        createdThumbUrl = URL.createObjectURL(nextBlob)
        setBlob(nextBlob)
        setThumbUrl(createdThumbUrl)
        setStatus('ready')
      })
      .catch((e) => {
        if (ac.signal.aborted) return
        if (e instanceof ApiError && e.status === 404) {
          setStatus('missing')
          setErrorText('截图不可见或已清理')
          return
        }
        setStatus('error')
        setErrorText(explain(e))
      })
    return () => {
      ac.abort()
      if (createdThumbUrl) {
        URL.revokeObjectURL(createdThumbUrl)
      }
      if (lightboxUrlRef.current) {
        URL.revokeObjectURL(lightboxUrlRef.current)
        lightboxUrlRef.current = null
      }
    }
  }, [batchId, shot.artifact_id, isPurged, retryKey, stopped])

  if (stopped) return null

  function openLightbox() {
    if (!blob || stopped) return
    if (lightboxUrlRef.current) {
      URL.revokeObjectURL(lightboxUrlRef.current)
    }
    const nextUrl = URL.createObjectURL(blob)
    lightboxUrlRef.current = nextUrl
    setLightboxUrl(nextUrl)
  }

  function closeLightbox() {
    if (lightboxUrlRef.current) {
      URL.revokeObjectURL(lightboxUrlRef.current)
      lightboxUrlRef.current = null
    }
    setLightboxUrl(null)
    if (triggerRef.current && typeof triggerRef.current.focus === 'function') {
      triggerRef.current.focus()
    }
  }

  return (
    <div className="e2e-shot-card stack">
      <div className="between">
        <small>
          脱敏视口截图（{shot.width}×{shot.height} · 已遮罩密码字段 · 零绝对路径）·{' '}
          <code>{shot.route_path}</code>
        </small>
        {!isPurged && status === 'ready' && (
          <button
            ref={triggerRef}
            type="button"
            aria-label={'放大查看 ' + shot.route_path + ' 脱敏截图'}
            onClick={openLightbox}
          >
            <Icon name="zoom_in" />
            放大查看
          </button>
        )}
      </div>
      {isPurged ? (
        <div className="e2e-shot-placeholder" role="status">
          脱敏截图已随 purge 清理，结论与摘要已保留。
        </div>
      ) : status === 'loading' ? (
        <div className="e2e-shot-placeholder" role="status" aria-label="正在加载脱敏截图">
          正在加载脱敏截图（{shot.width}×{shot.height}）…
        </div>
      ) : status === 'missing' ? (
        <div className="e2e-shot-placeholder" role="status">
          {errorText || '截图不可见或已清理'}
        </div>
      ) : status === 'error' ? (
        <div className="e2e-shot-placeholder stack" role="alert">
          <span>{errorText || '截图加载失败'}</span>
          <button type="button" onClick={() => setRetryKey((n) => n + 1)}>
            重试
          </button>
        </div>
      ) : (
        thumbUrl && (
          <img
            src={thumbUrl}
            className="e2e-shot-thumb"
            alt={'脱敏视口截图 ' + shot.route_path + ' (' + shot.width + '×' + shot.height + ')'}
          />
        )
      )}
      {lightboxUrl && <ScreenshotLightbox url={lightboxUrl} shot={shot} onClose={closeLightbox} />}
    </div>
  )
}

export function E2EEvidenceSection({
  batchId,
  evidence: ee,
}: {
  batchId: string
  evidence: E2EEvidence
}) {
  return (
    <details open className="paper stack" aria-label="Playwright E2E 证据与脱敏截图">
      <summary className="row">
        <strong>
          Playwright E2E 证据（dynamic_playwright · {ee.route_path} · {ee.role}）
        </strong>
        <span className="badge">{ee.kind === 'login_check' ? '受控登录验证' : '只读页面渲染'}</span>
      </summary>
      <div className="stack">
        {!!ee.defect_types.length && (
          <div className="row">
            <span>缺陷标签：</span>
            {ee.defect_types.map((tag) => (
              <span key={tag} className="badge fail">
                {defectLabels[tag] ?? tag}
              </span>
            ))}
          </div>
        )}
        {!!ee.console_errors.length && (
          <div>
            <strong>脱敏控制台错误（{ee.console_errors.length}）</strong>
            <ul>
              {ee.console_errors.map((err, i) => (
                <li key={i}>
                  <code>{err}</code>
                </li>
              ))}
            </ul>
          </div>
        )}
        {!!ee.page_errors.length && (
          <div>
            <strong>脱敏页面异常（{ee.page_errors.length}）</strong>
            <ul>
              {ee.page_errors.map((err, i) => (
                <li key={i}>
                  <code>{err}</code>
                </li>
              ))}
            </ul>
          </div>
        )}
        {!!ee.failed_requests.length && (
          <div>
            <strong>脱敏失败请求（{ee.failed_requests.length}）</strong>
            <ul>
              {ee.failed_requests.map((req, i) => (
                <li key={i}>
                  <code>
                    {req.method} {req.path} → {req.status ?? 'ERR'}
                  </code>
                </li>
              ))}
            </ul>
          </div>
        )}
        {!!ee.screenshots.length && (
          <div className="stack">
            {ee.screenshots.map((shot) => (
              <E2EScreenshotCard
                key={shot.artifact_id}
                batchId={batchId}
                shot={shot}
                purged={ee.purged}
              />
            ))}
          </div>
        )}
      </div>
    </details>
  )
}

export function CrossVerifySection({ summary: cv }: { summary: CrossVerifySummary }) {
  const [tone, label] = cvStatusMeta[cv.status] ?? [
    cv.conflict_detected ? 'missing' : 'review',
    cv.conflict_detected ? '发现冲突' : cv.status,
  ]
  return (
    <details open className="paper stack" aria-label="多 Agent 交叉复核意见">
      <summary className="row">
        <strong>多 Agent 交叉复核意见（cross_verify）</strong>
        <span className={'badge ' + tone}>{label}</span>
        <span className="badge review">交叉复核仅作参考，不作终裁</span>
      </summary>
      <small>独立盲审仅输出候选参考与冲突提示，受 Verdict Engine 与数据库四源封顶硬约束。</small>
      {!cv.opinions.length ? (
        <small>暂无代理复核意见。</small>
      ) : (
        <div className="stack">
          {cv.opinions.map((op, idx) => (
            <div key={idx} className="rag-chunk stack">
              <div className="row">
                <strong>{op.model}</strong>
                <code>{op.node_type}</code>
                <span className={'badge ' + (op.stance === 'challenge' ? 'missing' : 'review')}>
                  {stanceLabels[op.stance] ?? op.stance}
                </span>
                {op.severity && <span className="badge">{op.severity}</span>}
                <span className={'badge ' + (op.evidence_verified ? 'pass' : 'fail')}>
                  三维核验：{op.evidence_verified ? '通过' : '未通过'}
                </span>
              </div>
              <p>{op.rationale}</p>
              {!!op.citations?.length && (
                <div className="stack">
                  {op.citations.map((cit, cIdx) => (
                    <small key={cIdx}>
                      引用：
                      <code>
                        {[
                          cit.file ? cit.file + (cit.line != null ? ':' + cit.line : '') : '',
                          cit.operation ?? '',
                          cit.quote ?? '',
                        ]
                          .filter(Boolean)
                          .join(' · ')}
                      </code>
                    </small>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </details>
  )
}

export function M3EvidenceBlocks({ batchId, finding: f }: { batchId: string; finding: Evidence }) {
  const stopped = useSyncExternalStore(subscribeAuth, () => authSignal.aborted)
  if (stopped) return null
  return (
    <>
      {f.linter_evidence && (
        <LinterEvidenceSection
          checkpointId={f.checkpoint_id}
          locationRef={f.location_ref}
          evidence={f.linter_evidence}
        />
      )}
      {f.e2e_evidence && <E2EEvidenceSection batchId={batchId} evidence={f.e2e_evidence} />}
      {f.cross_verify && <CrossVerifySection summary={f.cross_verify} />}
    </>
  )
}
