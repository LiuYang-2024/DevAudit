# DevAudit M3｜API接口文档

> **状态**：`v0.3-M3-frozen · 已冻结`  
> PROJ-003 DevAudit · 2026-12-25 · `main@f34b53f` · 相对 [M1a API](../m1a/API接口文档.md)（`v0.3-M1a-frozen`）、[M1b API](../m1b/API接口文档.md)（`v0.3-M1b-frozen`）与 [M2 API](../m2/API接口文档.md)（`v0.3-M2-frozen`）的增量接口契约，已按 [M3设计一致性预审与裁决单](M3设计一致性预审与裁决单.md) 正式冻结。依据 `baseline_v0.3` 的 `04`、`06`、`08`、`11`。

**兼容基线**　100% 保留 `OP-01～34` 既有路径、请求语义、响应结构与错误码；**新增 1 个受认证只读端点 `OP-35`**（脱敏 E2E 截图流式预览）。M1a/M1b/M2 旧调用方省略 M3 可选字段时，服务端一律按全关默认处理，零回归。

---

## 一、公共协议与操作变更清单（OP-01～35 · AC-12/18/22）

所有路径统一加前缀 `/api/v1`。继承本机单机安全协议：仅允许回环 `Host`、浏览器 `HttpOnly + SameSite=Strict` 会话 Cookie + 写操作同源 `Origin`，或互斥 CLI `X-DevAudit-Token`。类型约定：`ID` 非空 ASCII（`[a-zA-Z0-9_-]{1,160}`），`S` 非空字符串，`B` 布尔，`I` 正整数，`N` 非负整数，`F` 有限小数，`T` UTC RFC3339，`?` 可省，`~` 可空，`K` 必填 `Idempotency-Key`，`L` 标准分页（`page/page_size`）。严禁未知输入字段与未知查询参数；全出口统一脱敏，**零绝对根路径、零明文凭证/Cookie/Token**。

沿用标准错误码：`400 INVALID_INPUT` / `UNSAFE_PATH_OR_SSRF_BLOCKED` / `PROJECT_POLICY_VIOLATION` / `STRICT_OFFLINE_CONFLICT` / `MUTATING_CONFIRM_REQUIRED`、`401 LOCAL_AUTH_REQUIRED`、`403 ORIGIN_DENIED`、`404 NOT_FOUND`、`409 STATE_CONFLICT` / `SECRET_REAUTH_REQUIRED` / `PLAN_MODIFIED` / `BATCH_VERSION_CONFLICT` / `PAYLOAD_DIGEST_MISMATCH`、`504 UPSTREAM_TIMEOUT`、`500 INTERNAL_ERROR`（零新增非标准错误码）。

| 处理类别 | 操作编号 |
|---|---|
| 原样继承（零变更） | `OP-01`、`05～13`、`19～20`、`23`、`27～31`、`34` |
| 兼容增补（可选字段/枚举扩展） | `OP-02～04`（`linter_config_path`、`linter_enabled`、`frontend_url`、`e2e_config`、`cross_verify_config`）、`OP-14`（`cross_verify` 节点 M3 生效说明）、`OP-15～18`（M3 快照、`cross_verify` D2 清单、`e2e_available`、`ai_usage`）、`OP-21～22`（`deterministic_linter` / `dynamic_playwright` / `cross_verify` 证据与脱敏截图索引）、`OP-24～26`（E2E 探测计划与 `confirm_e2e` 双确认）、`OP-32～33`（`E4`、`m3_metrics`、`cost_comparison`） |
| **本期新增只读端点** | **`OP-35` `GET /batches/{batch_id}/e2e-artifacts/{artifact_id}`** |

---

## 二、项目 M3 配置与路由增量（R03.04 / R06.04 / R05.04 · OP-02～04 / 14）

### 2.1 `OP-02` / `OP-03` / `OP-04`：M3 可选配置字段

- `OP-02 POST /projects`（`K`，`201`）与 `OP-04 PUT /projects/{project_id}/inputs`（`200`）在既有 `Config` 基础上新增 5 个可选字段；`OP-03 GET /projects/{project_id}` 始终在 `config` 中回显（历史项目缺省回显全关默认）：
  - `linter_config_path?: S~ = null`（授权根相对路径，如 `./.importlinter`）
  - `linter_enabled?: B = false`（开启目标项目静态分层检查）
  - `frontend_url?: S~ = null`（可选前端探测根地址，缺省时若开启 E2E 则复用 `base_url`）
  - `e2e_config?: E2EConfig`（默认 `{"enabled": false, "routes": [], "login_flow": null, "capture_screenshots": true, "timeout_sec": 15}`）
  - `cross_verify_config?: CrossVerifyConfig`（默认 `{"enabled": false, "independent_prompt": true, "max_candidates": 16}`）
