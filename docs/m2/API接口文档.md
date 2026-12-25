# DevAudit M2｜API接口文档

> **状态**：`v0.3-M2-frozen · 已冻结`  
> PROJ-003 DevAudit · 2026-12-25 · `main@704db82` · 相对 [M1a API](../m1a/API接口文档.md)（`v0.3-M1a-frozen`）与 [M1b API](../m1b/API接口文档.md)（`v0.3-M1b-frozen`）的增量接口契约，已按 [M2设计一致性预审与裁决单](M2设计一致性预审与裁决单.md) 正式冻结。依据 `baseline_v0.3` 的 `04`、`06`、`08`、`11`。

**兼容基线**　保留 `OP-01～30` 与 `OP-32～34` 既有行为与响应语义；**开放预留接口 `OP-31`**，零新增编号。M1a/M1b 旧调用方省略 `retrieval_config` 时服务端按全关默认处理，100% 零回归。

---

## 一、公共协议与操作变更清单（OP-01～34 · AC-13/14）

所有路径统一加前缀 `/api/v1`。继承 M1a/M1b 本地单机安全协议：仅本机回环 `Host`、浏览器会话 Cookie + 写操作同源 `Origin`，或互斥 CLI `X-DevAudit-Token`。类型约定：`ID` 非空 ASCII（`[a-zA-Z0-9_-]{1,160}`），`S` 非空字符串，`B` 布尔，`I` 正整数，`N` 非负整数，`F` 0～1 有限小数，`T` UTC RFC3339，`?` 可省，`~` 可空，`K` 必填 `Idempotency-Key`，`L` 标准分页（`page/page_size`）。严格禁止未知输入字段与未知查询参数；全出口统一脱敏，**零绝对根路径、零明文凭证**。

沿用标准错误码：`400 INVALID_INPUT` / `UNSAFE_PATH_OR_SSRF_BLOCKED` / `PROJECT_POLICY_VIOLATION` / `STRICT_OFFLINE_CONFLICT`、`401 LOCAL_AUTH_REQUIRED`、`403 ORIGIN_DENIED`、`404 NOT_FOUND`、`409 STATE_CONFLICT` / `SECRET_REAUTH_REQUIRED` / `PLAN_MODIFIED` / `BATCH_VERSION_CONFLICT` / `PAYLOAD_DIGEST_MISMATCH`、`504 UPSTREAM_TIMEOUT`、`500 INTERNAL_ERROR`。

| 处理类别 | 操作编号 |
|---|---|
| 原样继承（零变更） | `OP-01`、`05～13`、`19～21`、`23～30`、`34` |
| 兼容增补（可选字段/枚举扩展） | `OP-02～04`（`retrieval_config`）、`OP-14`（`embedding` 节点校验）、`OP-15～18`（RAG 载荷/摘要与 `graph_ready`）、`OP-22`（`retrieved_chunks` 与 `graph_node_id`）、`OP-32～33`（`E2`/`E3` 与 `m2_metrics`） |
| **本期开放预留** | **`OP-31` `GET /batches/{batch_id}/graph`** |

---

## 二、项目检索配置与路由增量（R04.01 · OP-02～04 / 14 · AC-13）

### 2.1 `OP-02` / `OP-03` / `OP-04`：`Config.retrieval_config`

- `OP-02 POST /projects`（`K`，`201`）与 `OP-04 PUT /projects/{project_id}/inputs`（`200`，全量 `Config`）新增可选对象 `retrieval_config`；`OP-03 GET /projects/{project_id}` 始终在 `config.retrieval_config` 中回显当前值（历史项目缺省时回显全关默认）。
- `retrieval_config` 结构：
  - `code_rag_enabled?: B=false`（开启 AST 语义分块与需求↔代码检索）
  - `graph_rag_enabled?: B=false`（开启 `SQLite + NetworkX` 跨层关系图谱与断链定位）
  - `top_k?: I=5`（范围 `1..20`，每条需求最多召回分块数）
- 校验规则：
  - `mode == "blackbox"` 或 `source_dir == null` 时若 `code_rag_enabled=true` → `400 PROJECT_POLICY_VIOLATION`（无源码可分块）；
  - `strict_offline == true` 且项目既有 `ai_routing.embedding` 指向非 `declared_strict_local` 模型 → `400 STRICT_OFFLINE_CONFLICT`（附 `suggestion`：将 `embedding` 路由改回本机或禁用以回退纯本地词法检索）。
- 请求增量片段示例（合法 JSON）：

