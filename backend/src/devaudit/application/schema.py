import re
from typing import Annotated, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    PositiveInt,
    StringConstraints,
    model_validator,
)

from devaudit.domain.safety import require

S = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4096)
]
ID = Annotated[S, Field(pattern=r"^[a-zA-Z0-9_-]+$", max_length=160)]
Mode = Literal["whitebox", "blackbox", "static_only"]
Method = Literal["GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"]
Category = Literal[
    "doc_missing",
    "impl_defect",
    "test_insufficient",
    "rule_violation",
    "contract_mismatch",
    "unverified",
]
Severity = Literal["Critical", "High", "Medium", "Low", "Info"]
READ = ["GET", "HEAD", "OPTIONS"]
ACTIVE = {
    "STATIC_SCANNING",
    "WAITING_PRIVACY",
    "AI_ANALYZING",
    "WAITING_HUMAN",
    "DYNAMIC_TESTING",
    "REPORT_GENERATING",
}
FINAL = {"FAILED", "REPORT_READY", "CANCELLED"}


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Citation(Input):
    kind: Literal["code", "contract", "history", "requirement"]
    operation: S = ""
    file: S = ""
    line: PositiveInt | None = None
    req_id: S | None = None
    quote: S = Field(validation_alias=AliasChoices("quoted_excerpt", "quote"))
    claim: Literal["missing_403", "missing_role", "declaration", "semantic"] = (
        "semantic"
    )


class Candidate(Input):
    """Proposals have no authority to set a verdict or an evidence flag."""

    title: S
    category: Category
    severity: Severity
    citations: Annotated[list[Citation], Field(min_length=1, max_length=8)]
    rationale: S
    fix: S


class Policy(Input):
    blocking_min_severity: Severity = "High"
    blocking_category_overrides: dict[Category, bool] = {}


class RetrievalConfig(Input):
    code_rag_enabled: bool = False
    graph_rag_enabled: bool = False
    top_k: Annotated[int, Field(ge=1, le=20)] = 5


class Sample(Input):
    method: Method
    path: Annotated[S, Field(pattern=r"^/")]
    param_name: S
    value: S


class Auth(Input):
    role: S
    type: Literal["bearer", "cookie", "api_key_header"]
    header_name: Annotated[S, Field(pattern=r"^[a-zA-Z0-9_-]+$")] | None = None
    secret_ref: S

    @model_validator(mode="after")
    def valid(self):
        require(self.role.casefold() != "anonymous")
        require((self.type == "api_key_header") == bool(self.header_name))
        if self.header_name:
            require(
                self.header_name.lower()
                not in {
                    "host",
                    "connection",
                    "transfer-encoding",
                    "content-length",
                    "cookie",
                    "authorization",
                    "proxy-authorization",
                    "origin",
                    "upgrade",
                    "trailer",
                    "te",
                    "expect",
                    "x-devaudit-token",
                    "x-http-method-override",
                    "x-method-override",
                    "x-http-method",
                    "x-original-url",
                    "x-rewrite-url",
                    "forwarded",
                    "x-forwarded-host",
                    "x-forwarded-for",
                    "accept-encoding",
                }
            )
        return self


