import { useState, useEffect, useSyncExternalStore, useRef } from 'react'
import { index, shortcut } from './search.ts'
import { Icon, Modal } from './ui.tsx'

export function QuickSearch({ navigate }: { navigate: (href: string) => void }) {
  const [open, setOpen] = useState(false)
  useEffect(() => {
    function press(e: KeyboardEvent) {
      const editing =
        e.target instanceof Element &&
        !!e.target.closest('input,textarea,select,[contenteditable],[role="textbox"],dialog')
      if (!shortcut(e, editing) || document.querySelector('dialog[open]')) return
      e.preventDefault()
      setOpen(true)
    }
    document.addEventListener('keydown', press)
    return () => document.removeEventListener('keydown', press)
  }, [])
  return (
    <>
      <button
        className="quick-trigger"
        aria-label="搜索当前工作区"
        aria-keyshortcuts="Control+k Meta+k"
        onClick={() => setOpen(true)}
      >
        <Icon name="search" />
        搜索 <kbd>Cmd/Ctrl + K</kbd>
      </button>
      {open && (
        <Modal title="快速搜索" close={() => setOpen(false)}>
          <Results
            navigate={(href) => {
              setOpen(false)
              navigate(href)
            }}
          />
        </Modal>
      )}
    </>
  )
}
function Results({ navigate }: { navigate: (href: string) => void }) {
  useSyncExternalStore(index.subscribe, index.snapshot)
  const [q, setQ] = useState('')
  const [cursor, setCursor] = useState(0)
  const rows = index.match(q)
  const active = Math.min(cursor, rows.length - 1)
  const field = useRef<HTMLInputElement>(null)
  useEffect(() => {
    const frame = requestAnimationFrame(() => field.current?.focus())
    return () => cancelAnimationFrame(frame)
  }, [])
  useEffect(() => {
    document.getElementById('option-' + active)?.scrollIntoView({ block: 'nearest' })
  }, [active, q])
  return (
    <div className="quick stack">
      <input
        type="search"
        ref={field}
        value={q}
        role="combobox"
        aria-label="搜索当前工作区已加载内容"
        placeholder="搜索项目、批次、图谱、发现或设置"
        aria-expanded
        aria-controls="matches"
        aria-activedescendant={active >= 0 ? 'option-' + active : undefined}
        onChange={(e) => {
          setQ(e.target.value)
          setCursor(0)
        }}
        onKeyDown={(e) => {
          if (e.nativeEvent.isComposing) return
          if (e.key === 'Escape') {
            e.preventDefault()
            e.currentTarget.closest('dialog')?.requestClose()
            return
          }
          if (!rows.length) return
          if (e.key === 'Enter') {
            e.preventDefault()
            navigate(rows[active].href)
          }
          if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault()
            setCursor((active + (e.key === 'ArrowUp' ? -1 : 1) + rows.length) % rows.length)
          }
        }}
      />
      <small>
        仅包含当前工作区已加载的可见内容，结果可能不完整。↑ ↓ 选择 · Enter 打开 · Esc 关闭
      </small>
      <div id="matches" role="listbox" aria-label="搜索结果" className="overflow-auto">
        {rows.map((r, i) => (
          <button
            key={r.href}
            id={'option-' + i}
            role="option"
            aria-selected={i === active}
            tabIndex={-1}
            className="record"
            onClick={() => navigate(r.href)}
          >
            <span>
              <span className="badge">{r.kind}</span> {r.title}
            </span>
            <code>{r.hint}</code>
          </button>
        ))}
      </div>
      {!rows.length && <p role="status">已加载内容中无匹配</p>}
    </div>
  )
}