```json
{
  "retrieval_config": {
    "code_rag_enabled": true,
    "graph_rag_enabled": true,
    "top_k": 5
  }
}
```

### 2.2 `OP-14 PUT /ai-routing`：`embedding` 节点 M2 生效规则

- 保持原四键请求/响应结构（`embedding` / `alignment` / `test_gen` / `cross_verify`）与乐观锁 `expected_revision` 不变。
- M2 增量规则：
  - `routes.embedding` 仅接受 `null`（继承/未单独指定）、`provider_mode == "disabled"` 配置，或 `provider_mode == "byom_api"` 配置；绑定 `local_cli_agent` / `http_mcp_agent` 返 `400 INVALID_INPUT`；
  - `strict_offline == true` 时绑定非 `declared_strict_local` 的 `byom_api` 返 `400 STRICT_OFFLINE_CONFLICT`；
  - 当项目开启 `code_rag_enabled=true` 且 `embedding` 解析为有效 `byom_api` 时，响应 `active_nodes` 纳入 `"embedding"`（否则仍仅由本地词法/AST 检索引擎执行，不纳入 `active_nodes`）。

---

## 三、批次快照、隐私预览与 D1 证据联动（R04.01/04.02 · OP-15～18 / 22 · AC-13/14）

### 3.1 `OP-15` / `OP-16` / `OP-17` / `OP-18` 兼容增补

- **`OP-15 POST /projects/{project_id}/batches`（`K`，`202`）**：冻结 `retrieval_config` 至 `input_snapshot_json` 与 `experiment_snapshot_json`。
- **`OP-16 GET /batches/{batch_id}/privacy-preview`**（`L`，`include_payload?: B=false`，`download?: B=false`）：
  - 若 `code_rag_enabled=true` 且有脱敏代码分块进入外部模型上下文，`categories` 增 `"code_chunk"`；
  - 若 `embedding` 节点指向非本机 `byom_api`，`receivers[]` 必列该接收方（含 `nodes` 包含 `"embedding"`），且待向量化的脱敏分块包完整进入 `payload` 与 `payload_digest`；未获 `OP-17` `allow_once` 前外部 `embedding` 出站请求数为 `0`。
- **`OP-17 POST /batches/{batch_id}/privacy-consent`**（`K`，`202`）：沿用 `expected_version` + `payload_digest` 校验；选 `fallback_deterministic` 时零外部模型与零外部 `embedding` 调用，完整保留本地词法 RAG 与确定性 GraphRAG。
- **`OP-18 GET /batches/{batch_id}`**：在原 `BatchDetail` 基础上追加可选只读字段：
  - `retrieval_config?: RetrievalConfigSnapshot`（含 `code_rag_enabled`、`graph_rag_enabled`、`top_k`、`retrieval_mode`）
  - `graph_ready?: B`（该批次 `batch_graphs` 快照是否已就绪可读）

### 3.2 `OP-22 GET /findings/{finding_id}`：D1 证据详情增量

保留全部既有字段（含 `locations[]`、`attempts_summary`、`reviews`），追加两个向后兼容可选字段：

- `retrieved_chunks?: RetrievedChunk[]`（脱敏 RAG 命中片段；历史批次或未启用时省略或 `[]`）；
- `graph_node_id?: ID~`（在 `OP-31` 中对应的节点 ID，如 `"fnd:f1"`；未启用图谱为 `null`）。

响应增量片段示例（合法 JSON）：

```json
{
  "finding_id": "f1",
  "graph_node_id": "fnd:f1",
  "retrieved_chunks": [
    {
      "chunk_id": "chk_01",
      "file_path": "api/report.py",
      "symbol_name": "api.report.export_report",
      "chunk_kind": "route_handler",
      "start_line": 23,
      "end_line": 25,
      "score": 0.9125,
      "match_mode": "lexical_ast",
      "summary": "def export_report(user: str = Depends(logged_in)):",
      "purged": false
    }
  ]
}
```

> 若批次已执行 `devaudit purge`，`retrieved_chunks[*].summary` 返回 `null` 且 `purged: true`。

---

## 四、开放预留接口：`OP-31` 轻量关系图谱与断链查询（R04.02 · AC-14）

### `OP-31 GET /batches/{batch_id}/graph`