class Config(Input):
    name: S
    mode: Mode
    version_ref: S
    environment: Literal["local", "dev", "staging", "prod"] = "local"
    strict_offline: bool = False
    description: S | None = None
    confirm_prod: bool = False
    confirm_remote: bool = False
    blocking_policy: Policy = Policy()
    strong_build_check: bool = False
    source_dir: S | None = None
    manual_api_doc_path: S | None = None
    requirements_path: S | None = None
    openapi_ref: S | None = None
    contract_rules_path: S | None = None
    arch_doc_path: S | None = None
    test_records_path: S | None = None
    exclude_globs: list[S] = []
    base_url: S | None = None
    allowed_methods: list[Method] = READ
    sample_vars: dict[S, S] = {}
    scoped_samples: list[Sample] = []
    auth_profiles: list[Auth] = []
    ai_provider_mode: Literal[
        "disabled", "byom_api", "local_cli_agent", "http_mcp_agent"
    ] = "disabled"
    ai_profile_id: ID | None = None
    retrieval_config: RetrievalConfig = RetrievalConfig()

    @model_validator(mode="after")
    def valid(self):
        require((self.ai_provider_mode == "disabled") == (self.ai_profile_id is None))
        require(self.mode != "whitebox" or self.source_dir)
        require(self.mode != "blackbox" or not self.source_dir)
        require(self.source_dir or self.openapi_ref)
        if self.retrieval_config.code_rag_enabled:
            require(
                self.mode != "blackbox" and bool(self.source_dir),
                "PROJECT_POLICY_VIOLATION",
                400,
                "黑盒或无源码目录不支持启用 Code RAG",
            )
        if self.mode == "static_only":
            require(
                not self.model_fields_set.intersection(
                    {
                        "base_url",
                        "allowed_methods",
                        "sample_vars",
                        "scoped_samples",
                        "auth_profiles",
                    }
                ),
                "PROJECT_POLICY_VIOLATION",
            )
            self.allowed_methods = []
        else:
            require(self.base_url and "environment" in self.model_fields_set)
        if self.environment == "prod":
            require(
                self.confirm_prod and set(self.allowed_methods) <= set(READ),
                "PROJECT_POLICY_VIOLATION",
            )
        require(len({a.role for a in self.auth_profiles}) == len(self.auth_profiles))
        require(
            len({(a.method, a.path, a.param_name) for a in self.scoped_samples})
            == len(self.scoped_samples)
        )
        return self


class Profile(Input):
    label: S
    provider_mode: Literal["disabled", "byom_api", "local_cli_agent", "http_mcp_agent"]
    allowlist_id: ID | None = None
    preset_type: Literal["openai_compatible", "gemini", "ollama", "custom"] | None = (
        None
    )
    base_url: S | None = None
    model_name: S | None = None
    declared_strict_local: bool = False
    secret_ref: S | None = None
    timeout_sec: PositiveInt = 10
    is_default: bool = False

    @model_validator(mode="after")
    def valid(self):
        if self.provider_mode.endswith("_agent"):
            require(
                self.allowlist_id and self.model_name and not self.declared_strict_local
            )
            require(not self.model_fields_set.intersection({"base_url", "preset_type"}))
            require(
                self.provider_mode != "local_cli_agent"
                or "secret_ref" not in self.model_fields_set
            )
            return self
        require(self.allowlist_id is None)
        if self.provider_mode == "disabled":
            require(not self.secret_ref and not self.declared_strict_local)
        else:
            require(self.base_url and self.model_name and self.preset_type)
        return self


class Secret(Input):
    scope: Literal["ai", "target"]
    value: Annotated[str, Field(min_length=1, max_length=8192)]
    project_id: ID | None = None
    batch_id: ID | None = None
    ai_profile_id: ID | None = None
    role: S | None = None
    secret_ref: S | None = None

    @model_validator(mode="after")
    def valid(self):
        require(self.value.strip() and not any(c in self.value for c in "\r\n\0"))
        if self.scope == "ai":
            require(
                not (self.project_id or self.batch_id or self.role or self.secret_ref)
            )
        else:
            require(not self.ai_profile_id and self.role and self.role != "anonymous")
            require(bool(self.project_id) != bool(self.batch_id))
            require(not (self.batch_id and self.secret_ref))
        return self


class Probe(Input):
    source: Literal["auto", "declared_openapi", "runtime_openapi"] = "auto"


class Cancel(Input):
    expected_version: PositiveInt


class Review(Input):
    decision: Literal[
        "confirm_defect",
        "approve_exception",
        "mark_false_positive",
        "resolve_unknown_outcome",
    ]
    reason: S
    expected_report_revision: PositiveInt | None = None
    expected_version: PositiveInt | None = None
    attempt_id: ID | None = None

    @model_validator(mode="after")
    def valid(self):
        require((self.decision == "resolve_unknown_outcome") == bool(self.attempt_id))
        return self


