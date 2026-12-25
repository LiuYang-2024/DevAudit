from contextlib import AbstractContextManager
from datetime import UTC, datetime
from uuid import uuid4
from threading import Lock

from devaudit.domain.safety import Problem, digest, require

from .ports import (
    Chunker,
    Credentials,
    E2ERunner,
    GraphEngine,
    Inputs,
    Linter,
    Outbound,
    Store,
    Workflow,
)


class SafeErrors(AbstractContextManager):
    """Never serialize third-party diagnostics, SQL parameters or source excerpts."""

    def __exit__(self, exc_type, error, traceback):
        if not isinstance(error, Exception) or isinstance(error, Problem):
            return False
        if isinstance(error, (ValueError, RecursionError)):
            raise Problem() from None
        raise Problem("INTERNAL_ERROR", 500, "操作未完成") from None


def now():
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def uid():
    return uuid4().hex


def pick(record, fields):
    return {field: record.get(field) for field in fields.split()}


def request_digest(op, body):
    # Keep old successful receipts replayable across the schema upgrade.
    if op == 2:
        cleaned = body.copy()
        if cleaned.get("blackbox_policy") is None:
            cleaned.pop("blackbox_policy", None)
        if cleaned.get("manual_api_doc_path") is None:
            cleaned.pop("manual_api_doc_path", None)
        if cleaned.get("retrieval_config") == {
            "code_rag_enabled": False,
            "graph_rag_enabled": False,
            "top_k": 5,
        }:
            cleaned.pop("retrieval_config", None)
        if cleaned.get("linter_config_path") is None:
            cleaned.pop("linter_config_path", None)
        if cleaned.get("linter_enabled") is False:
            cleaned.pop("linter_enabled", None)
        if cleaned.get("frontend_url") is None:
            cleaned.pop("frontend_url", None)
        if cleaned.get("e2e_config") == {
            "enabled": False,
            "routes": [],
            "login_flow": None,
            "capture_screenshots": True,
            "timeout_sec": 15,
        }:
            cleaned.pop("e2e_config", None)
        if cleaned.get("cross_verify_config") == {
            "enabled": False,
            "independent_prompt": True,
            "max_candidates": 16,
        }:
            cleaned.pop("cross_verify_config", None)
        body = cleaned
    if op == 9 and body.get("provider_mode") in ("disabled", "byom_api"):
        from .schema import Profile

        body = Profile.model_validate(body).model_dump(exclude={"allowlist_id"})
    return digest(body)


class Context:
    def __init__(
        self,
        workspace,
        store: Store,
        inputs: Inputs,
        vault: Credentials,
        cleaner,
        schedule,
        transport: Outbound,
        workflow: Workflow,
        threshold=2,
        chunker: Chunker | None = None,
        graph_engine: GraphEngine | None = None,
        linter: Linter | None = None,
        e2e_runner: E2ERunner | None = None,
    ):
        self.teaching_url = None
        self.teaching_pid = None
        self.labs = {}
        self.strict_policy = False
        self.workspace = workspace
        self.store = store
        self.inputs = inputs
        self.vault = vault
        self.cleaner = cleaner
        self.schedule = schedule
        self.transport = transport
        self.rate_lock = Lock()
        self.next_send = {}
        self.workflow = workflow
        self.chunker = chunker
        self.graph_engine = graph_engine
        self.linter = linter
        self.e2e_runner = e2e_runner
        require(threshold > 0)
        self.threshold = threshold

    def input_source(self, c):
        return self.suite_inputs if c.get("evaluation") else self.inputs

    def project(self, tx, pid):
        return tx.get("projects", workspace_id=self.workspace, id=pid)

    def profile(self, tx, mid):
        return tx.get("ai_profiles", workspace_id=self.workspace, id=mid)

    def batch(self, tx, bid):
        row = tx.get("audit_batches", id=bid)
        self.project(tx, row["project_id"])
        return row

    def finding(self, tx, fid):
        row = tx.get("findings", id=fid)
        return row, self.batch(tx, row["batch_id"])

    def replay(self, tx, op, resource, key, body):
        records = tx.rows(
            "idempotency_keys",
            workspace_id=self.workspace,
            op_id=op,
            resource_id=resource,
            key=key,
        )
        if records:
            require(
                records[0]["request_digest"] == request_digest(op, body),
                "IDEMPOTENCY_CONFLICT",
                409,
                "幂等键已用于其他内容",
            )
            return records[0]["response_body_json"]

    def receipt(self, tx, op, resource, key, body, result, bid=None):
        tx.insert(
            "idempotency_keys",
            workspace_id=self.workspace,
            id=uid(),
            op_id=op,
            resource_id=resource,
            key=key,
            request_digest=request_digest(op, body),
            response_status={
                2: 201,
                9: 201,
                15: 202,
                17: 202,
                25: 200,
                26: 202,
                20: 202,
                32: 202,
                23: 200,
                37: 200,
            }[op],
            response_body_json=result,
            batch_id=bid,
            created_at=now(),
        )
        return result
