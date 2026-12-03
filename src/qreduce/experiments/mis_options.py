"""Shared validation for experiment MIS backend selection."""

from qreduce.solving.solver_ids import BuiltinMISSolverId


def validate_mis_selection(rounds: int, solver_id: str | None) -> None:
    """Require an explicit backend for reduction, not for a classical baseline."""
    if solver_id is not None and solver_id not in tuple(BuiltinMISSolverId):
        raise ValueError(f"Unsupported MIS solver: {solver_id!r}.")
    if rounds > 0 and solver_id is None:
        raise ValueError("An explicit MIS solver is required when reduction is active.")
