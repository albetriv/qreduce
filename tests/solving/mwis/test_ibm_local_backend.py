"""Offline tests for the IBM local QAOA backend."""

from dataclasses import replace
from itertools import product

import pytest

from qreduce.mwis import (
    CanonicalMWISProblem,
    ReductionGraph,
    build_mwis_qubo,
    qubo_to_ising,
)
from qreduce.mwis.energy import qubo_energy
from qreduce.solving.mwis.contracts import MISBackendRequest, MISCompilationRequest
from qreduce.solving.mwis.ibm_local_backend import (
    IBMLocalSimulatorMISBackend,
    build_qaoa_circuit,
)
from qreduce.solving.mwis.normalization import normalize_backend_result
from qreduce.solving.mwis.registry import builtin_mis_solver_registry
from qreduce.status import BackendFamily, ExecutionMode, ProblemForm, TerminalReason


def problem():
    graph = ReductionGraph(
        node_ids=("a", "b", "c"),
        node_weights={"a": 3.0, "b": 2.0, "c": 1.0},
        edges=(("a", "b"),),
        edge_reasons={("a", "b"): "conflict"},
        graph_policy_id="test",
        graph_policy_version="1",
    )
    qubo = build_mwis_qubo(graph, 4.0)
    return CanonicalMWISProblem(graph, qubo, qubo_to_ising(qubo))


def compilation_request(p):
    return MISCompilationRequest(
        run_id="test",
        round_index=0,
        node_order=p.graph.node_ids,
        residual_time_budget_seconds=0,
        requested_provider_id="ibm",
        requested_backend_id="local_simulator",
        requested_backend_family=BackendFamily.GATE_BASED,
        requested_execution_mode=ExecutionMode.LOCAL,
        required_problem_form=ProblemForm.QUBO,
    )


def test_missing_sdk(monkeypatch):
    def missing(name):
        raise ModuleNotFoundError(name)

    monkeypatch.setattr("qreduce.solving.mwis.ibm_local_backend.import_module", missing)
    backend = builtin_mis_solver_registry().create("ibm_local_simulator")
    result = backend.compile(problem(), compilation_request(problem()))
    assert result.terminal_reason == TerminalReason.MIS_SDK_DEPENDENCY_UNAVAILABLE


def test_circuit_encodes_all_weighted_qubo_phases():
    pytest.importorskip("qiskit")
    import cmath

    from qiskit.quantum_info import Statevector

    p = problem()
    circuit, gamma, beta = build_qaoa_circuit(p.qubo)
    circuit.remove_final_measurements()
    state = Statevector.from_instruction(circuit.assign_parameters({gamma: 1, beta: 0}))
    for delta in product((0, 1), repeat=3):
        index = sum(bit << i for i, bit in enumerate(delta))
        expected = cmath.exp(-1j * qubo_energy(p.qubo, delta) / 4) / (8**0.5)
        assert state.data[index] == pytest.approx(expected)


@pytest.mark.parametrize("shots", [1, 100_000, 100_001])
@pytest.mark.parametrize("explicit", [True, False])
def test_shot_limit_including_fallback(monkeypatch, shots, explicit):
    import sys
    from types import SimpleNamespace
    from unittest.mock import Mock

    monkeypatch.setattr("qreduce.solving.mwis.ibm_local_backend.import_module", lambda _: object())
    run = Mock(return_value=SimpleNamespace(
        result=lambda: SimpleNamespace(get_counts=lambda: {"000": shots})
    ))
    monkeypatch.setitem(sys.modules, "qiskit_aer", SimpleNamespace(
        AerSimulator=lambda: SimpleNamespace(run=run)
    ))
    circuit = SimpleNamespace(assign_parameters=lambda _: object())
    monkeypatch.setattr(
        "qreduce.solving.mwis.ibm_local_backend.build_qaoa_circuit",
        lambda _: (circuit, "gamma", "beta"),
    )
    p = problem()
    backend = IBMLocalSimulatorMISBackend()
    job = backend.compile(p, compilation_request(p)).compiled_job
    request = MISBackendRequest(
        run_id="test", round_index=0, compiled_job_id=job.compiled_job_id,
        node_order=job.node_order, requested_solution_count=1 if explicit else shots,
        execution_parameters={"shots": shots} if explicit else {},
        residual_time_budget_seconds=0, random_seed=None,
    )
    result = backend.solve(job, request)
    if shots > 100_000:
        assert result.terminal_reason == TerminalReason.INVALID_CONFIGURATION
        assert "100000" in result.diagnostic_message
        run.assert_not_called()
    else:
        assert result.terminal_reason is None
        assert result.samples[0].occurrence_count == shots
        assert run.call_args.kwargs["shots"] == shots