- **权限与安全**：校验本机认证 + 工作区 → 项目 → 批次归属（越权或不存在返 `404 NOT_FOUND`）；严格只读无副作用；全字段过统一脱敏器，零绝对根路径与零密钥。
- **查询参数**（均为可选，拒绝未知参数 `400 INVALID_INPUT`）：
  - `kind?: NodeKind` — 限定节点类型，枚举：`requirement | openapi_op | code_route | code_symbol | test_case | finding`
  - `only_broken?: B=false` — 仅接受 `"true"` / `"false"`；为 `true` 时仅返回参与断链的节点、关联边与 `broken_links`
  - `req_id?: S` — 按需求编号过滤对应子图（如 `REQ-003`）
- **未启用 / 未就绪 / 异常语义（见裁决点 `M2-D5`）**：
  - 批次为 `DRAFT` 等非法前驱态 → `409 STATE_CONFLICT`；
  - 未启用图谱（`graph_rag_enabled=false` 或历史 M1a/M1b 批次）、`STATIC_SCANNING` 构建中、或图谱生成前即 `CANCELLED`/`FAILED` → 返回 **`200`**，`graph_ready: false`，`nodes: []`，`edges: []`，`broken_links: []`，并给出清晰脱敏 `reason`（如 `"本批次未启用轻量图谱"` / `"静态扫描进行中，图谱尚未就绪"`）；
  - 已完成构图（含终态冻结或已 `purge` 批次）→ 返回 **`200`**，`graph_ready: true`；若已清理则 `purged: true` 且节点 `snippet: null`。

- **响应结构（`200` 完整示例，合法 JSON）**：

```json
{
  "batch_id": "b1",
  "graph_ready": true,
  "purged": false,
  "reason": null,
  "retrieval_config": {
    "code_rag_enabled": true,
    "graph_rag_enabled": true,
    "top_k": 5,
    "retrieval_mode": "lexical_ast"
  },
  "nodes": [
    {
      "id": "req:REQ-003",
      "kind": "requirement",
      "label": "REQ-003 · 仅管理员可导出报表",
      "req_id": "REQ-003",
      "location_ref": "docs/requirements.md",
      "snippet": "仅管理员可导出报表，普通用户应收到 403",
      "has_broken_link": true,
      "finding_id": null,
      "meta": {
        "scope": "current",
        "role": "admin"
      }
    },
    {
      "id": "op:GET /reports/export",
      "kind": "openapi_op",
      "label": "GET /reports/export",
      "req_id": "REQ-003",
      "location_ref": "GET /reports/export",
      "snippet": "responses: [200]",
      "has_broken_link": false,
      "finding_id": null,
      "meta": {
        "method": "GET",
        "path": "/reports/export",
        "has_403": false
      }
    },
    {
      "id": "route:api/report.py:export_report",
      "kind": "code_route",
      "label": "GET /reports/export · export_report",
      "req_id": "REQ-003",
      "location_ref": "api/report.py:23-25",
      "snippet": "def export_report(user: str = Depends(logged_in)):",
      "has_broken_link": true,
      "finding_id": null,
      "meta": {
        "method": "GET",
        "path": "/reports/export",
        "symbol": "export_report"
      }
    },
    {
      "id": "fnd:f_cp03",
      "kind": "finding",
      "label": "历史正反例核对 · insufficient_evidence",
      "req_id": "REQ-003",
      "location_ref": "tests/test_report.md#TC-05",
      "snippet": "历史允许或拒绝样本缺失",
      "has_broken_link": true,
      "finding_id": "f_cp03",
      "meta": {
        "checkpoint_id": "CP-03",
        "category": "test_insufficient",
        "verdict": "insufficient_evidence",
        "evidence_source": "deterministic_md_diff"
      }
    }
  ],
  "edges": [
    {
      "id": "e:1",
      "source": "req:REQ-003",
      "target": "op:GET /reports/export",
      "relation": "DECLARES_OP",
      "origin": "deterministic",
      "score": null,
      "chunk_id": null
    },
    {
      "id": "e:2",
      "source": "op:GET /reports/export",
      "target": "route:api/report.py:export_report",
      "relation": "IMPLEMENTS_OP",
      "origin": "deterministic",
      "score": null,
      "chunk_id": null
    },
    {
      "id": "e:3",
      "source": "req:REQ-003",
      "target": "route:api/report.py:export_report",
      "relation": "RETRIEVED_FOR",
      "origin": "retrieved",
      "score": 0.9125,
      "chunk_id": "chk_01"
    }
  ],
  "broken_links": [
    {
      "id": "bl:restricted_untested:req:REQ-003",
      "type": "restricted_untested",
      "source_node_id": "req:REQ-003",
      "target_node_id": "route:api/report.py:export_report",
      "req_id": "REQ-003",
      "reason": "受限操作缺少非授权角色 403 拒绝样本或已核准负向实跑",
      "recommended_action": "补充普通用户越权负向用例并经人工核准执行",
      "related_finding_ids": [
        "f_cp03"
      ],
      "candidate_chunk_ids": [
        "chk_01"
      ]
    }
  ],
  "stats": {
    "nodes_by_kind": {
      "requirement": 10,
      "openapi_op": 8,
      "code_route": 8,
      "code_symbol": 5,
      "test_case": 12,
      "finding": 9
    },
    "edges_by_origin": {
      "deterministic": 34,
      "retrieved": 12
    },
    "broken_by_type": {
      "req_unmapped": 0,
      "op_unimplemented": 0,
      "route_undocumented": 0,
      "restricted_untested": 1
    }
  }
}
```

