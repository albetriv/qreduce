"""Offline regression coverage for IBM measurement-to-pipeline contracts."""

import sys
from dataclasses import replace
from types import ModuleType, SimpleNamespace

import pytest

from qreduce.mwis import (
    CanonicalMWISProblem,
    ReductionGraph,
    build_mwis_qubo,
    qubo_to_ising,
)
from qreduce.solving.mwis.contracts import MISBackendRequest, MISCompletionStatus
from qreduce.solving.mwis.ibm_cloud_qpu_backend import _decode_counts
from qreduce.solving.mwis.ibm_local_backend import IBMLocalSimulatorMISBackend
from qreduce.solving.mwis.normalization import normalize_backend_result
from qreduce.status import TerminalReason


@pytest.fixture
def graph_problem():
    graph = ReductionGraph(
        node_ids=("heavy", "conflict", "free"),
        node_weights={"heavy": 5.0, "conflict": 2.0, "free": 3.0},
        edges=(("conflict", "heavy"),),
        edge_reasons={("conflict", "heavy"): "conflict"},
        graph_policy_id="test",
        graph_policy_version="1",
    )
    qubo = build_mwis_qubo(graph, 6.0)
    return CanonicalMWISProblem(graph, qubo, qubo_to_ising(qubo))


@pytest.fixture
def job(graph_problem):
    return SimpleNamespace(
        compiled_job_id="compiled",
        run_id="run",
        round_index=0,
        node_order=graph_problem.graph.node_ids,
        compiled_problem=graph_problem,
        effective_provider_id="ibm",
        effective_backend_id="local_simulator",
        requested_provider_id="ibm",
        requested_backend_id="local_simulator",
        effective_compilation_parameters={},
    )


@pytest.fixture
def backend_request(job):
    return MISBackendRequest("run", 0, "compiled", job.node_order, None, 2, 0)


def test_aer_counts_reach_normalization_without_candidate_loss(
    monkeypatch, job, backend_request, graph_problem
):
    counts = {"001": 7, "011": 3, "100": 1}
    aer = ModuleType("qiskit_aer")
    aer.AerSimulator = lambda: SimpleNamespace(
        run=lambda *args, **kwargs: SimpleNamespace(
            result=lambda: SimpleNamespace(get_counts=lambda: counts)
        )
    )
    monkeypatch.setitem(sys.modules, "qiskit_aer", aer)
    monkeypatch.setattr(
        "qreduce.solving.mwis.ibm_local_backend.build_qaoa_circuit",
        lambda qubo: (
            SimpleNamespace(assign_parameters=lambda params: object()),
            "g",
            "b",
        ),
    )
    result = IBMLocalSimulatorMISBackend().solve(job, backend_request)
    assert result.completion_status == MISCompletionStatus.COMPLETED
    assert result.terminal_reason is None
    assert {s.delta: s.occurrence_count for s in result.samples} == {
        (1, 0, 0): 7,
        (1, 1, 0): 3,
        (0, 0, 1): 1,
    }
    normalized = normalize_backend_result(graph_problem, result)
    assert normalized.terminal_reason is None
    assert {
        s.delta: (s.is_independent_set, s.selection_weight) for s in normalized.samples
    } == {
        (1, 0, 0): (True, 5.0),
        (1, 1, 0): (False, 7.0),
        (0, 0, 1): (True, 3.0),
    }


def test_cloud_decoder_preserves_all_candidates_before_pipeline_selection(
    job, backend_request
):
    # A low-frequency feasible candidate must not disappear before normalization.
    samples = _decode_counts({"011": 9, "001": 8, "100": 1}, job, backend_request)
    assert {s.delta: s.occurrence_count for s in samples} == {
        (1, 1, 0): 9,
        (1, 0, 0): 8,
        (0, 0, 1): 1,
    }
    assert all(s.node_order == job.node_order for s in samples)


@pytest.mark.parametrize(
    "counts", [{}, {"01": 1}, {"0 1": 1}, {"001": 0}, {"001": True}]
)
def test_cloud_decoder_rejects_invalid_counts(job, backend_request, counts):
    with pytest.raises(ValueError):
        _decode_counts(counts, job, backend_request)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"run_id": "other"}, TerminalReason.MIS_EXECUTION_FAILED),
        (
            {"node_order": ("free", "conflict", "heavy")},
            TerminalReason.MIS_RESULT_NORMALIZATION_FAILED,
        ),
        ({"execution_parameters": {"shots": 0}}, TerminalReason.INVALID_CONFIGURATION),
    ],
)
def test_aer_rejects_invalid_pipeline_requests(job, backend_request, change, reason):
    result = IBMLocalSimulatorMISBackend().solve(
        job, replace(backend_request, **change)
    )
    assert result.terminal_reason == reason
    assert result.completion_status == MISCompletionStatus.FAILED
    assert result.samples == ()
