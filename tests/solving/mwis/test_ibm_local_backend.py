"""Offline tests for the IBM local QAOA backend."""

import logging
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
    monkeypatch.setattr(
        "qreduce.solving.mwis.ibm_local_backend._optimize_qaoa",
        lambda *args: (object(), {"qaoa_objective": -1.0, "qaoa_evaluations": 2}),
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
    build = Mock(return_value=(object(), {"qaoa_objective": -1.0, "qaoa_evaluations": 2}))
    monkeypatch.setattr("qreduce.solving.mwis.ibm_local_backend._optimize_qaoa", build)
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


def test_aer_logs_actual_qaoa_stages(caplog):
    pytest.importorskip("qiskit_aer")
    p = problem()
    backend = IBMLocalSimulatorMISBackend()
    job = backend.compile(p, compilation_request(p)).compiled_job
    request = MISBackendRequest(
        run_id="test", round_index=0, compiled_job_id=job.compiled_job_id,
        node_order=job.node_order, random_seed=31, requested_solution_count=16,
        residual_time_budget_seconds=0,
    )
    with caplog.at_level(logging.INFO, logger="qreduce.solving.mwis.ibm_local_backend"):
        result = backend.solve(job, request)
    assert result.terminal_reason is None
    assert "qubits=3" in caplog.text
    assert "reps=2 maxiter=100" in caplog.text
    assert "starting Aer shots=16 seed=31" in caplog.text
    assert "measured_shots=16" in caplog.text
    assert f"distinct_bitstrings={len(result.samples)}" in caplog.text


@pytest.mark.parametrize("name,value", [
    ("qaoa_reps", 0), ("qaoa_reps", True), ("qaoa_reps", 1.5),
    ("qaoa_maxiter", 0), ("qaoa_maxiter", False), ("qaoa_maxiter", "2"),
])
def test_invalid_variational_parameters(monkeypatch, name, value):
    monkeypatch.setattr("qreduce.solving.mwis.ibm_local_backend.import_module", lambda _: object())
    p = problem()
    backend = IBMLocalSimulatorMISBackend()
    job = backend.compile(p, compilation_request(p)).compiled_job
    request = MISBackendRequest(
        run_id="test", round_index=0, compiled_job_id=job.compiled_job_id,
        node_order=job.node_order, requested_solution_count=2,
        residual_time_budget_seconds=0, random_seed=None, execution_parameters={name: value},
    )
    result = backend.solve(job, request)
    assert result.terminal_reason == TerminalReason.INVALID_CONFIGURATION
    assert not result.samples


def test_qiskit_quadratic_program_preserves_canonical_qubo(monkeypatch):
    pytest.importorskip("qiskit_optimization")
    from qiskit_optimization.algorithms import MinimumEigenOptimizer

    from qreduce.solving.mwis.ibm_local_backend import _optimize_qaoa

    original = MinimumEigenOptimizer.solve
    def check(self, program):
        p = problem()
        for delta in product((0, 1), repeat=3):
            assert program.objective.evaluate(list(delta)) == pytest.approx(qubo_energy(p.qubo, delta))
        return original(self, program)
    monkeypatch.setattr(MinimumEigenOptimizer, "solve", check)
    _, metadata = _optimize_qaoa(problem().qubo, 2, 20, 31, 128)
    assert isinstance(metadata["qaoa_objective"], float)
    assert metadata["qaoa_evaluations"] > 0


def test_constant_qubo_sampling(caplog):
    pytest.importorskip("qiskit_optimization")
    from dataclasses import replace

    from qreduce.solving.mwis.ibm_local_backend import _optimize_qaoa
    qubo = replace(problem().qubo, linear={node: 0 for node in problem().qubo.node_order}, quadratic={}, offset=3.0)
    with caplog.at_level(logging.INFO, logger="qreduce.solving.mwis.ibm_local_backend"):
        circuit, metadata = _optimize_qaoa(qubo, 2, 10, 31, 32)
    assert circuit.num_qubits == 3
    assert metadata["qaoa_objective"] == 3.0
    assert metadata["qaoa_evaluations"] == 0
    assert metadata["qaoa_optimizer"] is None
    assert metadata["qaoa_initial_parameters"] == metadata["qaoa_optimal_parameters"] == []
    assert "optimization skipped" in caplog.text


def test_real_callback_and_metadata_include_ising_offset(caplog):
    import ast
    import re

    pytest.importorskip("qiskit_optimization")
    from qreduce.solving.mwis.ibm_local_backend import _optimize_qaoa

    qubo = replace(problem().qubo, offset=7.25)
    with caplog.at_level(logging.INFO, logger="qreduce.solving.mwis.ibm_local_backend"):
        _, metadata = _optimize_qaoa(qubo, 1, 8, 31, 128)
    messages = [record.message for record in caplog.records if "QAOA: evaluation=" in record.message]
    assert len(messages) == metadata["qaoa_evaluations"] > 0
    pattern = (r"evaluation=(\d+) parameters=(\[[^]]+\]) operator_objective=(\S+) "
               r"operator_offset=(\S+) qubo_objective=(\S+)")
    parsed = [re.search(pattern, message) for message in messages]
    assert all(parsed)
    assert [int(match[1]) for match in parsed] == list(range(1, len(parsed) + 1))
    assert ast.literal_eval(parsed[0][2]) == pytest.approx(metadata["qaoa_initial_parameters"])
    for match in parsed:
        assert float(match[4]) == pytest.approx(metadata["qaoa_operator_offset"])
        assert float(match[5]) == pytest.approx(float(match[3]) + float(match[4]))
    assert metadata["qaoa_optimizer"] == "COBYLA"
    assert metadata["qaoa_optimization_seconds"] >= 0
    assert len(metadata["qaoa_parameter_names"]) == len(metadata["qaoa_optimal_parameters"]) == 2
    assert any(ast.literal_eval(match[2]) == pytest.approx(metadata["qaoa_optimal_parameters"])
               and float(match[5]) == pytest.approx(metadata["qaoa_objective"])
               for match in parsed)

    _, shifted = _optimize_qaoa(replace(qubo, offset=0), 1, 8, 31, 128)
    assert metadata["qaoa_objective"] == pytest.approx(shifted["qaoa_objective"] + 7.25)
    assert metadata["qaoa_optimal_parameters"] == pytest.approx(shifted["qaoa_optimal_parameters"])


def test_rejects_counts_that_do_not_match_shots(monkeypatch):
    import sys
    from types import SimpleNamespace

    monkeypatch.setattr("qreduce.solving.mwis.ibm_local_backend.import_module", lambda _: object())
    monkeypatch.setattr("qreduce.solving.mwis.ibm_local_backend._optimize_qaoa", lambda *args: (object(), {"qaoa_objective": 0.0, "qaoa_evaluations": 1}))
    monkeypatch.setitem(sys.modules, "qiskit_aer", SimpleNamespace(
        AerSimulator=lambda: SimpleNamespace(run=lambda *args, **kwargs: SimpleNamespace(
            result=lambda: SimpleNamespace(get_counts=lambda: {"000": 1})
        ))
    ))
    p = problem()
    backend = IBMLocalSimulatorMISBackend()
    job = backend.compile(p, compilation_request(p)).compiled_job
    result = backend.solve(job, MISBackendRequest(
        run_id="test", round_index=0, compiled_job_id=job.compiled_job_id,
        node_order=job.node_order, random_seed=None, requested_solution_count=2,
        residual_time_budget_seconds=0,
    ))
    assert result.terminal_reason == TerminalReason.MIS_EXECUTION_FAILED
    assert not result.samples
