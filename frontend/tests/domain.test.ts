import test from 'node:test'
import assert from 'node:assert/strict'
import {
  applyCorrections,
  capabilities,
  conflicts,
  delivery,
  draft,
  loopback,
  passed,
  profileBody,
  profileForm,
  serialize,
  validate,
} from '../src/domain.ts'
import type { Config, Profile, ProfileInput } from '../src/types.ts'

const local: ProfileInput = {
  label: 'model',
  provider_mode: 'byom_api',
  preset_type: 'ollama',
  base_url: 'http://127.0.0.1:11434',
  declared_strict_local: true,
  secret_ref: null,
}
const full: Config = {
  name: 'demo',
  mode: 'whitebox',
  environment: 'local',
  version_ref: 'v1',
  source_dir: './源码/服务',
  openapi_ref: './docs/规范.json',
  contract_rules_path: './规则.md',
  requirements_path: './req.md',
  arch_doc_path: './arch.md',
  test_records_path: './records.txt',
  exclude_globs: ['x/**'],
  base_url: 'http://localhost:8000',
  auth_profiles: [
    { role: 'reader', type: 'bearer', secret_ref: 'r1' },
    { role: 'admin', type: 'api_key_header', header_name: 'X-Key', secret_ref: 'r2' },
  ],
  sample_vars: { id: '1' },
  scoped_samples: [{ method: 'GET', path: '/reports/{id}', param_name: 'id', value: '2' }],
  allowed_methods: ['GET'],
  ai_provider_mode: 'byom_api',
  ai_profile_id: 'm1',
}
const strict = { ...full, strict_offline: true }
test('离线 1 · 平台与目标仅允许明确回环地址', () => {
  for (const host of ['127.0.0.1', '[::1]', 'localhost']) assert.ok(loopback('http://' + host + ':80/'))
  for (const host of [
    'localhost.invalid',
    '127.1',
    '127.0.0.1@remote.invalid',
    'localhost?x=1',
    'localhost#x',
    '127.0.0.2',
    '0x7f000001',
    '[::ffff:127.0.0.1]',
  ])
    assert.ok(!loopback('http://' + host))
})
test('离线 2 · 回环模型须手动声明无云转发', () => {
  assert.deepEqual(conflicts(strict, local), [])
  for (const p of [
    undefined,
    { ...local, declared_strict_local: false },
    { ...local, base_url: 'https://example.invalid' },
  ]) {
    const issues = conflicts(strict, p)
    assert.deepEqual(
      issues.map((i) => i.field),
      ['ai_profile_id'],
    )
    const next = applyCorrections(strict, issues)
    assert.equal(next.strict_offline, true)
    assert.equal(next.ai_provider_mode, 'disabled')
    assert.equal(next.ai_profile_id, null)
  }
})
test('离线 3 · 黑白盒阻止局域网和公网，修正只清目标', () => {
  for (const mode of ['whitebox', 'blackbox'] as const)
    for (const base_url of ['http://192.168.1.1', 'https://example.invalid']) {
      const c = { ...strict, mode, base_url, confirm_remote: true }
      const issues = conflicts(c, local)
      assert.deepEqual(
        issues.map((i) => i.field),
        ['base_url'],
      )
      assert.deepEqual(applyCorrections(c, issues), { ...c, base_url: '', confirm_remote: false })
    }
})
test('离线 4 · CLI、MCP、代理及外部模型禁用', () => {
  for (const ai_provider_mode of ['local_cli_agent', 'http_mcp_agent', 'proxy'] as const)
    assert.ok(conflicts({ ...strict, ai_provider_mode }, local).length)
})
test('离线 5 · 声明契约仅允许本地文件，白盒和黑盒保留回环运行契约探测', () => {
  const file: Config = {
    ...strict,
    ai_provider_mode: 'disabled',
    ai_profile_id: null,
    openapi_ref: './openapi.yaml',
  }
  const targets = ['http://localhost:8000', 'https://127.0.0.1', 'http://[::1]']
  for (const mode of ['whitebox', 'blackbox', 'static_only'] as const) {
    for (const base_url of targets) {
      const c = { ...file, mode, base_url }
      assert.deepEqual(validate(c, [], []), [])
      assert.equal(serialize(c).base_url, mode === 'static_only' ? undefined : base_url)
    }
    for (const root of [...targets, 'https://example.invalid']) {
      const c = { ...file, mode, openapi_ref: root + '/openapi.json' }
      const issues = conflicts(c)
      assert.deepEqual(
        issues.map((i) => i.field),
        ['openapi_ref'],
      )
      assert.deepEqual(validate(c, [], []), issues)
      assert.deepEqual(applyCorrections(c, issues), { ...c, openapi_ref: '' })
      assert.ok(!capabilities(c, true, true).can.includes('接口契约核对'))
      const online = { ...c, strict_offline: false }
      assert.equal(conflicts(online).length, mode === 'static_only' ? 1 : 0)
    }
  }
})
const ability = (patch: Partial<Config>, build = true) =>
  capabilities({ ...full, ...patch }, build, true)
