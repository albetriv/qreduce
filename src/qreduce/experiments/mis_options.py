"""Shared validation and processing limits for experiment MIS options."""

from qreduce.solving.solver_ids import BuiltinMISSolverId


def validate_mis_selection(rounds: int, solver_id: str | None, limit: int | None) -> None:
    """Require an explicit backend for reduction, not for a classical baseline."""
    if solver_id is not None and solver_id not in tuple(BuiltinMISSolverId):
        raise ValueError(f"Unsupported MIS solver: {solver_id!r}.")
    if rounds > 0 and solver_id is None:
        raise ValueError("An explicit MIS solver is required when reduction is active.")
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("max_distinct_samples must be a positive integer.")
        if rounds == 0:
            raise ValueError("max_distinct_samples requires active reduction.")