- **字段字典要点**：
  - `edges[*].relation`：`DECLARES_OP | IMPLEMENTS_OP | DEPENDS_ON | TESTED_BY | EVIDENCES | RETRIEVED_FOR`
  - `edges[*].origin`：`deterministic | retrieved`（仅 `RETRIEVED_FOR` 为 `retrieved`，且此时 `score: F` 与 `chunk_id: ID` 必填）
  - `broken_links[*].type`：`req_unmapped | op_unimplemented | route_undocumented | restricted_untested`
  - `stats`：筛选前全图独立计数（按节点类型、边来源、断链类别分列，**严禁综合分**）。

---

## 五、靶场消融评估增量：`E2` 与 `E3`（R08.02 · OP-32 / 33 · AC-13/14）

### 5.1 `OP-32 POST /eval/runs`（`K`，`202`）

- `experiment` 枚举扩展为：`E0-static | E0 | E1 | E1b | E2 | E3`。
- `E2` / `E3` 模型准入与门禁同 `E1b`（支持 `byom_api` 或受信 `local_cli_agent`；`strict_offline=true` 仅允许 `declared_strict_local` 本机模型；强制复用 D2 隐私确认与 P5 人工核准）。
- 请求示例（合法 JSON）：

```json
{
  "suite": "demo-report-app",
  "experiment": "E3",
  "ai_profile_id": "m1",
  "strict_offline": false
}
```

### 5.2 `OP-33 GET /eval/runs`（`L`）

- 查询参数 `experiment` 同步扩展支持 `E2`、`E3`。
- `Run` 响应保持全部 M1b 字段（`metrics`、`common_metrics`、`breakdown`、`common_breakdown`、`security_pass`、`security_details`、`stage_durations_ms`、`experiment_snapshot_json`），其中：
  - `common_metrics` / `common_breakdown` 严格锚定 M1a 7 项共同集，确保 `E0 → E1 → E1b → E2 → E3` 同口径直比；
  - `experiment_snapshot_json.retrieval_config` 记录完整 M2 检索/图谱冻结参数；
  - `stage_durations_ms` 可增 `rag_ms`、`graph_ms`；
  - 新增可选 `m2_metrics?: M2Metrics~` 与 `m2_breakdown?: Record<M2MetricKey, {numerator:N, denominator:N}>~`（仅 `E2`/`E3` 完成后返回，旧实验为 `null` 或省略）。

`Run` 增量片段示例（合法 JSON）：

```json
{
  "run_id": "r_e3_01",
  "experiment": "E3",
  "comparable": true,
  "experiment_snapshot_json": {
    "experiment": "E3",
    "retrieval_config": {
      "code_rag_enabled": true,
      "graph_rag_enabled": true,
      "top_k": 5,
      "retrieval_mode": "lexical_ast"
    }
  },
  "m2_metrics": {
    "cross_file_recall_at_k": 1.0,
    "broken_link_precision": 1.0,
    "broken_link_recall": 1.0,
    "rag_fp_suppression_rate": 1.0
  },
  "m2_breakdown": {
    "cross_file_recall_at_k": { "numerator": 1, "denominator": 1 },
    "broken_link_precision": { "numerator": 2, "denominator": 2 },
    "broken_link_recall": { "numerator": 2, "denominator": 2 },
    "rag_fp_suppression_rate": { "numerator": 2, "denominator": 2 }
  }
}
```

> `E2` 未启用 GraphRAG 时，`broken_link_precision` 与 `broken_link_recall` 为 `null`（分母 `0`，前端显示「不适用」）。