- 校验规则：
  - `linter_enabled=true` 且（`mode == "blackbox"` 或 `source_dir == null`）→ `400 PROJECT_POLICY_VIOLATION`；
  - `linter_enabled=true` 且 `linter_config_path == null` → `400 INVALID_INPUT`；路径非法/逃逸/敏感目录 → `400 UNSAFE_PATH_OR_SSRF_BLOCKED`；
  - `e2e_config.enabled=true` 且 `mode == "static_only"` → `400 PROJECT_POLICY_VIOLATION`；
  - `e2e_config.enabled=true` 且 `environment == "prod"` 且 `login_flow != null` → `400 PROJECT_POLICY_VIOLATION`；
  - `frontend_url` 非回环或命中敏感地址 → `400 UNSAFE_PATH_OR_SSRF_BLOCKED`（`strict_offline=true` 时返 `400 STRICT_OFFLINE_CONFLICT`）；
  - `cross_verify_config.enabled=true` 且 `ai_provider_mode == "disabled"` → `400 PROJECT_POLICY_VIOLATION`；`strict_offline=true` 且 `cross_verify` 路由指向非 `declared_strict_local` 模型 → `400 STRICT_OFFLINE_CONFLICT`。
- 请求增量片段示例（合法 JSON）：

```json
{
  "linter_config_path": "./.importlinter",
  "linter_enabled": true,
  "frontend_url": "http://127.0.0.1:8000",
  "e2e_config": {
    "enabled": true,
    "routes": [
      {
        "path": "/ui/login",
        "label": "登录页",
        "requires_auth": false,
        "role": "anonymous",
        "expected_text": "登录"
      },
      {
        "path": "/ui/reports",
        "label": "报表列表",
        "requires_auth": true,
        "role": "normal_user",
        "expected_text": "报表"
      }
    ],
    "login_flow": {
      "login_path": "/ui/login",
      "account_label": "demo_normal",
      "role": "normal_user",
      "username_selector": "#login-user",
      "pass_field_selector": "#login-pass",
      "submit_selector": "#login-submit",
      "success_path_prefix": "/ui/reports"
    },
    "capture_screenshots": true,
    "timeout_sec": 15
  },
  "cross_verify_config": {
    "enabled": true,
    "independent_prompt": true,
    "max_candidates": 16
  }
}
```

### 2.2 `OP-14 PUT /ai-routing`：`cross_verify` 节点 M3 规则

- 保持既有四键结构（`embedding` / `alignment` / `test_gen` / `cross_verify`）与 `expected_revision` 乐观锁不变。
- 支持为 `cross_verify` 绑定独立模型（`byom_api` / 受管 `local_cli_agent` / `http_mcp_agent`）、留 `null` 继承项目主模型（采用独立反证 Prompt），或显式绑定 `disabled` 配置以单批关闭交叉验证；`strict_offline=true` 时拒收非 `declared_strict_local` 绑定（`400 STRICT_OFFLINE_CONFLICT`）。

---

## 三、批次隐私预览、详情与 D1 证据增量（OP-15～18 / 21～22）

### 3.1 `OP-15` / `OP-16` / `OP-17` / `OP-18` 兼容增补

- **`OP-15 POST /projects/{project_id}/batches`（`K`，`202`）**：冻结 `linter_enabled`、`linter_config_path`、`frontend_url`、`e2e_config`、`cross_verify_config` 至 `input_snapshot_json` 与 `experiment_snapshot_json`。
- **`OP-16 GET /batches/{batch_id}/privacy-preview`**：
  - 开启 `cross_verify_config.enabled=true` 且 `cross_verify` 解析到非本机模型/Agent 时，`receivers[]` 必列出该接收方且其 `nodes` 包含 `"cross_verify"`；对应独立复核包完整纳入 `payload` 与 `payload_digest`；
  - 若 `linter_enabled=true` 且分层摘要纳入上下文，`categories` 追加 `"linter_summary"`（脱敏相对路径）。
- **`OP-17 POST /batches/{batch_id}/privacy-consent`（`K`，`202`）**：选 `fallback_deterministic` 时外部 `alignment` 与 `cross_verify` 出站均为 `0`，不阻断确定性分层检查与已核准 Playwright E2E。
- **`OP-18 GET /batches/{batch_id}`**：在 `BatchDetail` 基础上追加可选只读字段：
  - `m3_config?: {linter_enabled: B, e2e_enabled: B, cross_verify_enabled: B}`
  - `e2e_available?: B`（当前环境 Playwright 与 Chromium 是否就绪）
  - `ai_usage?: {total_calls: N, cross_verify_calls: N, prompt_tokens: N~, completion_tokens: N~, total_tokens: N~, token_source: "provider_usage"|"unavailable"}~`

### 3.2 `OP-21` / `OP-22`：分层证据、E2E 脱敏截图与交叉验证详情