test('能力 1 · 白盒完整仍需动态与双匹配', () => assert.match(ability({}).ceiling, /双匹配/))
test('能力 2 · 缺指纹', () => assert.match(ability({}, false).ceiling, /有条件/))
test('能力 3 · 缺 OpenAPI', () => assert.match(ability({ openapi_ref: null }).gaps.join(), /OpenAPI/))
test('能力 4 · 缺需求', () => assert.equal(ability({ requirements_path: null }).ceiling, '暂无法判断'))
test('能力 5 · 完整黑盒', () =>
  assert.match(ability({ mode: 'blackbox' }).untested.join(), /无源码定位/))
test('能力 6 · 缺角色不阻断其他角色', () =>
  assert.match(ability({ auth_profiles: [] }).untested.join(), /SKIPPED_MISSING_CRED/))
test('能力 7 · 纯静态与离线纯规则分别推演', () => {
  const result = ability({ mode: 'static_only' })
  assert.match(result.untested.join(), /零动态/)
  assert.doesNotMatch(result.can.join(), /执行接口验证/)
  for (const mode of ['whitebox', 'blackbox'] as const) {
    const r = ability({ mode, strict_offline: true, ai_provider_mode: 'disabled', ai_profile_id: null })
    assert.match(r.can.join(), /确定性/)
    assert.match(r.untested.join(), /跳过 AI/)
  }
})
test('OP-03→04 保留全部路径别名、样本和角色，显式清空可选字段', () => {
  const input = draft(full)
  assert.deepEqual(serialize(input), input)
  assert.equal(input.strong_build_check, false)
  assert.ok(!('arch_doc_path' in serialize({ ...input, arch_doc_path: '' })))
  assert.ok(!('source_dir' in serialize({ ...input, mode: 'blackbox' })))
  const s = serialize({ ...input, mode: 'static_only', ai_provider_mode: 'disabled' })
  for (const key of ['base_url', 'allowed_methods', 'sample_vars', 'scoped_samples', 'auth_profiles'])
    assert.ok(!(key in s))
  assert.equal(s.ai_profile_id, null)
  assert.deepEqual(
    serialize({ ...input, environment: 'prod', allowed_methods: ['GET', 'POST'] }).allowed_methods,
    ['GET'],
  )
})
test('样本同名、限定三元组重复时定位行', () => {
  const issues = validate(
    { ...full, scoped_samples: [...full.scoped_samples!, ...full.scoped_samples!] },
    [
      { name: 'x', value: '1' },
      { name: 'x', value: '2' },
    ],
    [],
  )
  assert.ok(issues.some((i) => i.field === 'sample1'))
  assert.ok(issues.some((i) => i.field === 'scope1'))
})
test('OP-10 不回传掩码，免鉴权保留 null，禁用只传适用字段', () => {
  const profile: Profile = {
    id: 'm1',
    label: 'm',
    provider_mode: 'byom_api',
    base_url: local.base_url,
    secret_mask: '***',
    last_check_at: null,
    last_check_status: null,
    capability_tags: [],
  }
  assert.deepEqual(profileBody({ ...profileForm(profile), label: 'new' }, profile), { label: 'new' })
  assert.equal(profileBody(local).secret_ref, null)
  assert.deepEqual(Object.keys(profileBody({ ...local, provider_mode: 'disabled' })).sort(), [
    'is_default',
    'label',
    'provider_mode',
  ])
})
test('OP-13 响应结构失败不能误报通过，未知建议降级', () => {
  assert.equal(
    passed({
      status: 'failed',
      latency_ms: 16,
      json_valid: false,
      capability_tags: [],
      error_code: 'INVALID_MODEL_JSON',
    }),
    false,
  )
  for (const key of [null, 'unknown', 'constructor']) assert.equal(delivery(key)[1], '暂无法判断')
})
