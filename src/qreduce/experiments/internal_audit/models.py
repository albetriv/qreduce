"""Immutable sparse set-covering data."""

from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True, slots=True)
class InternalAuditProblem:
    """Costs by intervention and eligible zero-based interventions by area."""

    costs: tuple[float, ...]
    coverage: tuple[tuple[int, ...], ...]

    def __post_init__(self):
        object.__setattr__(self, "costs", tuple(self.costs))
        object.__setattr__(self, "coverage", tuple(tuple(row) for row in self.coverage))
        if not self.costs or not self.coverage:
            raise ValueError("Area and intervention counts must be positive.")
        if any(type(cost) not in (int, float) or not isfinite(cost) or cost < 0 for cost in self.costs):
            raise ValueError("Intervention costs must be finite and nonnegative.")
        for area, row in enumerate(self.coverage, 1):
            if not row:
                raise ValueError(f"Area {area} has no coverage.")
            if any(type(i) is not int or not 0 <= i < len(self.costs) for i in row):
                raise ValueError(f"Intervention index out of range for area {area}.")
            if len(set(row)) != len(row):
                raise ValueError(f"Duplicate intervention index for area {area}.")