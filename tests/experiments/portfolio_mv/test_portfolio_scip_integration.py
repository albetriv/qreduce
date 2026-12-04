"""Optional live test for the portfolio experiment's default SCIP solver."""

import importlib.util
import json

import pytest

from qreduce.experiments.portfolio_mv.execution import run_portfolio_experiment
from qreduce.status import ClassicalSolverStatus, RunStatus

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        importlib.util.find_spec("pyscipopt") is None,
        reason="Optional PySCIPOpt binding is not installed.",
    ),
]


def test_default_portfolio_path_solves_with_scip(tmp_path) -> None:
    """The default local-MIS portfolio run translates its MIQP for SCIP."""
    run = run_portfolio_experiment(
        "scip-integration", mis_solver_id="dwave_simulated_annealing", output_root=tmp_path,
        model_export_enabled=True,
    )

    assert run.result.run_result.run_status in {
        RunStatus.SUCCESS,
        RunStatus.PARTIAL_SUCCESS,
    }
    assert run.result.run_result.adoption_status.value == "adopted"
    assert run.result.original_problem_optimality_claim == "none"
    assert run.result.original_dual_bound is None
    assert run.result.original_primal_bound is not None
    assert run.result.residual_problem_optimality_claim == "certified_optimal"
    assert run.result.classical_result is not None
    assert run.result.classical_result.requested_solver_id == "scip"
    assert run.result.classical_result.effective_solver_id == "scip"
    assert run.result.classical_result.classical_solver_status is ClassicalSolverStatus.OPTIMAL
    # Default is 30 assets
    assert run.result.original_variable_counts.binary_free == 30
    assert run.result.residual_variable_counts.binary_free == len(run.result.final_retained_item_ids)
    assert run.result.residual_variable_counts.continuous_free == len(run.result.final_retained_item_ids)
    artifact = json.loads((run.run_directory / "run_result.json").read_text())["classical_result"]
    audit = artifact["preparation"]
    assert audit["fixed_values"] == {
        name: value for entry in run.result.cumulative_fixing_manifest.entries
        for name, value in entry.variable_values.items()
    }
    assert audit["fixed_values"] and len(artifact["variable_values"]) == audit["before"]["columns"]
    assert audit["after"]["columns"] == 2 * len(run.result.final_retained_item_ids)
    assert artifact["native_columns_before_presolve"] == audit["after"]["columns"] + 1
    assert artifact["native_rows_before_presolve"] == audit["after"]["rows"] + 1
    model_path = run.run_directory / "residual_model.lp"
    assert artifact["model_export_path"] == str(model_path.resolve())
    assert model_path.is_file()