- `OP-21 GET /batches/{batch_id}/findings`：`evidence_source` 枚举覆盖 `'deterministic_linter'`、`'dynamic_playwright'` 与 `'cross_verify'`（其中 `'cross_verify'` 在应用与 DB 层双重封顶为 `needs_human_review` / `insufficient_evidence`）。
- `OP-22 GET /findings/{finding_id}` 保留既有全部字段，追加三个可选只读字段（未涉及时省略或 `null`）：
  - `linter_evidence?: LinterEvidence~`（`AC-12` 违规契约、导入链、精确文件与行号、语句摘录、`ignored_imports_count`）
  - `e2e_evidence?: E2EEvidence~`（`AC-22` 探针信息、脱敏控制台/页面/网络错误摘要、脱敏截图清单 `screenshots[]`）
  - `cross_verify?: CrossVerifySummary~`（`AC-18` `status: "consensus"|"challenged"|"supplemented"|"conflict"`、`conflict_detected: B`、`opinions[]`）

`OP-22` M3 响应增量片段示例（合法 JSON）：

```json
{
  "finding_id": "f_e2e_01",
  "evidence_source": "dynamic_playwright",
  "verdict": "fail_confirmed",
  "linter_evidence": null,
  "e2e_evidence": {
    "probe_id": "e2e_login_normal_user",
    "kind": "login_check",
    "route_path": "/ui/login",
    "role": "normal_user",
    "defect_types": [
      "login_failed",
      "api_request_failed"
    ],
    "console_errors": [
      "Login failed with status 500"
    ],
    "page_errors": [],
    "failed_requests": [
      {
        "method": "POST",
        "path": "/ui/login",
        "status": 500
      }
    ],
    "screenshots": [
      {
        "artifact_id": "art_01",
        "route_path": "/ui/login",
        "preview_url": "/api/v1/batches/b1/e2e-artifacts/art_01",
        "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
        "width": 1280,
        "height": 720,
        "redacted": true,
        "purged": false
      }
    ],
    "purged": false
  },
  "cross_verify": {
    "status": "conflict",
    "conflict_detected": true,
    "opinions": [
      {
        "node_type": "cross_verify",
        "model": "gemini-2.5-pro",
        "stance": "challenge",
        "category": "impl_defect",
        "severity": "High",
        "evidence_verified": true,
        "rationale": "独立复核提示需结合后端登录接口 500 日志核对会话签发逻辑",
        "citations": [
          {
            "kind": "code",
            "operation": "POST /ui/login",
            "file": "ui_e2e.py",
            "line": 24,
            "quote": "login_submit"
          }
        ]
      }
    ]
  }
}
```

---

## 四、P5 动态核准与 E2E 计划扩展（OP-24 / 25 / 26 · AC-22）

### 4.1 `OP-24 GET /batches/{batch_id}/test-cases`

在既有 `Plan`（含 `fuzz`）基础上新增可选 `e2e?: E2EPlanSummary`：

```json
{
  "batch_id": "b1",
  "version": 4,
  "plan_revision": 1,
  "plan_digest": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "e2e": {
    "available": true,
    "enabled": false,
    "target_url": "http://127.0.0.1:8000",
    "max_probes": 10,
    "e2e_digest": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "reason": null,
    "probes": [
      {
        "probe_id": "e2e_login_normal_user",
        "kind": "login_check",
        "label": "登录主流程验证（normal_user）",
        "path": "/ui/login",
        "role": "normal_user",
        "is_mutating": false,
        "selected": false
      },
      {
        "probe_id": "e2e_route_ui_reports",
        "kind": "route_render",
        "label": "报表列表页渲染（normal_user）",
        "path": "/ui/reports",
        "role": "normal_user",
        "is_mutating": false,
        "selected": false
      }
    ]
  }
}
```

> 若环境未安装 Playwright 或 Chromium，`available: false`、`enabled: false`、`reason` 返回清晰安装指引且不影响既有 `cases` 与 `fuzz`。

### 4.2 `OP-25 PUT /batches/{batch_id}/test-cases`（`K`，`200`）与 `OP-26 POST /batches/{batch_id}/resume`（`K`，`202`）

- `OP-25` 新增可选字段 `e2e_enabled?: B = false` 与 `e2e_probe_ids?: ID[]`（为空或省略表示不勾选 E2E；开启时须 `e2e.available=true` 且选中探针均属候选列表，否则返 `400 PROJECT_POLICY_VIOLATION` / `INVALID_INPUT`；保存后 `e2e_plan` 并入 `plan_digest` 并递增 `plan_revision`）。
- `OP-26` 新增可选字段 `confirm_e2e?: B = false`：
  - `action == "static_only_report"` 时若 `confirm_e2e=true` → `409 PLAN_MODIFIED`；
  - `action == "run_dynamic"` 时强制校验 `confirm_e2e == e2e_plan.enabled`（不符返 `409 PLAN_MODIFIED`）；缺依赖角色内存凭证返 `409 SECRET_REAUTH_REQUIRED`（含 `scope: "target"`, `roles: [...]`），预检失败零出站、不改状态。

