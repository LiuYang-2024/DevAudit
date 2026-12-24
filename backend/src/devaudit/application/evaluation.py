from statistics import median
from time import monotonic

from devaudit.domain.safety import canonical, digest, require
from devaudit.domain.score import score
from devaudit.domain.static import reconcile

from .base import now, uid
from .batches import EXPERIMENT, TIMES
from .schema import Config


def evaluate(service, read_gold):
    config = Config(
        name="demo",
        mode="static_only",
        version_ref="v1",
        source_dir="./src",
        requirements_path="./docs/requirements.md",
        test_records_path="./tests/test_report.md",
        contract_rules_path="./docs/contract_rules.yaml",
        openapi_ref="./openapi.yaml",
    ).model_dump()
    durations = []
    hashes = None
    for _ in range(3):
        start = monotonic()
        data = service.inputs.read(config, {})
        require(hashes is None or hashes == data["hashes"])
        hashes = data["hashes"]
        predictions, _, _ = reconcile(data, config)
        durations.append(round((monotonic() - start) * 1000))
    gold = read_gold()
    metrics, checks, passed = score(predictions, gold)
    experiment = EXPERIMENT | {
        "dataset_version": digest(hashes),
        "gold_digest": digest(gold),
        "experiment": "E0-static",
    }
    timings = TIMES | {
        "static_ms": median(durations),
        "slow_static_ms": max(durations),
        "runs": durations,
    }
    canary = "synthetic-" + uid()
    service.cleaner.remember(canary)
    # Exercise a separate synthetic input through the actual static and persistence paths.
    synthetic = data | {
        "requirements": data["requirements"]
        + "\n| REQ-S | Example | admin | future | scope | "
        + canary
        + " |"
    }
    trial, _, _ = reconcile(synthetic, config)
    require(canary in canonical(trial))
    clean = service.cleaner.clean(
        {
            "entries": trial,
            "headers": {"Authorization": "Bearer " + canary},
            "nested": [{"key": canary}],
        }
    )
    leaks = canonical(clean).count(canary)
    passed = passed and not leaks
    result = {
        "run_id": uid(),
        "experiment": "E0-static",
        "metrics": metrics,
        "security_pass": None,
        "synthetic_leaks": leaks,
        "checkpoints": checks,
        "timings": timings,
        "snapshot": experiment,
        "passed": passed,
    }
    with service.store.transaction(True) as tx:
        details = result | {"redaction_probe": clean["nested"] if not leaks else None}
        tx.insert(
            "eval_runs",
            id=result["run_id"],
            workspace_id=service.workspace,
            suite_name="demo-report-app",
            experiment_snapshot_json=experiment,
            **metrics,
            details_json=details,
            created_at=now(),
        )
        require(canary not in canonical(tx.get("eval_runs", id=result["run_id"])))
    return service.cleaner.clean(result)
