"""Provider-neutral set-covering MILP and zero fixings."""

from dataclasses import dataclass

from qreduce.solving.residual import (
    ClassicalOptimizationModel,
    ClassicalVariable,
    ClassicalVariableType,
    LinearConstraint,
    LinearConstraintSense,
)

from .models import InternalAuditProblem

FORMULATION = "internal-audit-set-covering-v1"


def audit_id(index: int) -> str:
    """Return the stable node and binary name for an intervention."""
    return f"delta_audit_{index + 1:08d}"


def area_id(index: int) -> str:
    """Return the area identifier using its original one-based row number."""
    return f"area_{index + 1}"


@dataclass(frozen=True, slots=True)
class InternalAuditResidualProblem:
    """Original MILP plus cumulative excluded intervention indices."""

    original_problem: InternalAuditProblem
    excluded_audits: tuple[int, ...] = ()

    def classical_fixings(self) -> tuple[tuple[str, float], ...]:
        """Allow the shared classical preparation to compact excluded binaries."""
        return tuple((audit_id(i), 0.0) for i in self.excluded_audits)

    def build_classical_model(self) -> ClassicalOptimizationModel:
        """Keep every coverage constraint and add only zero fixings."""
        problem = self.original_problem
        variables = tuple(ClassicalVariable(audit_id(i), ClassicalVariableType.BINARY, 0, 1)
                          for i in range(len(problem.costs)))
        costs = {audit_id(i): cost for i, cost in enumerate(problem.costs)}
        constraints = [LinearConstraint(area_id(a), {audit_id(i): 1 for i in row},
                                        LinearConstraintSense.GREATER_EQUAL, 1)
                       for a, row in enumerate(problem.coverage)]
        constraints.extend(LinearConstraint(f"fix_{name}", {name: 1}, LinearConstraintSense.EQUAL, value)
                           for name, value in self.classical_fixings())
        return ClassicalOptimizationModel(variables, costs, linear_constraints=tuple(constraints))