"""Stable public identifiers for solver implementations bundled with QReduce."""

from enum import StrEnum


class BuiltinMISSolverId(StrEnum):
    """MIS solvers included with QReduce."""

    LOCAL_GREEDY = "local_greedy"
    DWAVE_SIMULATED_ANNEALING = "dwave_simulated_annealing"
    PASQAL_LOCAL = "pasqal_local"
    PASQAL_CLOUD_EMULATOR = "pasqal_cloud_emulator"
    IBM_LOCAL_SIMULATOR = "ibm_local_simulator"
    IBM_CLOUD_QPU = "ibm_cloud_qpu"
    AWS_BRAKET_HYBRID = "aws_braket_hybrid"


class BuiltinClassicalSolverId(StrEnum):
    """Classical solver integrations included with QReduce."""

    CPLEX = "cplex"
    SCIP = "scip"