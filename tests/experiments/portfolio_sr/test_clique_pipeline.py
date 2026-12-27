"""Reference model and pipeline coverage for substitution-cliques."""

from dataclasses import replace
from time import perf_counter
from types import SimpleNamespace

import pytest

from qreduce.experiments.artifacts import load_experiment_run
from qreduce.experiments.portfolio_sr.adapter import SharpePortfolioAdapter
from qreduce.experiments.portfolio_sr.execution import (
    _build_classical_solve_options,
    _build_mis_execution_options,
    _build_resolved_run_config,
    _run_sharpe,
)
from qreduce.experiments.portfolio_sr.graph_policy import default_sharpe_graph_policy
from qreduce.experiments.portfolio_sr.inputs import default_reduction_policy
from qreduce.experiments.portfolio_sr.models import SharpePortfolioProblem
from qreduce.experiments.portfolio_sr.relaxation import ContinuousSharpeModel
from qreduce.experiments.runner import run_experiment
from qreduce.reduction.context import GraphBuildContext
from qreduce.solving.residual import (
    ClassicalSolveResult,
    ClassicalSolverRegistry,
    ClassicalVariableType,
)
from qreduce.status import ClassicalSolverStatus, TerminalReason


@pytest.fixture
def problem():
    tickers = ("A", "B", "C", "D")
    return SharpePortfolioProblem(
        tickers=tickers,
        mean_returns=dict.fromkeys(tickers, 0.1),
        covariance=((0.04, 0.037, 0., 0.), (0.037, 0.04, 0., 0.),
                    (0., 0., 0.02, 0.018), (0., 0., 0.018, 0.02)),
        sectors=dict.fromkeys(tickers, "all"),
        upper_bounds=dict.fromkeys(tickers, 1.),
        min_selected_assets=2, max_positions=3, lower_bound=0.1,
    )


@pytest.fixture
def adapter():
    return SharpePortfolioAdapter(default_sharpe_graph_policy(edge_mode="substitution_cliques"))


def config(solver="scip", *, rounds=1, run_id="cliques"):
    mis = "dwave_simulated_annealing" if rounds else None
    policy = replace(default_reduction_policy(4, max_reduction_rounds=rounds, has_cardinality=True),
                     candidate_domain_min_items=2, candidate_domain_max_items=3,
                     target_binary_variables=0)
    return _build_resolved_run_config(
        run_id, reduction_policy=policy, mis_solver_id=mis,
        mis_execution=_build_mis_execution_options(rounds=rounds, mis_solver_id=mis),
        classical_solve=_build_classical_solve_options(classical_solver_id=solver),
    )


@pytest.mark.parametrize(("solver", "binding"), [("scip", "pyscipopt"), ("cplex", "cplex")])
def test_real_backend_roundtrip(problem, solver, binding, tmp_path):
    pytest.importorskip(binding)
    pytest.importorskip("dwave.samplers")
    policy = default_sharpe_graph_policy(edge_mode="substitution_cliques")
    inputs = SimpleNamespace(problem=problem, adapter=SharpePortfolioAdapter(policy), graph_policy=policy)
    experiment_config = config(solver)
    run = _run_sharpe(inputs, experiment_config, output_root=tmp_path, metadata={"graph_policy": policy.to_dict()})
    outcome = run.result
    assert outcome.run_result.run_status == "success", outcome.run_result.diagnostic_message
    round_result, = outcome.round_results
    assert round_result.postcheck_result.postcheck_feasible
    assert round_result.mis_execution_result is not None
    diagnostics = round_result.metrics["graph_build"]
    assert diagnostics["relaxation_status"] == "optimal"
    assert diagnostics["clique_size_distribution"] == {"2": 2}
    assert diagnostics["graph_statistics"]["edge_count"] == 2
    artifacts = load_experiment_run(run.run_directory)
    assert artifacts.round_results[0]["metrics"]["graph_build"] == diagnostics
    assert outcome.run_result.config_hash != experiment_config.config_hash()


def test_continuous_view_and_next_domain(problem, adapter):
    pytest.importorskip("pyscipopt")
    retained = ("A", "C", "D")
    manifest = adapter.build_fixing_manifest(problem, retained)
    restricted = adapter.restrict_problem(problem, retained, manifest)
    qp = ContinuousSharpeModel.from_problem(restricted)
    miqp = restricted.build_classical_model()
    assert qp.model.linear_constraints == miqp.linear_constraints
    assert qp.model.quadratic_objective == miqp.quadratic_objective
    assert qp.fixings == restricted.classical_fixings()
    assert all(v.variable_type is ClassicalVariableType.CONTINUOUS for v in qp.model.variables)
    assert [(v.lower_bound, v.upper_bound) for v in qp.model.variables] == [
        (v.lower_bound, v.upper_bound) for v in miqp.variables
    ]
    context = GraphBuildContext(config().classical_solve, "round-2", 1)
    graph = adapter.build_conflict_graph(restricted, context)
    assert graph.node_ids == retained
    assert graph.edges == (("C", "D"),)


def test_nonoptimal_relaxation_fails_before_mis(problem, adapter, tmp_path):
    requests = []

    class Nonoptimal:
        def solve(self, provider, request):
            assert isinstance(provider, ContinuousSharpeModel)
            requests.append(request)
            return ClassicalSolveResult(
                ClassicalSolverStatus.TIME_LIMIT_WITHOUT_FEASIBLE_INCUMBENT,
                TerminalReason.CLASSICAL_SOLVER_TIME_LIMITED, False, None, None, None,
                False, True, 0.0,
            )

    registry = ClassicalSolverRegistry(include_builtins=False)
    registry.register("scip", Nonoptimal)
    base = config()
    limited = replace(base, reduction=replace(base.reduction, max_end_to_end_runtime_seconds=12.0))
    run = run_experiment("portfolio_sr", problem, adapter, limited, output_root=tmp_path,
                         classical_solver_registry=registry)
    request, = requests
    assert 0 < request.effective_time_limit_seconds <= 12.0
    assert not request.model_export_enabled
    outcome = run.result.run_result
    assert outcome.terminal_reason == TerminalReason.GRAPH_CONSTRUCTION_FAILED
    assert "reference relaxation (scip)" in outcome.diagnostic_message
    round_result, = run.result.round_results
    assert round_result.mis_compilation_result is None
    assert round_result.metrics["graph_build"]["relaxation_status"] == "time_limit_without_feasible_incumbent"


def test_baseline_never_builds_graph(problem, adapter, tmp_path, monkeypatch):
    pytest.importorskip("pyscipopt")

    def unexpected(*_):
        pytest.fail("A baseline must not build the clique graph or solve the relaxation")

    monkeypatch.setattr(adapter, "build_conflict_graph", unexpected)
    run = run_experiment("portfolio_sr", problem, adapter, config(rounds=0), output_root=tmp_path)
    assert run.result.run_result.run_status == "success"
    assert not run.result.round_results


def test_expired_deadline_avoids_reference_solve(problem, adapter):
    registry = ClassicalSolverRegistry(include_builtins=False)

    class NeverSolve:
        def solve(self, *_):
            pytest.fail("Backend invoked after the graph construction deadline")

    registry.register("scip", NeverSolve)
    context = GraphBuildContext(config().classical_solve, "expired", 0, perf_counter() - 1, registry)
    with pytest.raises(ValueError, match="time limit exhausted"):
        adapter.build_conflict_graph(problem, context)
    assert context.metrics["relaxation_status"] == "time_limit"