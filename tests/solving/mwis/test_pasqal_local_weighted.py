"""Integration tests for the local canonical DMM path."""
from dataclasses import replace

import pytest

pytest.importorskip("pulser_simulation")

from qreduce.mwis import (
    CanonicalMWISProblem,
    ReductionGraph,
    build_mwis_qubo,
    qubo_to_ising,
)
from qreduce.solving.mwis.contracts import (
    MISBackendRequest,
    MISCompilationRequest,
    MISCompletionStatus,
)
from qreduce.solving.mwis.pasqal_local_backend import PasqalLocalMISBackend
from qreduce.status import BackendFamily, ExecutionMode, ProblemForm


def make_problem(weights):
    nodes = ("a", "b", "c")
    edges = (("a", "b"), ("b", "c"))
    graph = ReductionGraph(nodes, dict(zip(nodes, weights)), edges, dict.fromkeys(edges, "conflict"), "test", "1")
    qubo = build_mwis_qubo(graph, 6.)
    return CanonicalMWISProblem(graph, qubo, qubo_to_ising(qubo))


def request(problem, params=None):
    return MISCompilationRequest("run", 0, problem.graph.node_ids, 0, "pasqal", "pasqal_local",
        BackendFamily.NEUTRAL_ATOM, ExecutionMode.LOCAL, ProblemForm.MIS_GRAPH,
        compilation_parameters=params or {})


def test_weighted_roundtrip_and_tamper_rejection():
    backend = PasqalLocalMISBackend()
    p = make_problem((2., 5., 2.))
    compiled = backend.compile(p, request(p))
    assert compiled.completion_status is MISCompletionStatus.COMPLETED, compiled.diagnostic_message
    job = compiled.compiled_job
    assert job.provider_payload["weight_encoding_mode"] == "physically_encoded"
    assert job.provider_payload["fidelity"]["status"] == "faithful"
    execution = MISBackendRequest("run", 0, job.compiled_job_id, p.graph.node_ids, None, 0, {"shots": 5})
    result = backend.solve(job, execution)
    assert result.completion_status is MISCompletionStatus.COMPLETED, result.diagnostic_message
    assert sum(sample.occurrence_count for sample in result.samples) == 5
    other = make_problem((5., 2., 5.))
    compiled_other = backend.compile(other, request(other))
    assert compiled_other.completion_status is MISCompletionStatus.COMPLETED, compiled_other.diagnostic_message
    assert job.provider_payload["detunings"] != compiled_other.compiled_job.provider_payload["detunings"]
    altered = replace(job, compiled_problem=other)
    assert backend.solve(altered, execution).completion_status is MISCompletionStatus.FAILED


def test_presolve_rejects_mismatched_canonical_objective():
    graph = ReductionGraph(("a",), {"a": 1.0}, (), {}, "test", "1")
    qubo = build_mwis_qubo(graph, 2.0)
    wrong_qubo = replace(qubo, linear={"a": 1.0})
    problem = CanonicalMWISProblem(graph, wrong_qubo, qubo_to_ising(wrong_qubo))
    result = PasqalLocalMISBackend().compile(problem, request(problem))
    assert result.completion_status is MISCompletionStatus.FAILED
    assert "canonical QUBO" in result.diagnostic_message


def test_presolve_payload_rejects_changed_objective_and_identity():
    graph = ReductionGraph(("a",), {"a": 1.0}, (), {}, "test", "1")
    qubo = build_mwis_qubo(graph, 2.0)
    problem = CanonicalMWISProblem(graph, qubo, qubo_to_ising(qubo))
    backend = PasqalLocalMISBackend()
    job = backend.compile(problem, request(problem)).compiled_job
    execution = MISBackendRequest("run", 0, job.compiled_job_id, graph.node_ids, None, 0, {"shots": 5})
    wrong_qubo = replace(qubo, linear={"a": 1.0})
    wrong_problem = CanonicalMWISProblem(graph, wrong_qubo, qubo_to_ising(wrong_qubo))
    assert backend.solve(replace(job, compiled_problem=wrong_problem), execution).completion_status is MISCompletionStatus.FAILED
    assert backend.solve(replace(job, effective_backend_id="pasqal_local"), execution).completion_status is MISCompletionStatus.FAILED
    assert backend.solve(job, execution).completion_status is MISCompletionStatus.COMPLETED


@pytest.mark.parametrize("flag", ["use_legacy_pulse", "allow_unfaithful_physics"])
def test_obsolete_flags_rejected(flag):
    p = make_problem((2., 5., 2.))
    result = PasqalLocalMISBackend().compile(p, request(p, {flag: False}))
    assert result.completion_status is MISCompletionStatus.FAILED
