"""Continuous reference solve for the substitution-cliques graph policy."""

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace
from time import perf_counter

from qreduce.reduction.context import GraphBuildContext
from qreduce.solving.residual import (
    ClassicalOptimizationModel,
    ClassicalSolveRequest,
    ClassicalVariableType,
    LinearConstraintSense,
    builtin_classical_solver_registry,
)
from qreduce.status import ClassicalSolverStatus

from .models import TransformedSharpeProblem


@dataclass(frozen=True, slots=True)
class ContinuousSharpeModel:
    """Solver model provider preserving the original rows and cumulative fixings."""

    model: ClassicalOptimizationModel
    fixings: tuple[tuple[str, float], ...]

    @classmethod
    def from_problem(cls, problem: TransformedSharpeProblem) -> "ContinuousSharpeModel":
        """Replace each selection binary's type without changing its bounds."""
        model = problem.build_classical_model()
        variables = tuple(
            replace(variable, variable_type=ClassicalVariableType.CONTINUOUS)
            if variable.variable_type is ClassicalVariableType.BINARY else variable
            for variable in model.variables
        )
        return cls(replace(model, variables=variables), problem.classical_fixings())

    def build_classical_model(self) -> ClassicalOptimizationModel:
        """Return the relaxed mathematical model."""
        return self.model

    def classical_fixings(self) -> tuple[tuple[str, float], ...]:
        """Expose the same fixed assignments as the current domain."""
        return self.fixings


def solve_reference_weights(
    problem: TransformedSharpeProblem, context: GraphBuildContext,
) -> dict[str, float]:
    """Solve and validate the relaxation without using the integer postcheck."""
    options = context.classical_options
    started_at = perf_counter()
    context.metrics["relaxation_status"] = "failed"
    try:
        registry = context.registry or builtin_classical_solver_registry()
        backend = registry.create(options.classical_solver_id)
        provider = ContinuousSharpeModel.from_problem(problem)
        remaining = context.remaining_seconds()
        if context.deadline is not None and remaining <= 0:
            context.metrics["relaxation_status"] = "time_limit"
            raise ValueError("End-to-end time limit exhausted before the reference solve.")
        request = ClassicalSolveRequest(
            run_id=context.run_id, round_index=context.round_index,
            time_limit_seconds=options.time_limit_seconds,
            remaining_end_to_end_seconds=remaining,
            configured_end_to_end_runtime_seconds=remaining,
            mip_gap_tolerance=None, random_seed=options.random_seed, threads=options.threads,
            model_export_enabled=False, requested_solver_id=options.classical_solver_id,
            primal_feasibility_tolerance=options.primal_feasibility_tolerance,
        )
        solve_started = perf_counter()
        result = backend.solve(provider, request)
        context.metrics["relaxation_status"] = result.classical_solver_status.value
        limit = request.effective_time_limit_seconds
        if limit is not None and perf_counter() - solve_started >= limit:
            context.metrics["relaxation_status"] = "time_limit"
            raise ValueError("Reference solve exceeded its time limit.")
        if (result.classical_solver_status is not ClassicalSolverStatus.OPTIMAL
                or not result.is_optimal or not result.has_usable_solution or result.is_time_limited):
            raise ValueError(f"{result.classical_solver_status}: {result.diagnostic_message or 'no optimal solution'}")
        values = result.variable_values
        context.metrics["relaxation_status"] = "invalid_solution"
        _validate_primal(provider, values, request.primal_feasibility_tolerance)
        mapping = problem.variable_mapping
        scale = values[mapping.x_scale_variable]
        if scale <= 0:
            raise ValueError("Reference solution has a nonpositive x_scale.")
        weights = {ticker: max(0.0, values[mapping.x_scaled_by_ticker[ticker]] / scale)
                   for ticker in problem.retained_tickers}
        if not all(map(math.isfinite, weights.values())):
            raise ValueError("Reference solution has non-finite portfolio weights.")
        context.metrics["relaxation_status"] = "optimal"
        return weights
    except Exception as error:
        raise ValueError(f"Substitution-cliques reference relaxation ({options.classical_solver_id}): {error}") from error
    finally:
        context.metrics["relaxation_time_seconds"] = perf_counter() - started_at


def _validate_primal(
    provider: ContinuousSharpeModel, values: Mapping[str, float], tolerance: float,
) -> None:
    if set(values) != set(provider.model.variable_names) or not all(map(math.isfinite, values.values())):
        raise ValueError("Reference solution must contain all finite model variable values.")
    for name, fixed in provider.fixings:
        if abs(values[name] - fixed) > tolerance:
            raise ValueError(f"Reference solution violates fixing {name!r}.")
    for var in provider.model.variables:
        value = values[var.name]
        if ((var.lower_bound is not None and value < var.lower_bound - tolerance)
                or (var.upper_bound is not None and value > var.upper_bound + tolerance)):
            raise ValueError(f"Reference solution violates bounds on {var.name!r}.")
    for row in provider.model.linear_constraints:
        error = math.fsum(coef * values[name] for name, coef in row.coefficients.items()) - row.right_hand_side
        if (not math.isfinite(error)
                or (row.sense is not LinearConstraintSense.GREATER_EQUAL and error > tolerance)
                or (row.sense is not LinearConstraintSense.LESS_EQUAL and error < -tolerance)):
            raise ValueError(f"Reference solution violates constraint {row.name!r}.")