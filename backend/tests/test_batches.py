from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from conftest import key

from devaudit.application.base import now, uid
from devaudit.application.schema import Cancel
from devaudit.domain.safety import Problem


def race(*jobs):
    gate = Barrier(len(jobs))

    def run(job):
        gate.wait(timeout=10)
        try:
            return job()
        except Problem as exc:
            return exc.body["code"]

    with ThreadPoolExecutor(len(jobs)) as pool:
        return list(pool.map(run, jobs))


def test_single_active_and_concurrent_replay(env):
    pid = env.project(env.dynamic)
    s = env.s
    first, other = race(lambda: s.start(pid, "same"), lambda: s.start(pid, "same"))
    assert first == other
    assert (
        race(lambda: s.start(pid, "new"), lambda: s.start(pid, "alt"))
        == ["STATE_CONFLICT"] * 2
    )
    assert env.state(first["batch_id"])["status"] == "WAITING_HUMAN"
    with s.store.transaction() as tx:
        assert len(tx.rows("audit_batches")) == 1
        assert len(tx.rows("idempotency_keys", op_id=15)) == 1


def test_sse_replay_and_cursor(env):
    bid = env.batch(env.project())

    def stream(last=None):
        response = env.client.get(
            f"batches/{bid}/events",
            headers={} if last is None else {"Last-Event-ID": str(last)},
        )
        assert "text/event-stream" in response.headers["content-type"]
        return response.text

    assert "event: snapshot" in stream() and "REPORT_READY" in stream()
    assert "event: snapshot" in stream(99)
    assert "id: 2" in stream(1) and "id: 1" not in stream(1)
    assert "event: terminal" in stream(2) and stream(3) == ""
    assert (
        env.client.get(
            f"batches/{bid}/events", headers={"Last-Event-ID": "-1"}
        ).status_code
        == 400
    )


def test_cancel_then_late_scan(env):
    pending = []
    env.s.schedule = lambda *job: pending.append(job)
    bid = env.batch(env.project())
    url = f"batches/{bid}/cancel"
    headers = key()
    assert (
        env.client.post(url, headers=headers, json={"expected_version": 2}).json()[
            "code"
        ]
        == "BATCH_VERSION_CONFLICT"
    )

    def cancel():
        return env.client.post(url, headers=headers, json={"expected_version": 1})

    ack = cancel()
    assert (
        ack.status_code == 202
        and ack.json()["version"] == 2
        and env.state(bid)["cancel_requested"]
    )
    for fn, arg in pending:
        fn(arg)
    assert env.state(bid)["status"] == "CANCELLED" and not env.entries(bid)
    assert cancel().json() == ack.json()
    assert (
        env.client.post(url, headers=headers, json={"expected_version": 3}).json()[
            "code"
        ]
        == "IDEMPOTENCY_CONFLICT"
    )
    assert (
        env.client.post(url, headers=key(), json={"expected_version": 3}).status_code
        == 409
    )


def test_report_cancel_mutual_exclusion(env):
    original = env.s.complete
    env.s.complete = lambda bid: None
    bid = env.batch(env.project())
    assert env.state(bid)["status"] == "REPORT_GENERATING"
    output = race(
        lambda: original(bid),
        lambda: env.s.cancel(bid, "cancel", Cancel(expected_version=2)),
    )
    state = env.state(bid)
    with env.s.store.transaction() as tx:
        reports = tx.rows("report_snapshots", batch_id=bid)
    if state["status"] == "CANCELLED":
        assert not reports and state["report_revision"] == 0
    else:
        assert (
            output[1] == "STATE_CONFLICT"
            and state["status"] == "REPORT_READY"
            and len(reports) == 1
        )


def test_review_revision_and_raw_counts(env):
    bid = env.batch(env.project())
    original = env.state(bid)["counts"]
    issues = env.entries(bid)
    defect = next(f["finding_id"] for f in issues if f["verdict"] == "fail_confirmed")
    reviews = [f["finding_id"] for f in issues if f["verdict"] == "needs_human_review"]

    def review(fid, decision, rev, headers=None):
        return env.client.post(
            f"findings/{fid}/review",
            headers=headers or key(),
            json={
                "decision": decision,
                "reason": "人工核对",
                "expected_report_revision": rev,
            },
        )

    headers = key()
    r = review(defect, "approve_exception", 1, headers)
    assert r.json() == {"report_revision": 2, "delivery_recommendation": "UNDETERMINED"}
    assert review(defect, "approve_exception", 1, headers).json() == r.json()
    assert (
        review(reviews[0], "confirm_defect", 1).json()["code"]
        == "BATCH_VERSION_CONFLICT"
    )
    assert (
        review(reviews[0], "confirm_defect", 2).json()["delivery_recommendation"]
        == "BLOCKED"
    )
    for rev, fid in enumerate(reviews, 3):
        last = review(fid, "mark_false_positive", rev)
    assert last.json()["delivery_recommendation"] == "CONDITIONAL"
    assert env.state(bid)["counts"] == original
    detail = env.client.get(f"findings/{reviews[0]}").json()
    assert detail["verdict"] == "needs_human_review" and len(detail["reviews"]) == 2
    with env.s.store.transaction() as tx:
        snapshots = tx.rows("report_snapshots", batch_id=bid)
        assert len(snapshots) == 6
        assert snapshots[0]["report_json"]["exceptions"] == []
        assert snapshots[0]["report_json"]["delivery_recommendation"] == "BLOCKED"
        assert snapshots[1]["report_json"]["exceptions"][0]["finding_id"] == defect
        assert snapshots[1]["report_json"]["exceptions"][0]["report_revision"] == 2


