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


def _broken_link_match(predicted, expected):
    if predicted.get("type") != expected.get("type"):
        return False
    if expected.get("req_id") is not None and predicted.get("req_id") != expected["req_id"]:
        return False
    if (
        expected.get("source_node_id") is not None
        and predicted.get("source_node_id") != expected["source_node_id"]
    ):
        return False
    return True


def score_m2(
    cross_file_results,
    broken_links,
    expected_broken_links,
    fp_suppression_results,
    *,
    graph_enabled=True,
):
    """Non-circular M2 ablation metrics with explicit numerator/denominator and zero composite score."""
    cf_num = sum(1 for r in cross_file_results if r.get("hit"))
    cf_den = len(cross_file_results)

    fp_num = sum(1 for r in fp_suppression_results if r.get("suppressed"))
    fp_den = len(fp_suppression_results)

    if graph_enabled:
        pred_list = list(broken_links or [])
        exp_list = list(expected_broken_links or [])
        bl_prec_num = sum(
            1 for p in pred_list if any(_broken_link_match(p, e) for e in exp_list)
        )
        bl_prec_den = len(pred_list)
        bl_rec_num = sum(
            1 for e in exp_list if any(_broken_link_match(p, e) for p in pred_list)
        )
        bl_rec_den = len(exp_list)
    else:
        bl_prec_num = bl_prec_den = 0
        bl_rec_num = bl_rec_den = 0

    m2_metrics = {
        "cross_file_recall_at_k": rate(cf_num, cf_den),
        "broken_link_precision": rate(bl_prec_num, bl_prec_den),
        "broken_link_recall": rate(bl_rec_num, bl_rec_den),
        "rag_fp_suppression_rate": rate(fp_num, fp_den),
    }
    m2_breakdown = {
        "cross_file_recall_at_k": {"numerator": cf_num, "denominator": cf_den},
        "broken_link_precision": {"numerator": bl_prec_num, "denominator": bl_prec_den},
        "broken_link_recall": {"numerator": bl_rec_num, "denominator": bl_rec_den},
        "rag_fp_suppression_rate": {"numerator": fp_num, "denominator": fp_den},
    }
    return {"m2_metrics": m2_metrics, "m2_breakdown": m2_breakdown}


def score_m3(
    layer_results,
    e2e_results,
    cv_conflict_results,
    cv_cap_results,
    *,
    e2e_enabled=True,
):
    """Non-circular M3 ablation metrics with explicit numerator/denominator and zero composite score."""
    lv_num = sum(1 for r in layer_results if r.get("hit"))
    lv_den = len(layer_results)

    if e2e_enabled:
        e2e_num = sum(1 for r in e2e_results if r.get("hit"))
        e2e_den = len(e2e_results)
    else:
        e2e_num = e2e_den = 0

    cv_conf_num = sum(1 for r in cv_conflict_results if r.get("hit"))
    cv_conf_den = len(cv_conflict_results)

    cv_cap_num = sum(1 for r in cv_cap_results if r.get("compliant"))
    cv_cap_den = len(cv_cap_results)

    m3_metrics = {
        "layer_violation_recall": rate(lv_num, lv_den),
        "e2e_defect_capture_rate": rate(e2e_num, e2e_den),
        "cross_verify_conflict_recall": rate(cv_conf_num, cv_conf_den),
        "cross_verify_cap_compliance_rate": rate(cv_cap_num, cv_cap_den),
    }
    m3_breakdown = {
        "layer_violation_recall": {"numerator": lv_num, "denominator": lv_den},
        "e2e_defect_capture_rate": {"numerator": e2e_num, "denominator": e2e_den},
        "cross_verify_conflict_recall": {
            "numerator": cv_conf_num,
            "denominator": cv_conf_den,
        },
        "cross_verify_cap_compliance_rate": {
            "numerator": cv_cap_num,
            "denominator": cv_cap_den,
        },
    }
    return {"m3_metrics": m3_metrics, "m3_breakdown": m3_breakdown}


def cost_comparison(
    *,
    alignment_calls=0,
    cross_verify_calls=0,
    prompt_tokens=None,
    completion_tokens=None,
    total_tokens=None,
    token_source="unavailable",
    extra_findings_count=0,
):
    """Honest token and call-cost quantification; never fabricate missing token counts."""
    total_calls = int(alignment_calls) + int(cross_verify_calls)
    if total_tokens is None or extra_findings_count <= 0:
        tokens_per_extra = None
    else:
        tokens_per_extra = round(total_tokens / extra_findings_count, 2)
    return {
        "total_ai_calls": total_calls,
        "alignment_calls": int(alignment_calls),
        "cross_verify_calls": int(cross_verify_calls),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "token_source": token_source if total_tokens is not None else "unavailable",
        "tokens_per_extra_finding": tokens_per_extra,
    }
