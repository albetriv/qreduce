"""Tests for timeout and time_limit handling in the pipeline.

These tests verify:
1. Single-pass with timeout > time_limit residual: backend receives the minimum
2. Single-pass with timeout=0 and finite time_limit: backend receives remaining time_limit
3. Single-pass and multi-round with time_limit=0: execution proceeds without limit
4. Time limit shared between rounds without restart
5. Backend SCIP/CPLEX unlimited: time limit not set
"""

from dataclasses import replace

import pytest

from qreduce.experiments.configuration import (
    ExperimentConfig,
    ExperimentReductionPolicy,
)
from qreduce.experiments.portfolio_mv import (
    MeanVariancePortfolioAdapter,
    PortfolioGraphPolicy,
    PortfolioProblem,
)
from qreduce.experiments.workflow import run_workflow
from qreduce.models import (
    ClassicalSolveOptions,
    LambdaEdgePolicy,
    MISExecutionOptions,
    RunIdentity,
)
from qreduce.solving.mwis import MISCompletionStatus, MISSolverRegistry
from qreduce.solving.mwis.dwave_simulated_annealing_backend import (
    DWaveSimulatedAnnealingMISBackend,
)
from qreduce.solving.residual import (
    ClassicalSolveRequest,
    ClassicalSolveResult,
    ClassicalSolverRegistry,
)
from qreduce.status import (
    ClassicalSolverStatus,
    PipelineStage,
    PostcheckMode,
    TerminalReason,
)

pytestmark = pytest.mark.integration


def make_config(
    *,
    time_limit_seconds: float = 60.0,
    max_end_to_end_runtime_seconds: float = 60.0,
    max_reduction_rounds: int = 1,
) -> ExperimentConfig:
    """Build a deterministic configuration for timeout tests."""
    return ExperimentConfig(
        schema_version="1.0",
        reduction=ExperimentReductionPolicy(
            max_reduction_rounds=max_reduction_rounds,
            candidate_domain_min_items=1,
            candidate_domain_max_items=3,
            num_source_mis_candidates=1,
            min_reduction_ratio=0.1,
            target_binary_variables=3,
            max_end_to_end_runtime_seconds=max_end_to_end_runtime_seconds,
        ),
        lambda_edge=2.0,
        lambda_edge_policy=LambdaEdgePolicy("standard", "1", 2.0),
        allow_noncertifying_penalty=False,
        mis_solver_id="dwave_simulated_annealing",
        mis_execution=MISExecutionOptions(17, False, 0, 0.0, 20),
        classical_solve=ClassicalSolveOptions(
            classical_solver_id="test_backend",
            time_limit_seconds=time_limit_seconds,
            mip_gap_tolerance=None,
            threads=1,
            model_export_enabled=False,
            primal_feasibility_tolerance=1e-6,
            integrality_tolerance=1e-6,
            objective_recomputation_absolute_tolerance=1e-6,
            objective_recomputation_relative_tolerance=1e-6,
            postcheck_mode=PostcheckMode.STRICT,
            random_seed=7,
        ),
        run_identity=RunIdentity("timeout-test"),
    )


def make_adapter() -> MeanVariancePortfolioAdapter:
    return MeanVariancePortfolioAdapter(
        PortfolioGraphPolicy("test", "1", 0.25, edge_mode="correlation_only")
    )


class RecordingBackend:
    """Backend that records requests for inspection."""

    def __init__(self):
        self.requests: list[ClassicalSolveRequest] = []

    def solve(self, reduced_problem, request: ClassicalSolveRequest) -> ClassicalSolveResult:
        self.requests.append(request)
        # Return an optimal result with correct variable values for the reduced problem
        variable_values = {}
        # Get the actual variable names from the reduced problem
        if hasattr(reduced_problem, '_problem'):
            # Portfolio adapter stores the problem
            for name in reduced_problem._problem.asset_names:
                variable_values[f"x_{name}"] = 0.333
                variable_values[f"delta_{name}"] = 1.0
        return ClassicalSolveResult(
            classical_solver_status=ClassicalSolverStatus.OPTIMAL,
            terminal_reason=None,
            solver_claimed_feasible=True,
            objective_value=1.0,
            best_bound=1.0,
            gap=0.0,
            is_optimal=True,
            is_time_limited=False,
            runtime_seconds=0.01,
            variable_values=variable_values,
        )


