# DevAudit｜模型与本地 Agent 接入设计（BYOM / BYOA）v0.3

> **核心原则**：**平台绝不默认内置、不绑定、不代付开发者本人的模型 API Key。**  
> **状态**：讨论稿 v0.3（原 v0.2 已归档于 `./archive_v0.2/`；落实 AI 权限封顶、单批隐私授权与脱敏载荷预览、严格离线隔离、三维度 `EvidenceGuard` 及实验追踪快照）

---

## 一、总体接入架构与 M1a / M1b 落地分工

```mermaid
flowchart LR
    G["LangGraph 工作流"] --> R["AI Router / 统一 Provider 适配层"]
    R --> S["全出口脱敏过滤器 + Pydantic Schema 校验 + 三维 EvidenceGuard"]
    S --> P0["disabled（纯确定性，M1a 必做）"]
    S --> P1["byom_api（OpenAI 兼容：Gemini API / 纯本地 Ollama / DeepSeek 等，M1a 主干）"]
    S --> P2["local_cli_agent（Gemini CLI 优先 / 本机白名单模板，M1b 低频通道）"]
    S --> P3["http_mcp_agent（本地/内网自定义 Agent 服务，M1b+）"]
```

- **M1a 主干**：先跑通 `disabled` + `byom_api`（覆盖 Gemini API 兼容端点、本地 Ollama 与主流云 API），避免被当前本机尚未安装的 `gemini` CLI 卡死；
- **M1b 扩展**：在同一 `AIProviderAdapter` 端口下落地 `GeminiCliAdapter` 与本机 `~/.devaudit/cli_allowlist.yaml` 白名单通道（明确提示 CLI Agent 仅适用于低频整批审查，防 RCE 禁止网页任意写入命令行）。

---

## 二、四类接入入口与离线/安全约束

| 枚举 (`AiProviderMode`) | 阶段 | 典型场景 | `strict_offline = true` 表现 | 安全红线 |
| --- | --- | --- | --- | --- |
| `disabled` | **M1a** | 离线回归、基线对照 `E0` | ✅ 允许 | 零外发、零 Token |
| `byom_api`（云端或远程） | **M1a** | Gemini API、OpenAI、DeepSeek、通义、OneAPI 等 | ❌ 拒绝 | 仅存 `secret_ref`；须经 D2 **单批隐私确认** |
| `byom_api`（纯本地回环） | **M1a** | 本机 Ollama / vLLM / LM Studio（`127.0.0.1`） | ⚠️ 需用户显式勾选“纯本机无云转发”后允许 | 若是本地云代理（如 OneAPI）不得勾选纯本地，仍须走 D2 确认 |
| `local_cli_agent` | **M1b** | Gemini CLI / Codex CLI / Claude Code / 白名单脚本 | ❌ 默认阻断（可能联网） | 仅允许预设或本机 `cli_allowlist.yaml` 只读项；独立空临时目录 + `args` 列表执行 |
| `http_mcp_agent` | **M1b+** | 本地/内网自定义 Agent 服务 | ❌ 默认阻断（无法核验上游去向） | 遵循下方 JSON 协议，非回环受 SSRF 与 D2 约束 |

---

## 三、统一任务与候选建议契约（AI 权限封顶）

> **核心修正（A5）**：AI 节点返回的是 **候选建议包（`candidate_proposals`）**，**不再允许 AI 直接输出 `pass` 或 `fail_confirmed`！** 最终结论统一由 `Verdict Engine` 根据确定性规则、有效运行态证据或人工裁决生成。

### 3.1 下发请求包（脱敏后）
```json
{
  "protocol_version": "0.3",
  "task_id": "run-20261224-001",
  "node_type": "alignment",
  "project_ref": { "name": "demo-report-app", "version": "v0.4.0" },
  "constraints": { "read_only": true, "allow_network": false, "max_output_tokens": 2000 },
  "payload": {
    "requirement_items": [{ "id": "REQ-003", "text": "只有管理员可导出报表" }],
    "openapi_summary": { "method": "GET", "path": "/reports/export", "effective_security": ["bearerAuth"], "responses": ["200"] },
    "code_evidence": [{ "path": "src/api/report.py", "line_range": [18, 35], "snippet": "..." }]
  },
  "expected_output_schema": "AlignmentProposalResult.v1"
}
```
> 统一节点命名（C5）：全部文档固定使用 `embedding` / `alignment` / `test_gen` / `cross_verify` 四个标准节点名。

