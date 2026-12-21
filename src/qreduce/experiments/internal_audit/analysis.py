"""Project validated artifacts into benchmark and UIX comparison records."""

import re
from math import isfinite

from qreduce.experiments.artifacts import ExperimentRunArtifacts, load_experiment_run

from .formulation import FORMULATION, audit_id


def _number(value):
    return value if type(value) in (float, int) and isfinite(value) and value >= 0 else None


def comparison_record(artifacts: ExperimentRunArtifacts) -> dict:
    """Return metrics and a plan only when the persisted strict post-check passed."""
    if artifacts.manifest["experiment_id"] != "internal_audit":
        raise ValueError("Not an internal audit experiment.")
    metadata = artifacts.experiment_metadata
    digest = metadata.get("sha256")
    areas, interventions = metadata.get("areas"), metadata.get("interventions")
    if (not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)
            or metadata.get("formulation") != FORMULATION
            or type(areas) is not int or type(interventions) is not int
            or not isinstance(artifacts.problem, dict)
            or not isinstance(artifacts.problem.get("coverage"), list)
            or not isinstance(artifacts.problem.get("costs"), list)
            or areas != len(artifacts.problem["coverage"]) or interventions != len(artifacts.problem["costs"])
            or min(areas, interventions) <= 0):
        raise ValueError("Invalid internal audit instance metadata.")
    result = artifacts.result
    run = result.get("run_result") or {}
    classical = result.get("classical_result") or {}
    postcheck = result.get("postcheck_result") or {}
    status = artifacts.manifest["run_status"]
    if run.get("run_status") != status:
        raise ValueError("Run status does not match manifest.")
    objective = _number(postcheck.get("objective_recomputed"))
    verified = (status in {"success", "partial_success"} and run.get("postcheck_status") == "passed"
                and postcheck.get("postcheck_feasible") is True and objective is not None
                and result.get("objective_sense") == "minimize")
    selected = None
    if verified:
        values = classical.get("variable_values") or {}
        names = [audit_id(i) for i in range(interventions)]
        if any(type(values.get(name)) not in (int, float) or not isfinite(values[name]) for name in names):
            raise ValueError("Verified run is missing its full binary vector.")
        selected = [name for name in names if values[name] > 0.5]
    diagnostics = {row["metric_id"]: row["value"] for row in result.get("domain_evaluation_metrics") or []}
    reference_data = metadata.get("reference")
    reference = _number(reference_data.get("objective")) if isinstance(reference_data, dict) else None
    before = (result.get("original_variable_counts") or {}).get("binary_free")
    after = (result.get("residual_variable_counts") or {}).get("binary_free")
    role = "baseline" if artifacts.is_classical_only else "reduced" if (
        type(before) is int and type(after) is int and 0 <= after < before) else "attempted"
    return {
        "id": artifacts.manifest["run_id"], "role": role, "status": status,
        "instance_hash": digest, "formulation": FORMULATION, "objective_sense": result.get("objective_sense"),
        "areas": areas, "covered_areas": diagnostics.get("covered_areas") if verified else None,
        "selected_audits": selected, "postcheck_passed": verified, "objective": objective if verified else None,
        "reference": reference, "difference_from_reference": objective - reference if verified and reference is not None else None,
        "original_binary_free": before, "residual_binary_free": after,
        "original_integer_free": 0 if before is not None else None,
        "residual_integer_free": 0 if after is not None else None,
        "original_continuous_free": 0 if before is not None else None,
        "residual_continuous_free": 0 if after is not None else None,
        "diagnostic": run.get("diagnostic_message"), "terminal_reason": run.get("terminal_reason"),
        "rounds": artifacts.reduction_round_count, "recovery_attempts": list(artifacts.recovery_attempts),
        "end_to_end_seconds": _number((result.get("metrics") or {}).get("end_to_end_runtime_seconds")),
        "graph_build_seconds": _number(metadata.get("graph_build_seconds")),
        "classical_result": {key: classical[key] for key in (
            "effective_solver_id", "classical_solver_status", "terminal_reason", "is_time_limited",
            "solution_determined_by_preparation", "effective_solver_parameters",
        ) if key in classical} | {key: _number(classical.get(key)) for key in ("runtime_seconds", "gap")},
    }


def summary(run_directory) -> dict:
    """Analyze a completed run without executing the solver."""
    return comparison_record(load_experiment_run(run_directory))