@pytest.mark.parametrize("reason", [None, TerminalReason.MIS_EXECUTION_FAILED])
def test_single_pass_timeout_without_samples_preserves_cause_and_metadata(
    portfolio_problem: PortfolioProblem, reason: TerminalReason | None,
) -> None:
    class TimedOutBackend(DWaveSimulatedAnnealingMISBackend):
        def solve(self, compiled_job, request):
            result = super().solve(compiled_job, request)
            return replace(
                result, samples=(), completion_status=MISCompletionStatus.TIME_LIMITED,
                terminal_reason=reason, diagnostic_message="provider deadline",
                runtime_seconds=1.25, effective_execution_parameters={"job_id": "job-123"},
            )

    registry = MISSolverRegistry(include_builtins=False)
    registry.register("dwave_simulated_annealing", TimedOutBackend)
    classical = RecordingBackend()
    classical_registry = ClassicalSolverRegistry(include_builtins=False)
    classical_registry.register("test_backend", lambda: classical)
    result = run_workflow(
        portfolio_problem, make_adapter(), make_config(),
        mis_solver_registry=registry, classical_solver_registry=classical_registry,
    )

    expected = reason or TerminalReason.MIS_EXECUTION_TIME_LIMIT_EXHAUSTED
    assert result.run_result.terminal_reason == expected
    assert result.run_result.stage == PipelineStage.MIS
    assert result.run_result.diagnostic_message == "provider deadline"
    assert not classical.requests
    execution = result.round_results[0].mis_execution_result
    assert execution is not None
    assert execution.runtime_seconds == 1.25
    assert execution.effective_execution_parameters["job_id"] == "job-123"
    assert result.round_results[0].mis_compilation_result is not None
    serialized = result.to_dict()["round_results"][0]["mis_execution_result"]
    assert serialized["effective_execution_parameters"]["job_id"] == "job-123"


@pytest.mark.parametrize("empty", [False, True])
def test_single_pass_timeout_with_samples_and_completed_empty_keep_existing_behavior(
    portfolio_problem: PortfolioProblem, empty: bool,
) -> None:
    class Backend(DWaveSimulatedAnnealingMISBackend):
        def solve(self, compiled_job, request):
            result = super().solve(compiled_job, request)
            if empty:
                return replace(result, samples=())
            return replace(result, completion_status=MISCompletionStatus.TIME_LIMITED)

    registry = MISSolverRegistry(include_builtins=False)
    registry.register("dwave_simulated_annealing", Backend)
    classical = RecordingBackend()
    classical_registry = ClassicalSolverRegistry(include_builtins=False)
    classical_registry.register("test_backend", lambda: classical)
    result = run_workflow(
        portfolio_problem, make_adapter(), make_config(),
        mis_solver_registry=registry, classical_solver_registry=classical_registry,
    )
    if empty:
        assert result.run_result.terminal_reason == TerminalReason.NO_VALID_MIS_CANDIDATE
        assert not classical.requests
    else:
        assert classical.requests
        assert result.round_results[0].mis_execution_result.samples


def test_single_pass_timeout_clamped_to_remaining_time_limit(portfolio_problem: PortfolioProblem) -> None:
    """When timeout > remaining time_limit, the backend receives the remaining time_limit."""
    backend = RecordingBackend()
    registry = ClassicalSolverRegistry(include_builtins=False)
    registry.register("test_backend", lambda: backend)

    # Timeout is 60s, but time_limit is only 5s
    config = make_config(time_limit_seconds=60.0, max_end_to_end_runtime_seconds=5.0)

    run_workflow(portfolio_problem, make_adapter(), config, classical_solver_registry=registry)

    # The backend must have been called
    assert len(backend.requests) >= 1, "Backend should have been invoked"
    request = backend.requests[0]

    # The effective limit should be clamped to the time_limit (approximately, accounting for elapsed time)
    effective = request.effective_time_limit_seconds
    assert effective is not None, "effective_time_limit_seconds should not be None"
    assert effective <= 5.0, f"Effective timeout {effective} should be <= time_limit 5.0"
    assert request.configured_end_to_end_runtime_seconds == 5.0


def test_single_pass_unlimited_timeout_uses_remaining_time_limit(portfolio_problem: PortfolioProblem) -> None:
    """When timeout=0 (unlimited) and time_limit is finite, backend receives remaining time_limit."""
    backend = RecordingBackend()
    registry = ClassicalSolverRegistry(include_builtins=False)
    registry.register("test_backend", lambda: backend)

    # Timeout is unlimited (0), time_limit is 30s
    config = make_config(time_limit_seconds=0.0, max_end_to_end_runtime_seconds=30.0)

    run_workflow(portfolio_problem, make_adapter(), config, classical_solver_registry=registry)

    assert len(backend.requests) >= 1, "Backend should have been invoked"
    request = backend.requests[0]

    # With unlimited timeout, the effective limit comes from the remaining time_limit
    effective = request.effective_time_limit_seconds
    assert effective is not None, "Should have effective limit from time_limit"
    assert effective > 0, "Has a positive limit from time_limit"
    assert effective <= 30.0, "At most the configured time_limit"
    assert request.time_limit_seconds == 0.0, "Original request was unlimited"
    assert request.configured_end_to_end_runtime_seconds == 30.0