class Page(Input):
    page: Annotated[int, Field(ge=1)] = 1
    page_size: Annotated[int, Field(ge=1, le=100)] = 20

    def slice(self, rows):
        start = (self.page - 1) * self.page_size
        return {
            "page": self.page,
            "page_size": self.page_size,
            "total": len(rows),
            "items": rows[start : start + self.page_size],
        }


class Filter(Page):
    mode: Mode | None = None
    q: S | None = None
    status: S | None = None

    @model_validator(mode="after")
    def valid(self):
        require(not self.status or self.status in ACTIVE | FINAL | {"DRAFT", "READY"})
        return self


Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Check(Input):
    project_id: ID | None = None
    strict_offline: bool = False


class Proposal(Input):
    candidates: Annotated[list[Candidate], Field(max_length=32)]


class Preview(Page):
    include_payload: bool = False
    download: bool = False


class Consent(Cancel):
    payload_digest: Digest
    decision: Literal["allow_once", "fallback_deterministic"]


class Expected(Input):
    expected_statuses: Annotated[
        list[Annotated[int, Field(ge=100, le=599)]], Field(min_length=1, max_length=500)
    ]
    content_type: S | None = None
    json_path: dict[S, str | int | float | bool | None] | None = None
    body_contains: list[S] | None = None
    body_not_contains: list[S] | None = None

    @model_validator(mode="after")
    def valid(self):
        require(len(set(self.expected_statuses)) == len(self.expected_statuses))
        for path in self.json_path or {}:
            require(re.fullmatch(r"(?:\$|[\w-]+)(?:\.[\w-]+|\[\d{1,8}\])*", path))
        return self


class Edit(Input):
    case_id: ID
    selected: bool
    path_params: dict[S, S]
    custom_expected: Expected | None
    override_reason: S | None = None


class SavePlan(Input):
    expected_plan_revision: PositiveInt
    cases: list[Edit]
    fuzz_enabled: bool = False
    confirm_readonly_export: bool = False


class Resume(Cancel):
    action: Literal["run_dynamic", "static_only_report"]
    expected_plan_revision: PositiveInt | None = None
    plan_digest: Digest | None = None
    confirm_fuzz: bool = False
    confirm_mutating: bool = False

    @model_validator(mode="after")
    def valid(self):
        if self.action == "run_dynamic":
            require(self.expected_plan_revision and self.plan_digest)
        return self


class Routes(Input):
    embedding: ID | None
    alignment: ID | None
    test_gen: ID | None
    cross_verify: ID | None


class Routing(Input):
    project_id: ID
    expected_revision: Annotated[int, Field(ge=0)]
    routes: Routes


class Compare(Page):
    base_batch_id: ID
    target_batch_id: ID
    base_revision: PositiveInt | None = None
    target_revision: PositiveInt | None = None
    kind: (
        Literal[
            "new_issue",
            "fixed_verified",
            "regressed",
            "evidence_upgraded",
            "untested_in_target",
        ]
        | None
    ) = None


NodeKind = Literal[
    "requirement",
    "openapi_op",
    "code_route",
    "code_symbol",
    "test_case",
    "finding",
]


class GraphQuery(Input):
    kind: NodeKind | None = None
    only_broken: bool = False
    req_id: S | None = None


Experiment = Literal["E0-static", "E0", "E1", "E1b", "E2", "E3"]


class Evaluation(Input):
    suite: Literal["demo-report-app"]
    experiment: Experiment
    ai_profile_id: ID | None = None
    strict_offline: bool = False


class History(Page):
    experiment: Experiment | None = None
    run_id: ID | None = None


class AgentOutput(Input):
    version: Literal["0.3"]
    task_id: ID
    node_type: Literal["alignment", "test_gen", "cross_verify"]
    proposals: Annotated[list[Candidate], Field(max_length=32)]


class Download(Input):
    format: Literal["html", "md"]
    report_revision: PositiveInt | None = None
