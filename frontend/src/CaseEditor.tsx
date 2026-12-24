import { Fragment } from 'react'
import type { Case } from './types.ts'
import { paramNames, paramState, type Draft } from './planState.ts'

export function CaseEditor({
  item: c,
  draft: d,
  edit,
  disabled,
}: {
  item: Case
  draft: Draft
  edit: (d: Draft) => void
  disabled: boolean
}) {
  const state = paramState(c, d)
  const original = JSON.stringify(c.original_expected, null, 2)
  const names = paramNames(c)
  const missing = names.find((name) => !Object.hasOwn(d.params, name) || !d.params[name].trim())
  return (
    <fieldset disabled={disabled} className="stack">
      <div>
        <h2>
          {c.method} {c.path}
        </h2>
        <p>
          {c.case_id} · {c.role} · 关联需求版本 {c.linked_req_version}
        </p>
      </div>
      <div>
        <h3 className="mb-2">脱敏 YAML · 只读</h3>
        <pre className="paper" tabIndex={0}>
          {c.yaml_raw.split(/^(\s*[\w.-]+:)/gm).map((part, i) =>
            i % 2 ? (
              <strong key={i} className="yaml-key">
                {part}
              </strong>
            ) : (
              <Fragment key={i}>{part}</Fragment>
            ),
          )}
        </pre>
      </div>
      <div className="stack">
        <div className="row">
          <h3>路径参数</h3>
          <span className={'badge ' + (state === 'missing' ? 'missing' : '')}>
            {state} ·{' '}
            {
              {
                missing: '缺参',
                not_applicable: '无路径参数',
                provided_unverified: '已填写，未核验',
                verified_precondition: '前置条件已核验',
              }[state]
            }
          </span>
        </div>
        {names.map((name, i) => (
          <label key={name}>
            {name}
            <input
              id={(missing ? missing === name : !i) ? 'param' : undefined}
              autoComplete="off"
              value={Object.hasOwn(d.params, name) ? d.params[name] : ''}
              onChange={(e) => edit({ ...d, params: { ...d.params, [name]: e.target.value } })}
            />
          </label>
        ))}
        {state === 'missing' && (
          <p className="missing">请补齐参数或取消选择，缺参未测记为 SKIPPED_MISSING_PARAM。</p>
        )}
      </div>
      <div className="fields">
        <div>
          <h3>原预期 · 只读</h3>
          <pre className="paper mt-2">{original}</pre>
        </div>
        <div className="stack">
          <label className="check">
            <input
              type="checkbox"
              checked={d.expected !== null}
              onChange={(e) =>
                edit({ ...d, expected: e.target.checked ? original : null, reason: '' })
              }
            />
            自定义预期
          </label>
          {d.expected !== null ? (
            <label>
              状态码与响应体断言 JSON
              <textarea
                id="custom"
                className="font-mono"
                rows={8}
                value={d.expected}
                onChange={(e) => edit({ ...d, expected: e.target.value })}
                spellCheck={false}
              />
            </label>
          ) : (
            <p>沿用原预期</p>
          )}
        </div>
      </div>
      {d.expected !== null && (
        <>
          <p>
            expected_statuses 必填。可选
            content_type、json_path、body_contains、body_not_contains，所有声明必须同时满足。
          </p>
          <label>
            修改原因 *
            <textarea
              id="reason"
              value={d.reason}
              onChange={(e) => edit({ ...d, reason: e.target.value })}
            />
          </label>
        </>
      )}
      <p>
        已保存覆盖 · {c.overrides_requirement_expectation ? '是' : '否'} · {c.overridden_by ?? '—'}{' '}
        · {c.overridden_at ?? '—'}
      </p>
      <p>只声明状态码时仅验证 HTTP 状态码。自定义通过只记 PASSED_CUSTOM，不改变原需求判定。</p>
    </fieldset>
  )
}
