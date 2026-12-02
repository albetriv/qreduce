"""Factory registry for QReduce-provided and application-provided MWIS solvers."""

from collections.abc import Callable
from functools import partial
from pathlib import Path

from qreduce.solving.mwis.compilation import MISExecutionAdapter


class UnknownMISSolverError(ValueError):
    """Raised when a requested MWIS solver is not registered."""


class MISSolverRegistry:
    """Resolve bundled solver IDs and allow explicit application extensions."""

    def __init__(self, *, include_builtins: bool = True, job_reference_directory: Path | None = None,
                 ibm_journal_path: Path | None = None, ibm_client_factory: Callable | None = None,
                 braket_factory: Callable[[], MISExecutionAdapter] | None = None) -> None:
        self._factories: dict[str, Callable[[], MISExecutionAdapter]] = (
            _builtin_factories(job_reference_directory, ibm_journal_path, ibm_client_factory)
            if include_builtins else {}
        )
        if braket_factory is not None:
            from qreduce.solving.solver_ids import BuiltinMISSolverId

            self._factories[BuiltinMISSolverId.AWS_BRAKET_HYBRID] = braket_factory

    def register(self, solver_id: str, factory: Callable[[], MISExecutionAdapter]) -> None:
        if not solver_id.strip():
            raise ValueError("solver_id cannot be blank.")
        if solver_id in self._factories:
            raise ValueError(f"MIS solver '{solver_id}' is already registered.")
        self._factories[solver_id] = factory

    def create(self, solver_id: str) -> MISExecutionAdapter:
        try:
            factory = self._factories[solver_id]
        except KeyError as error:
            raise UnknownMISSolverError(f"Unknown MIS solver: {solver_id}.") from error
        return factory()

    @property
    def solver_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._factories))


def builtin_mis_solver_registry() -> MISSolverRegistry:
    """Create the standard QReduce MWIS solver catalog."""
    return MISSolverRegistry()


def _builtin_factories(job_reference_directory: Path | None, ibm_journal_path: Path | None,
                       ibm_client_factory: Callable | None) -> dict[str, Callable[[], MISExecutionAdapter]]:
    """Import local implementations only while constructing the built-in catalog."""
    from qreduce.solving.mwis.aws_braket_backend import AWSBraketHybridMISBackend
    from qreduce.solving.mwis.dwave_simulated_annealing_backend import (
        DWaveSimulatedAnnealingMISBackend,
    )
    from qreduce.solving.mwis.ibm_cloud_qpu_backend import IBMCloudQPUMISBackend
    from qreduce.solving.mwis.ibm_local_backend import IBMLocalSimulatorMISBackend
    from qreduce.solving.mwis.local_backend import LocalGreedyMISBackend
    from qreduce.solving.mwis.pasqal_cloud_emulator_backend import (
        PasqalCloudEmulatorMISBackend,
    )
    from qreduce.solving.mwis.pasqal_local_backend import PasqalLocalMISBackend
    from qreduce.solving.solver_ids import BuiltinMISSolverId

    return {
        BuiltinMISSolverId.AWS_BRAKET_HYBRID: AWSBraketHybridMISBackend,
        BuiltinMISSolverId.LOCAL_GREEDY: LocalGreedyMISBackend,
        BuiltinMISSolverId.IBM_LOCAL_SIMULATOR: IBMLocalSimulatorMISBackend,
        BuiltinMISSolverId.IBM_CLOUD_QPU: partial(
            IBMCloudQPUMISBackend, journal_path=ibm_journal_path, client_factory=ibm_client_factory,
        ),
        BuiltinMISSolverId.DWAVE_SIMULATED_ANNEALING: DWaveSimulatedAnnealingMISBackend,
        BuiltinMISSolverId.PASQAL_LOCAL: PasqalLocalMISBackend,
        BuiltinMISSolverId.PASQAL_CLOUD_EMULATOR: partial(
            PasqalCloudEmulatorMISBackend, job_reference_directory=job_reference_directory,
        ),
    }