@pytest.mark.parametrize("seed", [None, 0, 2**32 - 1, -1, 2**32, True, False, 1.5, "1"])
def test_effective_seed_validation_before_aer(monkeypatch, seed):
    import sys
    from types import SimpleNamespace
    from unittest.mock import Mock

    monkeypatch.setattr("qreduce.solving.mwis.ibm_local_backend.import_module", lambda _: object())
    run = Mock(return_value=SimpleNamespace(
        result=lambda: SimpleNamespace(get_counts=lambda: {"000": 1})
    ))
    monkeypatch.setitem(sys.modules, "qiskit_aer", SimpleNamespace(
        AerSimulator=lambda: SimpleNamespace(run=run)
    ))
    circuit = SimpleNamespace(assign_parameters=lambda _: object())
    build = Mock(return_value=(circuit, "gamma", "beta"))
    monkeypatch.setattr("qreduce.solving.mwis.ibm_local_backend.build_qaoa_circuit", build)
    p = problem()
    backend = IBMLocalSimulatorMISBackend()
    job = backend.compile(p, compilation_request(p)).compiled_job
    request = MISBackendRequest(
        run_id="test", round_index=0, compiled_job_id=job.compiled_job_id,
        node_order=job.node_order, requested_solution_count=1,
        residual_time_budget_seconds=0, random_seed=seed,
    )
    result = backend.solve(job, request)
    if seed is None or (type(seed) is int and 0 <= seed <= 2**32 - 1):
        assert result.terminal_reason is None
        assert run.call_args.kwargs["seed_simulator"] == seed
        assert result.effective_execution_parameters["seed_simulator"] == seed
    else:
        assert result.terminal_reason == TerminalReason.INVALID_CONFIGURATION
        assert "random_seed" in result.diagnostic_message
        assert not result.samples
        build.assert_not_called()
        run.assert_not_called()


def test_aer_reproducible_and_normalizes_samples():
    pytest.importorskip("qiskit_aer")
    p = problem()
    backend = IBMLocalSimulatorMISBackend()
    job = backend.compile(p, compilation_request(p)).compiled_job
    assert job is not None
    request = MISBackendRequest(
        run_id="test",
        round_index=0,
        compiled_job_id=job.compiled_job_id,
        node_order=job.node_order,
        random_seed=31,
        requested_solution_count=256,
        residual_time_budget_seconds=0,
    )
    first = backend.solve(job, request)
    second = backend.solve(job, request)
    assert first.terminal_reason is None
    assert [(s.delta, s.occurrence_count) for s in first.samples] == [
        (s.delta, s.occurrence_count) for s in second.samples
    ]
    assert sum(s.occurrence_count for s in first.samples) == 256
    normalized = normalize_backend_result(p, first)
    assert normalized.terminal_reason is None
    for sample in normalized.samples:
        assert sample.canonical_qubo_energy == pytest.approx(
            qubo_energy(p.qubo, sample.delta)
        )
        assert sample.is_independent_set == (sample.delta[:2] != (1, 1))
        assert sample.selection_weight == sum(
            w * b for w, b in zip((3, 2, 1), sample.delta)
        )
    assert (
        backend.solve(
            job, replace(request, execution_parameters={"shots": 0})
        ).terminal_reason
        == TerminalReason.INVALID_CONFIGURATION
    )
