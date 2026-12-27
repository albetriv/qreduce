"""Shared validation for experiment MIS backend selection."""

from qreduce.solving.solver_ids import BuiltinMISSolverId

DWAVE = BuiltinMISSolverId.DWAVE_SIMULATED_ANNEALING.value
EMBEDDING_PROFILES = ("none", "pegasus_p16", "zephyr_z12")
DWAVE_OPTIONS = (
    "mis_num_reads",
    "mis_num_sweeps",
    "mis_embedding_profile",
    "mis_chain_strength",
)


def validate_mis_selection(
    rounds: int,
    solver_id: str | None,
    *,
    supported=tuple(BuiltinMISSolverId),
) -> None:
    """Require an explicit backend for reduction, not for a classical baseline."""
    if solver_id is not None and solver_id not in supported:
        raise ValueError(f"Unsupported MIS solver: {solver_id!r}.")
    if rounds > 0 and solver_id is None:
        raise ValueError(
            "An explicit MIS solver (--mis-solver-id) is required when reduction is active."
        )


def validate_local_mis(
    rounds: int,
    solver_id: str | None,
    *,
    supported=(DWAVE,),
    mis_num_reads: int | None = None,
    mis_num_sweeps: int | None = None,
    mis_embedding_profile: str | None = None,
    mis_chain_strength: float | None = None,
) -> None:
    """Validate solver selection and the D-Wave controls for CLI and experiment APIs."""
    validate_mis_selection(rounds, solver_id, supported=supported)
    values = (mis_num_reads, mis_num_sweeps, mis_embedding_profile, mis_chain_strength)
    if rounds == 0:
        for name, value in zip(
            ("mis_solver_id", *DWAVE_OPTIONS), (solver_id, *values), strict=True
        ):
            if value is not None:
                raise ValueError(
                    f"--{name.replace('_', '-')} requires active reduction (--max-reduction-rounds > 0)."
                )
    if any(value is not None for value in values) and solver_id != DWAVE:
        raise ValueError(f"D-Wave options require --mis-solver-id {DWAVE}.")
    for name, value in zip(DWAVE_OPTIONS[:2], values[:2], strict=True):
        if value is not None and (type(value) is not int or value < 1):
            raise ValueError(f"--{name.replace('_', '-')} must be a positive integer.")
    if (
        mis_embedding_profile is not None
        and mis_embedding_profile not in EMBEDDING_PROFILES
    ):
        raise ValueError(
            f"--mis-embedding-profile must be one of {', '.join(EMBEDDING_PROFILES)}."
        )
    if mis_chain_strength is not None:
        from qreduce.config import validate_chain_strength

        error = validate_chain_strength(
            mis_chain_strength,
            embedding_profile=mis_embedding_profile,
            solver_id=solver_id,
        )
        if error:
            raise ValueError(f"--mis-chain-strength: {error}")
