"""Separate from evaluation, credentials and service bootstrap."""

import re
from time import monotonic

from devaudit.domain.safety import canonical, digest, RISK
from devaudit.domain.static import reconcile, requirements


def markdown(r):
    return "\n\n".join(
        [
            "# 离线盲测 " + r["sample_id"],
            "## 范围及版本\n静态规则 " + r["tool_revision"] + " · " + r["status"],
            "## 字节一致性\n"
            + " · ".join(f"{k}={r[k]}" for k in ("added", "removed", "changed")),
            "## 有效问题与证据\n"
            + (
                "\n".join(
                    f"- {x['evidence_id']} · {x['category']} · 待核"
                    for x in r["review_rows"]
                )
                or "暂无可复核项"
            ),
            "## 误报根因\n待独立复核人揭盲，尚无有效率或召回率。",
            "## 降级与未测\n" + "、".join(r["degradations"] + r["untested"]),
            "## 耗时和隐私\n"
            + str(r["elapsed_ms"]["total"])
            + " ms · outbound_count="
            + str(r["outbound_count"])
            + " · privacy_hits="
            + str(r["privacy_hits"]),
            "## 后续改进\n按根因去重并记录误报与降级影响。调优后须另取新样本复验。",
        ]
    )


def run(sample, sample_id):
    if (
        not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", sample_id)
        or sample_id.casefold() == "demo-report-app"
    ):
        return 2
    try:
        sample.prepare()
    except (ValueError, OSError):
        return 2
    try:
        return review(sample, sample_id)
    finally:
        sample.finish()


def review(sample, sample_id):
    start = monotonic()
    elapsed = {}

    def timed(key, fn):
        t = monotonic()
        try:
            return fn()
        finally:
            elapsed[key] = int((monotonic() - t) * 1000)

    try:
        before = timed("manifest_before", sample.manifest)
        sample.write("before.json", before)
    except ValueError:
        return 2
    except (OSError, KeyboardInterrupt):
        return 3
    rows, degraded = [], set()

    def scan():
        data = sample.facts(before, degraded)
        if not requirements(data["requirements"]):
            degraded.add("无可解析的需求表")
        findings, _, _ = reconcile(data, dict(source_dir=bool(data["files"])))
        for f in findings:
            if f["verdict"] != "pass":
                rows.append(
                    dict(
                        evidence_id=f"E{len(rows) + 1:04}",
                        category=f["category"],
                        verdict=f["verdict"],
                        review="pending",
                        false_positive_reason=None,
                    )
                )

    code = 0
    after = None
    try:
        timed("scan", scan)
    except TimeoutError:
        code = 5
    except OSError:
        code = 3
    except (Exception, KeyboardInterrupt):
        code = 5
    finally:
        try:
            after = timed("manifest_after", sample.manifest)
            sample.write("after.json", after)
        except (Exception, KeyboardInterrupt):
            code = 3
    added = removed = changed = None
    if after is not None:
        added = len(after.keys() - before.keys())
        removed = len(before.keys() - after.keys())
        changed = sum(before[k] != after[k] for k in before.keys() & after.keys())
        if added or removed or changed:
            code = 3
    elapsed["total"] = int((monotonic() - start) * 1000)
    report = dict(
        sample_id=sample_id,
        tool_revision="v0.3-M4",
        rules_digest=digest(["reconcile", "s2.1", "offline"]),
        before_digest=digest(before),
        after_digest=digest(after) if after is not None else None,
        files=sum(x["type"] == "file" for x in before.values()),
        added=added,
        removed=removed,
        changed=changed,
        confirmed=None,
        false_positives=None,
        pending=len(rows),
        precision=None,
        review_rows=rows,
        degradations=sorted(degraded),
        untested=["未执行动态或模型检查"],
        elapsed_ms=elapsed,
        outbound_count=sample.outbound,
        privacy_hits=None,
        status="invalid" if code else "complete",
    )
    hits = sum(1 for text in [canonical(report), markdown(report)] if RISK.search(text))
    if hits or sample.outbound:
        return 4
    report["privacy_hits"] = hits
    try:
        sample.write("review.json", report)
        sample.write("review.md", markdown(report))
    except (ValueError, OSError):
        return 5
    return code