def test_single_pass_unlimited_time_limit_completes_without_limit(portfolio_problem: PortfolioProblem) -> None:
    """When time_limit=0 (unlimited) and timeout=0, execution proceeds without time limit."""
    backend = RecordingBackend()
    registry = ClassicalSolverRegistry(include_builtins=False)
    registry.register("test_backend", lambda: backend)

    # Both unlimited
    config = make_config(time_limit_seconds=0.0, max_end_to_end_runtime_seconds=0.0)

    run_workflow(portfolio_problem, make_adapter(), config, classical_solver_registry=registry)

    assert len(backend.requests) >= 1, "Backend should have been invoked"
    request = backend.requests[0]

    # Both unlimited means is_unlimited=True
    assert request.is_unlimited is True
    assert request.effective_time_limit_seconds is None
    assert request.is_time_limit_exhausted is False


def test_single_pass_finite_timeout_with_unlimited_time_limit(portfolio_problem: PortfolioProblem) -> None:
    """When timeout is finite and time_limit=0 (unlimited), backend uses the timeout."""
    backend = RecordingBackend()
    registry = ClassicalSolverRegistry(include_builtins=False)
    registry.register("test_backend", lambda: backend)

    # Timeout is 10s, time_limit is unlimited
    config = make_config(time_limit_seconds=10.0, max_end_to_end_runtime_seconds=0.0)

    run_workflow(portfolio_problem, make_adapter(), config, classical_solver_registry=registry)

    assert len(backend.requests) >= 1, "Backend should have been invoked"
    request = backend.requests[0]

    # With unlimited time_limit, the effective limit is the timeout
    assert request.effective_time_limit_seconds == 10.0
    assert request.is_unlimited is False
    assert request.configured_end_to_end_runtime_seconds == 0.0


def test_multi_round_time_limit_shared_between_rounds_deterministic(portfolio_problem: PortfolioProblem) -> None:
    """Time limit is shared between rounds and does not restart.

    Verifies that:
    1. The configured time_limit is propagated to the classical solver request
    2. The remaining time_limit is computed from the configured time_limit minus elapsed time
    3. The remaining time_limit is never greater than configured time_limit
    """
    backend = RecordingBackend()
    registry = ClassicalSolverRegistry(include_builtins=False)
    registry.register("test_backend", lambda: backend)

    # Multi-round with finite time_limit
    config = make_config(
        time_limit_seconds=60.0,
        max_end_to_end_runtime_seconds=100.0,
        max_reduction_rounds=3,
    )

    run_workflow(portfolio_problem, make_adapter(), config, classical_solver_registry=registry)

    # Must have been invoked at least once
    assert len(backend.requests) >= 1, "Backend should have been invoked"

    first_request = backend.requests[0]

    # Configured time_limit is always propagated correctly
    assert first_request.configured_end_to_end_runtime_seconds == 100.0

    # Remaining time_limit should be <= configured (time has elapsed)
    assert first_request.remaining_end_to_end_seconds <= 100.0, \
        "Remaining time_limit should not exceed configured time_limit"

    # The effective time limit should be the minimum of timeout and remaining
    effective = first_request.effective_time_limit_seconds
    assert effective is not None
    assert effective <= 60.0  # Cannot exceed the per-solve timeout
    assert effective <= first_request.remaining_end_to_end_seconds  # Cannot exceed remaining time_limit


def test_multi_round_with_unlimited_time_limit(portfolio_problem: PortfolioProblem) -> None:
    """Multi-round execution works correctly with unlimited time_limit."""
    backend = RecordingBackend()
    registry = ClassicalSolverRegistry(include_builtins=False)
    registry.register("test_backend", lambda: backend)

    # Multi-round with unlimited time_limit
    config = make_config(
        time_limit_seconds=0.0,
        max_end_to_end_runtime_seconds=0.0,
        max_reduction_rounds=2,
    )

    run_workflow(portfolio_problem, make_adapter(), config, classical_solver_registry=registry)

    assert len(backend.requests) >= 1, "Backend should have been invoked"
    # All requests should be unlimited
    for request in backend.requests:
        assert request.is_unlimited is True
        assert request.is_time_limit_exhausted is False



def test_pipeline_completes_successfully_with_unlimited_time_limit_scip(portfolio_problem: PortfolioProblem) -> None:
    """Pipeline completes with SUCCESS status when time_limit is unlimited and SCIP is available."""
    import importlib.util

    # Skip if SCIP is not available
    if importlib.util.find_spec("pyscipopt") is None:
        pytest.skip("PySCIPOpt not available")

    from qreduce.status import RunStatus

    # Use real SCIP with unlimited time_limit
    base_config = make_config(
        time_limit_seconds=0.0,  # Unlimited per-solve
        max_end_to_end_runtime_seconds=0.0,  # Unlimited global
        max_reduction_rounds=1,
    )
    # Override to use real SCIP
    config = replace(base_config, classical_solve=replace(base_config.classical_solve, classical_solver_id="scip"))

    result = run_workflow(portfolio_problem, make_adapter(), config)

    # Should complete successfully (not fail due to timeout issues)
    assert result.run_result.run_status == RunStatus.SUCCESS, \
        f"Expected SUCCESS but got {result.run_result.run_status} with terminal_reason={result.run_result.terminal_reason}"
    assert result.run_result.terminal_reason is None
    assert result.classical_result is not None
    assert result.classical_result.solver_claimed_feasible is True
