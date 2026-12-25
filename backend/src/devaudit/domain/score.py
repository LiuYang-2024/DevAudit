"""E0-static and dynamic regression scoring. Location and category never participate in matching."""

import re
from collections import defaultdict

from .evidence import operation_ref
from .verdict import MATCH


def rate(n, d):
    return n / d if d else None


def located(prediction, standard):
    location = prediction.get("location_ref") or ""
    payload = prediction.get("evidence_payload_json") or {}
    if (
        prediction.get("evidence_source") == "dynamic_httpx"
        and payload.get("build_consistency") != MATCH
    ):
        role = payload.get("role")
        return bool(
            payload.get("build_consistency")
            in {"unverifiable", "user_declared_only", "mismatch_detected"}
            and role
            and location == operation_ref(standard["operation"], role)
        )
    if not standard.get("symbol"):
        return location == standard["location"]
    match = re.fullmatch(r"(.*):(\d+)-(\d+)", location)
    if not match or match[1] != standard["location"]:
        return False
    start, end = standard["lines"]
    line = int(match[2])
    return start <= line <= end or abs(line - start) <= 3


def score(predictions, gold, dynamic=False, breakdown=None):
    if dynamic:
        gold = [g | {"verdict": g.get("dynamic_verdict", g["verdict"])} for g in gold]
    expected = {(g["req_id"], g["check"], g["operation"]): g for g in gold}
    groups = defaultdict(list)
    extras = 0
    for f in predictions:
        payload = f["evidence_payload_json"]
        standard = expected.get(
            (f["req_id"], payload.get("check"), payload.get("operation"))
        )
        if standard:
            groups[standard["id"]].append(f)
        else:
            extras += 1
    duplicates = sum(len(rows) - 1 for rows in groups.values())
    results = {}
    for g in gold:
        cp = g["id"]
        rows = groups[cp]
        verdicts = {row["verdict"] for row in rows}
        label = (
            "verified_ok"
            if rows and rows[0]["category"] == "unverified" and g["check"] == "access"
            else rows[0]["category"]
            if rows
            else None
        )
        results[cp] = {
            "prediction": sorted(verdicts),
            "expected": g["verdict"],
            "hit": verdicts == {g["verdict"]},
            "conflict": len(verdicts) > 1,
            "category": label,
            "category_hit": label == g["category"],
            "location": rows[0].get("location_ref") if rows else None,
            "location_hit": bool(rows and located(rows[0], g))
            if g["location"]
            else None,
        }
    positive = ["CP-06", "CP-07", "CP-08a", "CP-08b"]
    defects = ["CP-01", "CP-02", "CP-03"]
    defects += [
        x for x in ("CP-04", "CP-09") if x in groups or any(g["id"] == x for g in gold)
    ]
    main = positive + defects
    covered = [cp for cp in main if groups[cp]]
    locations = [g["id"] for g in gold if g["id"] in covered and g["location"]]
    fp = sum("fail_confirmed" in results[cp]["prediction"] for cp in positive)
    outside = sum(f["verdict"] == "fail_confirmed" for f in groups["CP-10"])
    metrics = {
        "checkpoint_coverage": rate(len(covered), len(main)),
        "verdict_accuracy": rate(sum(results[cp]["hit"] for cp in main), len(main)),
        "fpr": rate(fp, len(positive)),
        "fnr": rate(sum(not results[cp]["hit"] for cp in defects), len(defects)),
        "positive_pass_rate": None,
        "category_accuracy": rate(
            sum(results[cp]["category_hit"] for cp in covered), len(covered)
        ),
        "location_accuracy": rate(
            sum(results[cp]["location_hit"] for cp in locations), len(locations)
        ),
        "out_of_scope_misjudgments": outside,
        "ai_schema_pass_rate": None,
        "duplicate_rate": rate(duplicates, len(predictions)),
        "extra_findings_count": extras,
    }
    passed = (
        all(results[cp]["hit"] for cp in ["CP-01", "CP-03"])
        and not (fp or outside)
        and all(groups[cp] for cp in positive + ["CP-10"])
        and not any(x["conflict"] for x in results.values())
    )
    if dynamic:
        metrics["positive_pass_rate"] = rate(
            sum(results[cp]["hit"] for cp in positive), len(positive)
        )
        passed = passed and all(results[cp]["hit"] for cp in main)
    if breakdown is not None:
        for name, den in dict(
            checkpoint_coverage=len(main),
            verdict_accuracy=len(main),
            fpr=len(positive),
            fnr=len(defects),
            positive_pass_rate=len(positive) if dynamic else 0,
            category_accuracy=len(covered),
            location_accuracy=len(locations),
            ai_schema_pass_rate=0,
            duplicate_rate=len(predictions),
        ).items():
            breakdown[name] = dict(
                numerator=round((metrics[name] or 0) * den), denominator=den
            )
    return metrics, results, passed


def measured(predictions, gold, dynamic, calls=0, valid=0):
    breakdown = {}
    metrics, checks, passed = score(predictions, gold, dynamic, breakdown)
    metrics["ai_schema_pass_rate"] = rate(valid, calls)
    breakdown["ai_schema_pass_rate"] = dict(numerator=valid, denominator=calls)
    common = [g for g in gold if g["id"] not in ("CP-04", "CP-09")]
    subset = [p for p in predictions if p["checkpoint_id"] not in ("CP-04", "CP-09")]
    common_breakdown = {}
    common_metrics = score(subset, common, dynamic, common_breakdown)[0]
    common_breakdown["ai_schema_pass_rate"] = breakdown["ai_schema_pass_rate"]
    common_metrics["ai_schema_pass_rate"] = metrics["ai_schema_pass_rate"]
    return dict(
        metrics=metrics,
        checkpoints=checks,
        passed=passed,
        breakdown=breakdown,
        common_metrics=common_metrics,
        common_breakdown=common_breakdown,
        scoring_state="scored",
    )