---

## 五、新增只读接口：`OP-35` E2E 脱敏截图预览（AC-22）

### `OP-35 GET /batches/{batch_id}/e2e-artifacts/{artifact_id}`

- **用途**：以受限只读方式向当前本地已认证管理员预览某批次 Playwright E2E 产出的脱敏 PNG 截图。
- **鉴权与安全边界**：
  - 经过与 `/api/v1/*` 相同的 `Gate` 校验（仅回环 `Host` + 有效会话 Cookie 或 `X-DevAudit-Token`，绝不通过无鉴权静态路径暴露）；
  - 校验路径参数 `batch_id` 与 `artifact_id` 符合 `ID` 正则；
  - 校验工作区 → 项目 → 批次 → `e2e_artifacts` 归属链，校验 `rel_path` 规范解析位于 `<artifacts_root>` 内且非符号链接，核对文件真实字节 SHA-256 与库中 `e2e_artifacts.sha256` 一致。
- **响应**：
  - `200 OK`：`Content-Type: image/png`、`Content-Disposition: inline; filename="{artifact_id}.png"`、`X-Content-Type-Options: nosniff`、`Cache-Control: no-store`、`Referrer-Policy: no-referrer`、`Content-Security-Policy: default-src 'none'; sandbox`；
  - `401 LOCAL_AUTH_REQUIRED`：未认证或会话失效；
  - `403 ORIGIN_DENIED`：非法 `Host`；
  - `404 NOT_FOUND`：资源不存在、跨工作区/跨批次越权、文件已随 `devaudit purge` 清理（`purged=1`）或校验失败。

---

## 六、靶场消融评估增量：`E4` 与性价比量化（R08.02 · OP-32 / 33）

### 6.1 `OP-32 POST /eval/runs`（`K`，`202`）

- `experiment` 枚举扩展为：`E0-static | E0 | E1 | E1b | E2 | E3 | E4`。
- `E4` 启用全量选项 C（`E3` + 目标分层检查 `CP-05` + Playwright 教学前端 E2E + 多 Agent `cross_verify`），强制复用 D2 与 P5（含 `confirm_fuzz` + `confirm_e2e`）门禁。

```json
{
  "suite": "demo-report-app",
  "experiment": "E4",
  "ai_profile_id": "m1",
  "strict_offline": false
}
```

### 6.2 `OP-33 GET /eval/runs`（`L`）

- 查询参数 `experiment` 扩展支持 `E4`。
- `Run` 响应保持全部既有字段（`metrics`、`common_metrics`、`breakdown`、`common_breakdown`、`m2_metrics`、`m2_breakdown`、`security_pass`、`security_details`、`stage_durations_ms`、`experiment_snapshot_json`），新增可选字段（仅 `E4` 返回，旧实验省略或 `null`）：
  - `m3_metrics?: M3Metrics~` 与 `m3_breakdown?: Record<M3MetricKey, {numerator:N, denominator:N}>~`
  - `cost_comparison?: CostComparison~`（Token、调用次数与增量单位消耗，缺省/零分母为 `null`，严禁综合分）

`Run` 增量片段示例（合法 JSON）：

```json
{
  "run_id": "r_e4_01",
  "experiment": "E4",
  "comparable": true,
  "stage_durations_ms": {
    "static_ms": 180,
    "linter_ms": 22,
    "rag_ms": 34,
    "graph_ms": 28,
    "ai_ms": 1420,
    "cross_verify_ms": 760,
    "human_wait_ms": 3100,
    "dynamic_ms": 1950,
    "e2e_ms": 1240
  },
  "m3_metrics": {
    "layer_violation_recall": 1.0,
    "e2e_defect_capture_rate": 1.0,
    "cross_verify_conflict_recall": 1.0,
    "cross_verify_cap_compliance_rate": 1.0
  },
  "m3_breakdown": {
    "layer_violation_recall": { "numerator": 1, "denominator": 1 },
    "e2e_defect_capture_rate": { "numerator": 1, "denominator": 1 },
    "cross_verify_conflict_recall": { "numerator": 1, "denominator": 1 },
    "cross_verify_cap_compliance_rate": { "numerator": 1, "denominator": 1 }
  },
  "cost_comparison": {
    "total_ai_calls": 2,
    "alignment_calls": 1,
    "cross_verify_calls": 1,
    "prompt_tokens": 1840,
    "completion_tokens": 620,
    "total_tokens": 2460,
    "token_source": "provider_usage",
    "tokens_per_extra_finding": 820.0
  }
}
```