def simulate_dispatch(env, bid):
    with env.s.store.transaction(True) as tx:
        batch = env.s.batch(tx, bid)
        case = tx.get("test_cases", batch_id=bid, method="DELETE", role="admin")
        assert not case["selected"] and case["param_state"] == "provided_unverified"
        assert (
            tx.get("test_cases", batch_id=bid, path="/reports/export")["param_state"]
            == "not_applicable"
        )
        approval = uid()
        tx.insert(
            "approval_records",
            id=approval,
            batch_id=bid,
            plan_revision=1,
            plan_digest=batch["plan_digest"],
            action="run_dynamic",
            environment="local",
            target_base_url=env.dynamic["base_url"],
            approved_case_ids_json=[case["id"]],
            confirm_mutating=True,
            approved_at=now(),
        )
        aid = uid()
        tx.insert(
            "execution_attempts",
            id=aid,
            batch_id=bid,
            test_case_id=case["id"],
            approval_id=approval,
            attempt_no=2,
            runner="httpx",
            role="admin",
            is_mutating=True,
            exec_status="DISPATCHING",
            dispatched_at=now(),
        )
        tx.update("audit_batches", {"id": bid}, status="DYNAMIC_TESTING", version=3)
        return aid


@pytest.mark.parametrize("cancel", [True, False])
def test_unknown_write_no_retry_reconciliation(env, cancel):
    bid = env.batch(env.project(env.dynamic))
    aid = simulate_dispatch(env, bid)
    if cancel:
        env.s.cancel(bid, "cancel", Cancel(expected_version=3))
    env.s.recover()
    env.s.recover()
    state = env.state(bid)
    assert state["status"] == ("CANCELLED" if cancel else "FAILED")
    f = next(x for x in env.entries(bid) if x["severity"] == "Critical")
    assert f["is_blocking"] and f["verdict"] == "needs_human_review"
    url = "findings/" + f["finding_id"]
    detail = env.client.get(url).json()
    assert detail["exchange"]["attempt_id"] == aid
    assert detail["attempts_summary"][0]["exec_status"] == "UNKNOWN_OUTCOME"

    def review(**args):
        return env.client.post(
            url + "/review",
            headers=key(),
            json=dict(expected_version=state["version"], reason="已核对", **args),
        )

    assert review(decision="approve_exception").status_code == 409
    assert (
        review(decision="resolve_unknown_outcome", attempt_id="bad").status_code == 409
    )
    result = review(decision="resolve_unknown_outcome", attempt_id=aid)
    assert result.status_code == 200 and result.json()["report_revision"] is None
    assert env.state(bid) == state
    with env.s.store.transaction() as tx:
        assert len(tx.rows("human_reviews", attempt_id=aid)) == 1
        assert not tx.rows("execution_attempts", exec_status="DISPATCHING")
        assert len(tx.rows("execution_attempts", exec_status="UNKNOWN_OUTCOME")) == 1


def test_readonly_export_intersection(env):
    bid = env.batch(env.project(env.dynamic))
    assert not env.state(bid)["readonly_export_eligible"]
    with env.s.store.transaction(True) as tx:
        b = env.s.batch(tx, bid)
        case = tx.get("test_cases", batch_id=bid, path="/health")
        assert case["selected"]
        tx.insert(
            "approval_records",
            id=uid(),
            batch_id=bid,
            plan_revision=1,
            plan_digest=b["plan_digest"],
            action="readonly_export",
            environment="local",
            target_base_url=env.dynamic["base_url"],
            approved_case_ids_json=[case["id"]],
            confirm_mutating=False,
            approved_at=now(),
        )
    assert env.state(bid)["readonly_export_eligible"]
    with env.s.store.transaction(True) as tx:
        tx.update("audit_batches", {"id": bid}, plan_revision=2)
    assert not env.state(bid)["readonly_export_eligible"]


def test_ready_unknown_review_revision(env):
    from devaudit.application.batches import settle_attempts

    bid = env.batch(env.project(env.dynamic))
    aid = simulate_dispatch(env, bid)
    with env.s.store.transaction(True) as tx:
        b = env.s.batch(tx, bid)
        settle_attempts(tx, b)
        tx.update(
            "audit_batches",
            {"id": bid},
            status="REPORT_GENERATING",
            execution_scope="dynamic",
        )
    env.s.complete(bid)
    f = next(x for x in env.entries(bid) if x["severity"] == "Critical")
    url = "findings/" + f["finding_id"]
    response = env.client.post(
        url + "/review",
        headers=key(),
        json={
            "decision": "resolve_unknown_outcome",
            "attempt_id": aid,
            "reason": "线下已核对",
            "expected_report_revision": 1,
        },
    )
    assert response.status_code == 200 and response.json()["report_revision"] == 2
    detail = env.client.get(url).json()
    assert detail["reviews"][0]["attempt_id"] == aid
    assert detail["attempts_summary"][0]["exec_status"] == "UNKNOWN_OUTCOME"
