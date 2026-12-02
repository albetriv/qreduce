"""Tests for built-in and application-extended MWIS solver registries."""

import pytest

from qreduce.solving.mwis import (
    MISSolverRegistry,
    UnknownMISSolverError,
    builtin_mis_solver_registry,
)
from qreduce.solving.mwis.dwave_simulated_annealing_backend import (
    DWaveSimulatedAnnealingMISBackend,
)
from qreduce.solving.mwis.local_backend import LocalGreedyMISBackend
from qreduce.solving.mwis.pasqal_cloud_emulator_backend import (
    PasqalCloudEmulatorMISBackend,
)
from qreduce.solving.mwis.pasqal_local_backend import PasqalLocalMISBackend


class CallerMISBackend:
    """Minimal caller-owned factory product for registry resolution tests."""


def test_builtin_registry_resolves_bundled_mis_solvers() -> None:
    """The standard catalog supplies QReduce's local heuristic and Ocean simulator."""
    registry = builtin_mis_solver_registry()

    assert registry.solver_ids == (
        "aws_braket_hybrid",
        "dwave_simulated_annealing",
        "ibm_cloud_qpu",
        "ibm_local_simulator",
        "local_greedy",
        "pasqal_cloud_emulator",
        "pasqal_local",
    )
    assert isinstance(registry.create("pasqal_local"), PasqalLocalMISBackend)
    assert isinstance(registry.create("pasqal_cloud_emulator"), PasqalCloudEmulatorMISBackend)
    with pytest.raises(UnknownMISSolverError, match="pasqal_qpu"):
        registry.create("pasqal_qpu")
    assert isinstance(registry.create("local_greedy"), LocalGreedyMISBackend)
    assert isinstance(
        registry.create("dwave_simulated_annealing"), DWaveSimulatedAnnealingMISBackend
    )


def test_registry_resolves_a_solver_registered_by_the_caller() -> None:
    """Applications can deliberately extend an otherwise empty registry."""
    registry = MISSolverRegistry(include_builtins=False)
    registry.register("caller_mis", CallerMISBackend)

    assert registry.solver_ids == ("caller_mis",)
    assert isinstance(registry.create("caller_mis"), CallerMISBackend)


def test_unknown_mis_solver_is_rejected_without_substitution() -> None:
    """An unsupported solver ID never falls back to another registered solver."""
    with pytest.raises(UnknownMISSolverError, match="unknown_mis_solver"):
        builtin_mis_solver_registry().create("unknown_mis_solver")


def test_registered_factory_key_error_is_not_misreported_as_an_unknown_solver() -> None:
    """A registered factory failure remains distinguishable from an unknown solver ID."""

    def broken_factory() -> CallerMISBackend:
        raise KeyError("factory-internal-key-error")

    registry = MISSolverRegistry(include_builtins=False)
    registry.register("broken", broken_factory)

    with pytest.raises(KeyError, match="factory-internal-key-error"):
        registry.create("broken")