"""Independent checks on the full vector reconstructed by classical preparation."""

from math import fsum, isfinite

from qreduce.domains.contracts import FinalSolutionValidationResult

from .formulation import area_id, audit_id


def uncovered_areas(problem, selected):
    """List original area IDs not covered by the given intervention indices."""
    return tuple(area_id(a) for a, row in enumerate(problem.coverage) if selected.isdisjoint(row))


def validate_solution(problem, values, excluded, tolerances, solver_objective=None):
    """Verify binary values, zero fixings, discrete coverage and recomputed cost."""
    names = tuple(audit_id(i) for i in range(len(problem.costs)))
    if any(type(values.get(name)) not in (int, float) or not isfinite(values[name]) for name in names):
        return FinalSolutionValidationResult(False, False, False, False, None, None,
                                             ("missing or non-finite variable",))
    binary = tuple(f"binary:{name}" for name in names
                   if min(abs(values[name]), abs(values[name] - 1)) > tolerances.integrality_tolerance)
    fixed = tuple(f"fixing:{names[i]}" for i in excluded
                  if abs(values[names[i]]) > tolerances.primal_feasibility_tolerance)
    selected = {i for i, name in enumerate(names) if values[name] > 0.5}
    uncovered = tuple(f"uncovered:{area}" for area in uncovered_areas(problem, selected))
    objective = fsum(problem.costs[i] for i in selected)
    objective_ok = None
    if solver_objective is not None:
        objective_ok = isfinite(solver_objective) and abs(objective - solver_objective) <= (
            tolerances.objective_recomputation_absolute_tolerance
            + tolerances.objective_recomputation_relative_tolerance * max(abs(objective), abs(solver_objective))
        )
    reasons = binary + fixed + uncovered + (("objective",) if objective_ok is False else ())
    return FinalSolutionValidationResult(not reasons, not fixed, not uncovered, not binary,
                                         objective, objective_ok, reasons)