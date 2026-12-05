"""Coverage for the larger persisted portfolio experiment using unified API."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from qreduce.experiments import load_experiment_run
from qreduce.experiments.configuration import ExperimentReductionPolicy
from qreduce.experiments.portfolio_mv.analysis import load_multi_round_correlation_data
from qreduce.experiments.portfolio_mv.execution import run_portfolio_experiment


def _multi_round_policy(asset_count: int, max_rounds: int = 3) -> ExperimentReductionPolicy:
    """Create a multi-round reduction policy."""
    return ExperimentReductionPolicy(
        max_reduction_rounds=max_rounds,
        candidate_domain_min_items=1,
        candidate_domain_max_items=asset_count,
        num_source_mis_candidates=1,
        min_reduction_ratio=0.1,
        target_binary_variables=0,
        max_end_to_end_runtime_seconds=60.0,
    )


def test_multi_round_portfolio_publishes_larger_instance(tmp_path):
    run = run_portfolio_experiment(
        "larger", mis_solver_id="dwave_simulated_annealing",
        output_root=tmp_path,
        reduction_policy=_multi_round_policy(30),
    )
    artifacts = load_experiment_run(run.run_directory)
    # With unified pipeline, has_reduction is True for any run with rounds
    assert artifacts.has_reduction
    assert artifacts.reduction_round_count >= 1  # May stop at first successful round
    assert len(artifacts.problem["asset_ids"]) == 30
    assert artifacts.config["reduction"]["max_reduction_rounds"] == 3
    assert len(artifacts.round_results) == artifacts.manifest["round_count"]
    assert artifacts.round_results
    asset_ids, correlation, graph = load_multi_round_correlation_data(run.run_directory)
    assert len(asset_ids) == len(correlation) == 30
    # Diagonal should be 1.0
    assert correlation[0][0] == pytest.approx(1.0)
    # With factorial model, correlations exist but are not fixed values - just verify structure
    assert -1 <= correlation[0][1] <= 1
    assert -1 <= correlation[0][3] <= 1
    compilation = artifacts.round_results[0]["mis_compilation_result"]
    if compilation and compilation["compiled_job"]:
        assert graph is not None
        persisted = compilation["compiled_job"]["compiled_problem"]["graph"]["edges"]
        assert graph.edges == tuple(tuple(edge) for edge in persisted)
    else:
        assert graph is None


@pytest.mark.parametrize("count", [True, 5, 3.5])
def test_multi_round_portfolio_rejects_invalid_size(tmp_path, count):
    with pytest.raises(ValueError, match="asset_count"):
        run_portfolio_experiment(
            "invalid", mis_solver_id="dwave_simulated_annealing",
            output_root=tmp_path,
            asset_count=count,
            reduction_policy=_multi_round_policy(30),
        )


def test_correlation_remains_available_without_compiled_graph(tmp_path, monkeypatch):
    run = run_portfolio_experiment(
        "no-graph", mis_solver_id="dwave_simulated_annealing",
        output_root=tmp_path,
        asset_count=6,
        reduction_policy=_multi_round_policy(6),
    )
    artifacts = load_experiment_run(run.run_directory)
    monkeypatch.setattr(
        "qreduce.experiments.portfolio_mv.analysis.load_experiment_run",
        lambda _: replace(artifacts, round_results=()),
    )
    asset_ids, correlation, graph = load_multi_round_correlation_data(run.run_directory)
    assert len(asset_ids) == len(correlation) == 6
    assert graph is None


def test_notebook_displays_persisted_round_and_partial_failure(tmp_path, monkeypatch):
    run = run_portfolio_experiment(
        "notebook", mis_solver_id="dwave_simulated_annealing",
        output_root=tmp_path,
        asset_count=6,
        reduction_policy=_multi_round_policy(6),
    )
    artifacts = load_experiment_run(run.run_directory)
    from qreduce.experiments.portfolio_mv.analysis import (
        load_portfolio_solution_analysis,
    )
    from qreduce.notebooks.portfolio_mv import load_run_view, run_summary

    analysis = load_portfolio_solution_analysis(run.run_directory)
    partial = {"round_index": 1}
    monkeypatch.setattr(
        "qreduce.notebooks.portfolio_mv.load_portfolio_solution_analysis",
        lambda _: replace(analysis, artifacts=replace(artifacts, round_results=(artifacts.round_results[0], partial))),
    )
    notebook_path = (
        Path(__file__).resolve().parents[3]
        / "notebooks/experiments/portfolio_mv/ptf_12_reduce_pasqual_pulser.ipynb"
    )
    notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
    cell = next(cell for cell in notebook["cells"] if cell.get("id") == "portfolio-mv-03")
    source = "".join(cell["source"])
    calls = []
    for round_index in (0, 1):
        namespace = {
            "OUTPUT_ROOT": tmp_path,
            "load_run_view": lambda root, _run_id, *_args: load_run_view(root, "notebook", round_index),
            "run_summary": run_summary,
            "display_vertical": lambda values, **kwargs: calls.append((values, kwargs)),
        }
        # Execute the presentation cell with persisted and partially populated rounds.
        exec(compile(source.replace('BASELINE_RUN_ID = "ptf_12_classic"', 'BASELINE_RUN_ID = None'),
                     str(notebook_path), "exec"), namespace)  # noqa: S102
    assert calls[0][0]["round"] == artifacts.round_results[0]["round_index"]
    assert calls[0][0]["stato"] == artifacts.manifest["run_status"]
    assert calls[2][0]["round"] == 1
    assert calls[2][0]["nodi_grafo"] is None