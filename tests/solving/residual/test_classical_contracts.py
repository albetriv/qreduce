"""Tests for uniform residual classical-solver contracts."""

import pytest

from qreduce.solving.residual import ClassicalSolveRequest, ClassicalSolveResult
from qreduce.status import ClassicalSolverStatus, TerminalReason


def test_effective_time_limit_is_clamped_to_remaining_time_limit() -> None:
    """The solver cannot consume more than the end-to-end time_limit still available."""
    # Both finite: use minimum (5.0 < 30.0)
    request = ClassicalSolveRequest(
        run_id="run-001",
        round_index=0,
        time_limit_seconds=30.0,
        remaining_end_to_end_seconds=5.0,
        configured_end_to_end_runtime_seconds=60.0,
        mip_gap_tolerance=None,
        random_seed=None,
        threads=None,
        model_export_enabled=False,
        requested_solver_id="test",
    )

    assert request.effective_time_limit_seconds == 5.0
    assert request.is_unlimited is False
    assert request.is_time_limit_exhausted is False


def test_no_remaining_time_limit_forbids_backend_invocation() -> None:
    """A non-positive residual time_limit (with configured time_limit) forbids invocation."""
    # Time limit was configured (60.0) but is exhausted (remaining=0.0)
    request = ClassicalSolveRequest(
        run_id="run-001",
        round_index=0,
        time_limit_seconds=30.0,
        remaining_end_to_end_seconds=0.0,
        configured_end_to_end_runtime_seconds=60.0,
        mip_gap_tolerance=None,
        random_seed=None,
        threads=None,
        model_export_enabled=False,
        requested_solver_id="test",
    )

    assert request.effective_time_limit_seconds is None
    assert request.is_time_limit_exhausted is True
    assert request.is_unlimited is False


def test_unlimited_when_both_timeout_and_time_limit_are_zero() -> None:
    """When both timeout and time_limit are 0, the request is unlimited."""
    request = ClassicalSolveRequest(
        run_id="run-001",
        round_index=0,
        time_limit_seconds=0.0,
        remaining_end_to_end_seconds=0.0,
        configured_end_to_end_runtime_seconds=0.0,
        mip_gap_tolerance=None,
        random_seed=None,
        threads=None,
        model_export_enabled=False,
        requested_solver_id="test",
    )

    assert request.effective_time_limit_seconds is None
    assert request.is_unlimited is True
    assert request.is_time_limit_exhausted is False


def test_timeout_used_when_time_limit_unlimited() -> None:
    """When time_limit is unlimited (0) but timeout is finite, use timeout."""
    request = ClassicalSolveRequest(
        run_id="run-001",
        round_index=0,
        time_limit_seconds=10.0,
        remaining_end_to_end_seconds=0.0,
        configured_end_to_end_runtime_seconds=0.0,
        mip_gap_tolerance=None,
        random_seed=None,
        threads=None,
        model_export_enabled=False,
        requested_solver_id="test",
    )

    assert request.effective_time_limit_seconds == 10.0
    assert request.is_unlimited is False


def test_remaining_time_limit_used_when_timeout_unlimited() -> None:
    """When timeout is unlimited (0) but time_limit is finite, use remaining time_limit."""
    request = ClassicalSolveRequest(
        run_id="run-001",
        round_index=0,
        time_limit_seconds=0.0,
        remaining_end_to_end_seconds=30.0,
        configured_end_to_end_runtime_seconds=60.0,
        mip_gap_tolerance=None,
        random_seed=None,
        threads=None,
        model_export_enabled=False,
        requested_solver_id="test",
    )

    assert request.effective_time_limit_seconds == 30.0
    assert request.is_unlimited is False


def test_failed_classical_result_requires_a_terminal_reason() -> None:
    """Failure states cannot omit the reason required by artifacts."""
    with pytest.raises(ValueError, match="requires a terminal reason"):
        ClassicalSolveResult(
            classical_solver_status=ClassicalSolverStatus.FAILED,
            terminal_reason=None,
            solver_claimed_feasible=False,
            objective_value=None,
            best_bound=None,
            gap=None,
            is_optimal=False,
            is_time_limited=False,
            runtime_seconds=0.0,
            requested_solver_id="test",
        )

    result = ClassicalSolveResult(
        classical_solver_status=ClassicalSolverStatus.INFEASIBLE,
        terminal_reason=TerminalReason.CLASSICAL_SOLVER_INFEASIBLE,
        solver_claimed_feasible=False,
        objective_value=None,
        best_bound=None,
        gap=None,
        is_optimal=False,
        is_time_limited=False,
        runtime_seconds=0.0,
        requested_solver_id="test",
    )
    assert result.to_dict()["terminal_reason"] == "classical_solver_infeasible"