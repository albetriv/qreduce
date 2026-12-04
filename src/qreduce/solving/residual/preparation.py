"""Substitute explicit residual fixings without depending on a solver or domain."""

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from .model import (
    ClassicalFixingProvider,
    ClassicalModelProvider,
    ClassicalOptimizationModel,
    ClassicalVariableType,
    LinearConstraint,
    LinearConstraintSense,
    QuadraticObjectiveTerm,
)


class ResidualFixingError(ValueError):
    """Identify invalid fixing data, not a proof of residual infeasibility."""


class PreparationStatus(StrEnum):
    """Mathematical outcome of the substitution pass."""

    READY = "ready"
    INFEASIBLE = "infeasible"
    FULLY_FIXED = "fully_fixed"


@dataclass(frozen=True, slots=True)
class ModelDimensions:
    """Counts in the solver-independent polynomial model."""

    columns: int
    rows: int
    quadratic_terms: int


@dataclass(frozen=True, slots=True)
class PreparationAudit:
    """Serializable dimensions, offset and reconstruction data."""

    status: PreparationStatus
    before: ModelDimensions
    after: ModelDimensions  # Retained rows/terms, even when no native model is needed.
    fixed_values: Mapping[str, float]
    objective_offset: float
    violated_row: str | None = None


@dataclass(frozen=True, slots=True)
class PreparedResidual:
    """Compact model or a terminal mathematical outcome with its audit data."""

    model: ClassicalOptimizationModel | None
    audit: PreparationAudit

    def reconstruct(self, free_values: Mapping[str, float]) -> dict[str, float]:
        """Reconstruct a complete solution, rejecting missing or unexpected columns."""
        if self.audit.status is PreparationStatus.INFEASIBLE:
            raise ValueError("Cannot reconstruct an infeasible residual.")
        expected = set(self.model.variable_names) if self.model is not None else set()
        if set(free_values) != expected or any(
            not math.isfinite(value) for value in free_values.values()
        ):
            raise ValueError(
                "Residual solution must contain exactly the finite values of the free variables."
            )
        return {**free_values, **self.audit.fixed_values}


DEFAULT_PRIMAL_FEASIBILITY_TOLERANCE = 1e-6


def prepare_classical_model(
    provider: ClassicalModelProvider,
    *,
    primal_feasibility_tolerance: float = DEFAULT_PRIMAL_FEASIBILITY_TOLERANCE,
) -> PreparedResidual:
    """Build and compact a legacy or fixing-aware provider's residual model."""
    model = provider.build_classical_model()
    fixings = (
        provider.classical_fixings()
        if isinstance(provider, ClassicalFixingProvider)
        else ()
    )
    return compact_residual(
        model, fixings, primal_feasibility_tolerance=primal_feasibility_tolerance
    )


