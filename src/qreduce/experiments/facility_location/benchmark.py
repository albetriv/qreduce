"""Reproducible matrix of facility-location comparisons."""

import json
import os
from pathlib import Path

from .analysis import summary
from .datasets import load_or_library
from .run import _MIS_SOLVER_ID, run


def benchmark(
    instance,
    prefix,
    *,
    mis_solver_id,
    output_root="outputs/facility_location",
    seed=7,
    max_end_to_end_runtime_seconds=60,
    classical_solver_id="scip",
    policy=None,
    max_recovery_attempts=15,
    candidate_domain_max_items=None,
):
    if mis_solver_id != _MIS_SOLVER_ID:
        raise ValueError(f"Benchmark requires mis_solver_id={_MIS_SOLVER_ID!r}.")
    runtime = max_end_to_end_runtime_seconds
    if not prefix or Path(prefix).name != prefix:
        raise ValueError("prefix must be a single path component")
    root = Path(output_root)
    root.mkdir(parents=True, exist_ok=True)
    report_path = root / f"{prefix}-benchmark.json"
    if report_path.exists():
        raise FileExistsError(report_path)
    recovery = {
        "recovery_policy_on_domain_too_small": "retry_with_larger_domain",
        "recovery_policy_on_infeasible": "retry_with_larger_domain",
        "max_recovery_attempts": max_recovery_attempts,
    }
    scenarios = {
        "baseline": {"max_reduction_rounds": 0},
        "all_protected": {"max_reduction_rounds": 1, "protect_all": True},
        "single": {"max_reduction_rounds": 1},
        "single_recovery": {"max_reduction_rounds": 1, **recovery},
        "multi_recovery": {"max_reduction_rounds": 3, **recovery},
    }
    results = {}
    report = {
        "instance": str(instance), "seed": seed, "max_end_to_end_runtime_seconds": runtime,
        "classical_solver_id": classical_solver_id, "mis_solver_id": mis_solver_id,
        "max_recovery_attempts": max_recovery_attempts, "results": results,
    }

    def checkpoint():
        temporary = report_path.with_suffix(".json.tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, allow_nan=False)
            stream.write("\n")
        os.replace(temporary, report_path)

    checkpoint()
    for name, options in scenarios.items():
        scenario_max = None if name in {"baseline", "all_protected"} else candidate_domain_max_items
        try:
            load_or_library(instance)
        except (OSError, UnicodeError, ValueError) as error:
            results[name] = {"preparation_error": f"{type(error).__name__}: {error}"}
            checkpoint()
            continue
        try:
            result = run(
                instance, f"{prefix}-{name}", output_root=output_root, seed=seed,
                max_end_to_end_runtime_seconds=runtime, classical_solver_id=classical_solver_id,
                mis_solver_id=mis_solver_id if options["max_reduction_rounds"] else None,
                policy=policy, candidate_domain_max_items=scenario_max, **options,
            )
        except Exception as error:  # noqa: BLE001 - preserve failure classification in benchmark report
            results[name] = {"execution_error": f"{type(error).__name__}: {error}"}
            checkpoint()
            continue
        try:
            results[name] = {
                "directory": str(result.run_directory),
                "requested_candidate_domain_max_items": scenario_max,
                **summary(result.run_directory),
            }
        except Exception as error:  # noqa: BLE001 - preserve completed run if artifact analysis fails
            results[name] = {"directory": str(result.run_directory), "analysis_error": f"{type(error).__name__}: {error}"}
        checkpoint()
    baseline = results.get("baseline", {}).get("objective")
    for value in results.values():
        objective = value.get("objective")
        value["difference_from_baseline"] = objective - baseline if objective is not None and baseline is not None else None
    checkpoint()
    return report