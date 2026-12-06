"""Read persisted facility-location artifacts without rerunning a solver."""

import math
import re

from qreduce.experiments import load_experiment_run
from qreduce.experiments.artifacts import ExperimentRunArtifacts


def summary(run_directory):
    """Return the analysis metrics for a validated Facility Location run."""
    return _summary(load_experiment_run(run_directory))


def _summary(artifacts: ExperimentRunArtifacts) -> dict:
    if artifacts.manifest["experiment_id"] != "facility-location":
        raise ValueError("Not a facility-location experiment")
    result = artifacts.result
    classical = result.get("classical_result") or {}
    reference = artifacts.experiment_metadata.get("reference")
    claimed = classical.get("objective_value")
    postcheck = result.get("postcheck_result") or {}
    objective = postcheck.get("objective_recomputed") if postcheck.get("postcheck_feasible") else None
    difference = objective - reference["objective"] if objective is not None and reference else None
    original = result.get("original_variable_counts") or {}
    residual = result.get("residual_variable_counts") or {}
    metrics = result.get("metrics") or {}
    domain = {entry["metric_id"]: entry["value"] for entry in (result.get("domain_evaluation_metrics") or [])}
    row = {"run_id": artifacts.manifest["run_id"], "status": artifacts.manifest["run_status"], "rounds": artifacts.reduction_round_count, "recovery_attempts": len(artifacts.recovery_attempts), "solver_objective": claimed, "objective": objective, "reference": reference, "difference_from_reference": difference, "solver_gap": classical.get("gap"), "metrics": metrics, "domain_metrics": domain, "postcheck": postcheck, "graph_build_seconds": artifacts.experiment_metadata.get("graph_build_seconds"), "end_to_end_seconds": metrics.get("end_to_end_runtime_seconds")}
    for kind in ("binary_free", "continuous_free"):
        before, after = original.get(kind), residual.get(kind)
        row[f"original_{kind}"] = before
        row[f"residual_{kind}"] = after
        row[f"reduction_{kind}"] = 1 - after / before if before and after is not None else None
    row.update(domain)
    row["mis_sampling"] = artifacts.mis_sampling
    return row


def _metric(value, *, count=False):
    if count:
        return value if type(value) is int and value >= 0 else None
    return value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None


def comparison_record(artifacts: ExperimentRunArtifacts) -> dict:
    """Project a validated run onto the metrics needed by the static comparison."""
    if artifacts.manifest["experiment_id"] != "facility-location":
        raise ValueError("Not a facility-location experiment")
    metadata = artifacts.experiment_metadata
    result = artifacts.result
    reference = metadata.get("reference")
    input_hash = metadata.get("sha256")
    formulation = metadata.get("formulation")
    status = result.get("run_result") or {}
    postcheck = result.get("postcheck_result") or {}
    valid = (
        artifacts.manifest["run_status"] in {"success", "partial_success"}
        and status.get("run_status") == artifacts.manifest["run_status"]
        and status.get("postcheck_status") == "passed"
        and postcheck.get("postcheck_feasible") is True
        and result.get("objective_sense") == "minimize"
    )
    record = {
        "id": artifacts.manifest["run_id"],
        "instance_hash": input_hash if isinstance(input_hash, str) and re.fullmatch(r"[a-f0-9]{64}", input_hash) else None,
        "formulation": formulation if isinstance(formulation, str) and formulation.strip() else None,
        "postcheck_passed": valid,
        "objective": _metric(postcheck.get("objective_recomputed")) if valid else None,
        "reference": _metric(reference.get("objective")) if isinstance(reference, dict) else None,
        "open_facilities": None,
        "end_to_end_seconds": _metric((result.get("metrics") or {}).get("end_to_end_runtime_seconds")),
    }
    if valid:
        record["open_facilities"] = next((
            _metric(metric.get("value"), count=True)
            for metric in result.get("domain_evaluation_metrics") or []
            if metric.get("metric_id") == "open_facilities"
        ), None)
    variable_counts = []
    for kind in ("binary_free", "continuous_free"):
        for stage in ("original", "residual"):
            counts = result.get(f"{stage}_variable_counts") or {}
            record[f"{stage}_{kind}"] = _metric(counts.get(kind), count=True)
        variable_counts.append((record[f"original_{kind}"], record[f"residual_{kind}"]))
    if artifacts.is_classical_only:
        record["role"] = "baseline"
    elif artifacts.has_reduction:
        proven = (
            all(before is not None and after is not None and after <= before for before, after in variable_counts)
            and any(after < before for before, after in variable_counts)
        )
        record["role"] = "reduced" if proven else "attempted"
    else:
        record["role"] = None
    return record


def mis_sampling_rows(run_summaries):
    """Return one row per round with recorded sampling diagnostics."""
    return [
        {"run_id": run["run_id"], **row}
        for run in run_summaries
        for row in run["mis_sampling"]
    ]