### 3.2 返回候选建议包
```json
{
  "protocol_version": "0.3",
  "task_id": "run-20261224-001",
  "status": "ok",
  "proposals": [
    {
      "req_id": "REQ-003",
      "candidate_category": "doc_missing",
      "candidate_severity": "High",
      "candidate_verdict_hint": "needs_human_review",
      "evidence_refs": [
        { "kind": "openapi", "method": "GET", "path": "/reports/export", "quoted_excerpt": "responses: [200]" }
      ],
      "analysis_basis": "有效契约未声明 403 响应及 admin 角色约束",
      "suggested_action": "补充 403 响应定义，并执行普通用户直调实跑验证"
    }
  ],
  "meta": { "provider_label": "user-gemini-api", "model": "gemini-2.5-pro", "model_version": "2025-05", "latency_ms": 2100 }
}
```

---

## 四、三维结构化 `EvidenceGuard`（零 LLM 二次裁判）

每条 AI 候选建议入库前强制过以下 **3 个纯确定性维度校验**：
1. **`path_valid`（位置存在性）**：代码路径统一为 POSIX `/`、去前导 `./`，校验文件真实存在于扫描索引且行号在 `[1, file_total_lines]`；OpenAPI 归一化为 `(METHOD, path)` 核验存在性；需求 `req_id` 核验存在性。
2. **`symbol_aligned`（符号区间对齐）**：若引用指向特定接口/函数，核验行号落在对应路由函数的 AST 行区间内（±3 行装饰器容差），防“指向真实但无关代码行”。
3. **`evidence_support`（确定性语义支持度，绝不引入第二个 LLM 裁判）**：
   - `supported_by_fact`：与确定性 AST/OpenAPI 事实或动态实跑结果一致，且引用的 `quoted_excerpt` 子串真实出现在对应行区间/契约节点中；
   - `contradicted_by_fact`：与确定性事实直接冲突（例如 AI 声称缺显式鉴权或缺 `403`，但 AST 已解析出显式角色依赖或有效 OpenAPI 已含 `403`）→ 直接拦截降噪并标注冲突原因；
   - `unverified_semantic`：无法靠确定性规则证伪的纯语义推论 → 留在 `needs_human_review`，等待动态实跑或人工确认。
- **统一拦截结果**：仅当 `path_valid == true`、`symbol_aligned == true`（适用代码时）且 `evidence_support != contradicted_by_fact` 时，`evidence_verified = true`；否则置 `false` 并附系统拦截说明。

---

## 五、单批隐私授权、脱敏预览与模型凭证独立管理

1. **M1a 仅保留单批授权（取消长期信任域名）**：
   - 本地确定性扫描完成后，若本批次涉及外部模型/代理，自动暂停在 `WAITING_PRIVACY`；
   - D2 弹窗展示：预期接收方域名、模型名、数据类别、统计片段数、过滤敏感文件数，并**提供可折叠的“查看本次脱敏待发内容”**（支持分页预览与下载 JSON）；
   - 授权记录绑定 `(project_id, batch_id, payload_digest)`，接收方/模型/待发数据范围任一实质变化即重新确认，**禁止跨项目、跨批次复用**。
2. **模型凭证与目标测试凭证完全分离**：各自独立 `secret_ref`；若 `OP-17` 同意前模型会话 Key 已因重启丢失，返回 `409 SECRET_REAUTH_REQUIRED` 引导补填或直接退回 `disabled` 纯规则模式。
3. **实验配置追踪元数据（无明文凭证）**：每次审查在 `audit_batches.experiment_snapshot_json` 记录 `model_provider / model_name / model_version / prompt_version / rule_version / workflow_version / dataset_version / retrieval_config`，方便 `E0→E4` 对比复现。

---

## 六、变更记录

- **2026-12-24（v0.3）**：落实 AI 权限封顶（AI 仅提候选建议，不再直出 `fail_confirmed`/`pass`）；升级 `EvidenceGuard` 为三维确定性校验（`path_valid / symbol_aligned / evidence_support`，零 LLM 裁判）；取消长期信任域名改为单批 `payload_digest` 绑定 + D2 脱敏载荷预览；统一标准节点名 `alignment` 等；补充实验配置快照字段与严格离线约束。
- **2026-12-24（v0.2）**：历史版归档于 `./archive_v0.2/`。