def compact_residual(
    model: ClassicalOptimizationModel,
    fixings: Mapping[str, float] | Iterable[tuple[str, float]] = (),
    *,
    primal_feasibility_tolerance: float = DEFAULT_PRIMAL_FEASIBILITY_TOLERANCE,
) -> PreparedResidual:
    """Substitute only explicit assignments, retaining any nonzero free coefficient."""
    if not math.isfinite(primal_feasibility_tolerance) or primal_feasibility_tolerance < 0:
        raise ValueError("primal_feasibility_tolerance must be finite and non-negative.")
    before = ModelDimensions(
        len(model.variables),
        len(model.linear_constraints),
        len(model.quadratic_objective),
    )
    fixed = _validated_fixings(model, fixings)
    if not fixed:
        return PreparedResidual(
            model,
            PreparationAudit(
                PreparationStatus.READY, before, before, fixed, model.objective_offset
            ),
        )

    variables = tuple(
        variable for variable in model.variables if variable.name not in fixed
    )
    rows = []
    violated_row = None
    for row in model.linear_constraints:
        free = {
            name: coefficient
            for name, coefficient in row.coefficients.items()
            if name not in fixed and coefficient != 0
        }
        rhs = math.fsum(
            [
                row.right_hand_side,
                *(
                    -coefficient * fixed[name]
                    for name, coefficient in row.coefficients.items()
                    if name in fixed
                ),
            ]
        )
        if free:
            rows.append(LinearConstraint(row.name, free, row.sense, rhs))
        elif violated_row is None and _constant_row_violation(row.sense, rhs) > primal_feasibility_tolerance:
            violated_row = row.name

    linear: dict[str, list[float]] = defaultdict(list)
    constants = [model.objective_offset]
    for name, coefficient in model.linear_objective.items():
        if name in fixed:
            constants.append(coefficient * fixed[name])
        else:
            linear[name].append(coefficient)

    quadratic: dict[tuple[str, str], list[float]] = defaultdict(list)
    order = {variable.name: index for index, variable in enumerate(variables)}
    for term in model.quadratic_objective:
        left, right, coefficient = (
            term.left_variable,
            term.right_variable,
            term.coefficient,
        )
        if left in fixed and right in fixed:
            constants.append(coefficient * fixed[left] * fixed[right])
        elif left in fixed:
            linear[right].append(coefficient * fixed[left])
        elif right in fixed:
            linear[left].append(coefficient * fixed[right])
        else:
            pair = (left, right) if order[left] <= order[right] else (right, left)
            quadratic[pair].append(coefficient)

    linear_terms = {
        name: coefficient
        for name, values in linear.items()
        if (coefficient := math.fsum(values)) != 0
    }
    quadratic_terms = tuple(
        QuadraticObjectiveTerm(left, right, coefficient)
        for (left, right), values in quadratic.items()
        if (coefficient := math.fsum(values)) != 0
    )
    offset = math.fsum(constants)
    if not math.isfinite(offset):
        raise ValueError("Compacted objective offset must be finite.")
    if violated_row is not None:
        status = PreparationStatus.INFEASIBLE
    elif not variables:
        status = PreparationStatus.FULLY_FIXED
    else:
        status = PreparationStatus.READY
    after = ModelDimensions(len(variables), len(rows), len(quadratic_terms))
    compact = (
        ClassicalOptimizationModel(
            variables,
            linear_terms,
            quadratic_terms,
            tuple(rows),
            objective_offset=offset,
        )
        if status is PreparationStatus.READY
        else None
    )
    return PreparedResidual(
        compact, PreparationAudit(status, before, after, fixed, offset, violated_row)
    )


def _constant_row_violation(sense: LinearConstraintSense, rhs: float) -> float:
    if sense is LinearConstraintSense.EQUAL:
        return abs(rhs)
    if sense is LinearConstraintSense.LESS_EQUAL:
        return max(0.0, -rhs)
    return max(0.0, rhs)


def _validated_fixings(
    model: ClassicalOptimizationModel,
    fixings: Mapping[str, float] | Iterable[tuple[str, float]],
) -> Mapping[str, float]:
    fixed: dict[str, float] = {}
    variables = None
    try:
        for name, value in fixings.items() if isinstance(fixings, Mapping) else fixings:
            if variables is None:
                variables = {variable.name: variable for variable in model.variables}
            if not isinstance(name, str) or name not in variables:
                raise ResidualFixingError(f"Unknown fixed variable: {name!r}.")
            if isinstance(value, (bool, str, bytes)) or not math.isfinite(value):
                raise ResidualFixingError(
                    f"Fixing for {name!r} must be a finite number."
                )
            variable = variables[name]
            if (
                variable.variable_type is ClassicalVariableType.BINARY
                and value not in (0, 1)
            ) or (
                variable.variable_type is ClassicalVariableType.INTEGER
                and value != int(value)
            ):
                raise ResidualFixingError(
                    f"Fixing for {name!r} is incompatible with its variable type."
                )
            if (variable.lower_bound is not None and value < variable.lower_bound) or (
                variable.upper_bound is not None and value > variable.upper_bound
            ):
                raise ResidualFixingError(f"Fixing for {name!r} is outside its bounds.")
            if name in fixed and fixed[name] != value:
                raise ResidualFixingError(f"Conflicting fixings for {name!r}.")
            fixed[name] = float(value)
    except ResidualFixingError:
        raise
    except (TypeError, ValueError, OverflowError) as error:
        raise ResidualFixingError(f"Invalid fixing data: {error}") from error
    return MappingProxyType(fixed)
