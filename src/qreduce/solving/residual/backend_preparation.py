"""Share preparation outcomes, budget accounting and lifting across native backends."""

from dataclasses import replace

from qreduce.status import ClassicalSolverStatus, TerminalReason

from .contracts import ClassicalSolveRequest, ClassicalSolveResult
from .preparation import PreparationStatus, PreparedResidual


def remaining_request(
    request: ClassicalSolveRequest, elapsed: float
) -> ClassicalSolveRequest:
    """Debit elapsed time from the global budget, not the native solve timeout."""
    if request.configured_end_to_end_runtime_seconds == 0:
        return request
    return replace(
        request,
        remaining_end_to_end_seconds=request.remaining_end_to_end_seconds - elapsed,
    )


def preparation_result(
    prepared: PreparedResidual,
    request: ClassicalSolveRequest,
    elapsed: float,
) -> ClassicalSolveResult | None:
    """Return a terminal result when preparation proves it or the budget is spent."""
    audit = prepared.audit
    if request.is_time_limit_exhausted:
        status = ClassicalSolverStatus.NOT_RUN
        reason = TerminalReason.END_TO_END_TIME_LIMIT_EXHAUSTED
        diagnostic = "The end-to-end time limit was exhausted before the native solve."
    elif audit.status is PreparationStatus.INFEASIBLE:
        status = ClassicalSolverStatus.INFEASIBLE
        reason = TerminalReason.CLASSICAL_SOLVER_INFEASIBLE
        diagnostic = f"Residual preparation found a violated constant row: {audit.violated_row!r}."
    elif audit.status is PreparationStatus.FULLY_FIXED:
        status = ClassicalSolverStatus.OPTIMAL
        reason = None
        diagnostic = "Residual preparation determined the complete solution without a native solve."
    else:
        return None
    optimal = status is ClassicalSolverStatus.OPTIMAL
    return ClassicalSolveResult(
        status,
        reason,
        False,
        audit.objective_offset if optimal else None,
        audit.objective_offset if optimal else None,
        0.0 if optimal else None,
        optimal,
        False,
        elapsed,
        variable_values=prepared.reconstruct({}) if optimal else {},
        remaining_time_at_start_seconds=request.remaining_end_to_end_seconds,
        diagnostic_message=diagnostic,
        requested_solver_id=request.requested_solver_id,
        preparation=audit,
    )


def attach_preparation(
    result: ClassicalSolveResult,
    prepared: PreparedResidual,
    elapsed: float,
    *,
    native_columns: int | None = None,
    native_rows: int | None = None,
) -> ClassicalSolveResult:
    """Attach audit data and lift complete native solutions only."""
    return replace(
        result,
        variable_values=(
            prepared.reconstruct(result.variable_values)
            if result.solver_claimed_feasible
            else result.variable_values
        ),
        preparation=prepared.audit,
        preparation_runtime_seconds=elapsed,
        native_columns_before_presolve=native_columns,
        native_rows_before_presolve=native_rows,
    )
