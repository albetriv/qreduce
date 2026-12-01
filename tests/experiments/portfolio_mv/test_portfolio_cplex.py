"""Tests for lazy CPLEX backend failure behavior without requiring CPLEX."""

from qreduce.experiments.portfolio_mv import (
    MeanVariancePortfolioAdapter,
    PortfolioGraphPolicy,
    PortfolioProblem,
)
from qreduce.solving.residual import ClassicalSolveRequest, CplexClassicalBackend
from qreduce.status import ClassicalSolverStatus, TerminalReason


def make_request(
    *,
    remaining_time_limit: float = 10.0,
    configured_time_limit: float = 60.0,
) -> ClassicalSolveRequest:
    return ClassicalSolveRequest(
        run_id="run-001",
        round_index=0,
        time_limit_seconds=10.0,
        remaining_end_to_end_seconds=remaining_time_limit,
        configured_end_to_end_runtime_seconds=configured_time_limit,
        mip_gap_tolerance=None,
        random_seed=7,
        threads=1,
        model_export_enabled=False,
        requested_solver_id="cplex",
    )


def make_residual_problem(problem: PortfolioProblem):
    adapter = MeanVariancePortfolioAdapter(PortfolioGraphPolicy("policy", "1", 0.25, edge_mode="correlation_only"))
    retained = ("asset-a", "asset-b")
    return adapter.restrict_problem(problem, retained, adapter.build_fixing_manifest(problem, retained))


def test_missing_cplex_binding_returns_explicit_unavailable(monkeypatch, portfolio_problem: PortfolioProblem) -> None:
    """CPLEX absence is observable and never selects an alternate solver."""

    def raise_missing_binding(module_name: str):
        assert module_name == "cplex"
        raise ModuleNotFoundError("No module named 'cplex'", name="cplex")

    monkeypatch.setattr("qreduce.solving.residual.cplex_backend._import_module", raise_missing_binding)

    result = CplexClassicalBackend().solve(make_residual_problem(portfolio_problem), make_request())

    assert result.classical_solver_status is ClassicalSolverStatus.UNAVAILABLE
    assert result.terminal_reason is TerminalReason.CLASSICAL_BACKEND_UNAVAILABLE
    assert result.solver_claimed_feasible is False


def test_nonpositive_time_limit_skips_even_the_lazy_cplex_import(monkeypatch, portfolio_problem: PortfolioProblem) -> None:
    """Time limit exhaustion prevents model creation and optional runtime import."""

    def unexpected_import(module_name: str):
        raise AssertionError(f"unexpected optional import: {module_name}")

    monkeypatch.setattr("qreduce.solving.residual.cplex_backend._import_module", unexpected_import)

    # Time limit was configured (60.0) but is now exhausted (remaining=0.0)
    result = CplexClassicalBackend().solve(
        make_residual_problem(portfolio_problem),
        make_request(remaining_time_limit=0.0, configured_time_limit=60.0),
    )

    assert result.classical_solver_status is ClassicalSolverStatus.NOT_RUN
    assert result.terminal_reason is TerminalReason.END_TO_END_TIME_LIMIT_EXHAUSTED


def test_unusable_cplex_license_returns_explicit_unavailable(monkeypatch, portfolio_problem: PortfolioProblem) -> None:
    """An importable binding without a usable license is not reported as a solver failure."""

    class LicenseFailingCplexModule:
        class Cplex:
            def __init__(self) -> None:
                raise RuntimeError("CPLEX license is unavailable")

    monkeypatch.setattr("qreduce.solving.residual.cplex_backend._import_module", lambda _: LicenseFailingCplexModule)

    result = CplexClassicalBackend().solve(make_residual_problem(portfolio_problem), make_request())

    assert result.classical_solver_status is ClassicalSolverStatus.UNAVAILABLE
    assert result.terminal_reason is TerminalReason.CLASSICAL_BACKEND_UNAVAILABLE


def test_unsupported_problem_structure_fails_before_importing_cplex(monkeypatch) -> None:
    """The backend does not pass arbitrary opaque problems to the CPLEX binding."""

    def unexpected_import(module_name: str):
        raise AssertionError(f"unexpected optional import: {module_name}")

    monkeypatch.setattr("qreduce.solving.residual.cplex_backend._import_module", unexpected_import)

    result = CplexClassicalBackend().solve(object(), make_request())

    assert result.classical_solver_status is ClassicalSolverStatus.FAILED
    assert result.terminal_reason is TerminalReason.UNSUPPORTED_PROBLEM_STRUCTURE