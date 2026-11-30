"""Offline adapter regressions, including restart with a permuted layout."""

import json
import multiprocessing
from pathlib import Path
from time import monotonic

import pytest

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
from qreduce.solving.mwis.ibm_cloud_qpu_backend import IBMCloudQPUMISBackend
from qreduce.solving.mwis.ibm_qpu_journal import QPUJournal
from qreduce.solving.mwis.ibm_qpu_offline import DeadlineBeforeSubmission
from qreduce.solving.mwis.ibm_qpu_runtime import _guard_submission
from qreduce.status import BackendFamily, ExecutionMode, ProblemForm, TerminalReason


class FileClient:
    """Mock provider persists its submission separately from QReduce's journal."""

    def __init__(self, provider, *, allow_submit=False):
        self.provider = Path(provider)
        self.allow_submit = allow_submit

    def prepare(self, device, circuit, shots):
        from qiskit import transpile

        assert self.allow_submit
        return transpile(
            circuit,
            basis_gates=["cx", "u"],
            initial_layout=[2, 0, 1],
            optimization_level=0,
        )

    def submit(self, device, circuit, shots, *, deadline, correlation_id):
        assert self.allow_submit
        with self.provider.open("x") as handle:
            json.dump(
                {
                    "submissions": 1,
                    "tag": correlation_id,
                    "device": device,
                    "shots": shots,
                },
                handle,
            )
        return "remote-1"

    def recover(self, device, job_id, timeout, *, correlation_id):
        if self.allow_submit:
            raise TimeoutError
        remote = json.loads(self.provider.read_text())
        assert (device, job_id, correlation_id) == (
            remote["device"],
            "remote-1",
            remote["tag"],
        )
        return {"001": remote["shots"]}


def _recover_in_new_process(journal, provider, output):
    adapter = IBMCloudQPUMISBackend(journal, lambda: FileClient(provider))
    result = adapter.recover("run", 0, timeout=10, submission_id="eval:0")
    Path(output).write_text(json.dumps(result))


def test_restart_recovers_permuted_qpu_circuit_without_resubmit(tmp_path):
    pytest.importorskip("qiskit")
    journal, provider, output = (
        tmp_path / name for name in ("journal.sqlite3", "provider.json", "output.json")
    )
    graph = ReductionGraph(
        ("heavy", "light", "third"),
        {"heavy": 9, "light": 2, "third": 1},
        (),
        {},
        "test",
        "1",
    )
    qubo = build_mwis_qubo(graph, 10)
    problem = CanonicalMWISProblem(graph, qubo, qubo_to_ising(qubo))
    adapter = IBMCloudQPUMISBackend(
        journal, lambda: FileClient(provider, allow_submit=True)
    )
    compilation = adapter.compile(
        problem,
        MISCompilationRequest(
            run_id="run",
            round_index=0,
            node_order=graph.node_ids,
            requested_provider_id="ibm",
            requested_backend_id="cloud_qpu",
            requested_device_id="qpu",
            required_problem_form=ProblemForm.QUBO,
            residual_time_budget_seconds=10,
            requested_backend_family=BackendFamily.GATE_BASED,
            requested_execution_mode=ExecutionMode.REMOTE,
        ),
    )
    assert compilation.completion_status == MISCompletionStatus.COMPLETED
    job = compilation.compiled_job
    execution = adapter.solve(
        job,
        MISBackendRequest(
            "run", 0, job.compiled_job_id, graph.node_ids, None, 1, 10,
            {"shots": 4, "qaoa_maxiter": 2}
        ),
    )
    assert execution.completion_status == MISCompletionStatus.TIME_LIMITED
    assert (
        execution.terminal_reason == TerminalReason.MIS_EXECUTION_TIME_BUDGET_EXHAUSTED
    )
    assert execution.effective_execution_parameters["job_id"] == "remote-1"
    stored = QPUJournal(journal).recover_submission("run", "0/qaoa/eval:0")
    assert json.loads(stored.metadata)["measurement_qubits"] == [2, 0, 1]
    process = multiprocessing.get_context("spawn").Process(
        target=_recover_in_new_process,
        args=(journal, provider, output),
    )
    process.start()
    process.join(20)
    if process.is_alive():
        process.terminate()
        process.join()
        pytest.fail("Fresh recovery process did not finish")
    assert process.exitcode == 0
    recovered = json.loads(output.read_text())
    assert recovered["samples"][0]["delta"] == [1, 0, 0]
    assert recovered["samples"][0]["selection_weight"] == 9
    assert recovered["samples"][0]["occurrence_count"] == 4
    assert json.loads(provider.read_text())["submissions"] == 1


def test_capabilities_report_missing_optional_sdk(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "qreduce.solving.mwis.ibm_cloud_qpu_backend.find_spec", lambda name: None
    )
    capabilities = IBMCloudQPUMISBackend(tmp_path / "unused").capabilities()
    assert not capabilities.runtime_available
    assert (
        capabilities.runtime_terminal_reason
        == TerminalReason.MIS_SDK_DEPENDENCY_UNAVAILABLE
    )


def test_runtime_transport_uses_remaining_deadline_without_replay(monkeypatch):
    requests = pytest.importorskip("requests")
    with requests.Session() as session:
        calls = []

        def post(*args, **kwargs):
            calls.append(kwargs)
            raise requests.exceptions.ReadTimeout

        monkeypatch.setattr(session, "post", post)
        _guard_submission(session, monotonic() + 2)
        with pytest.raises(requests.exceptions.ReadTimeout):
            session.post("https://invalid.example/jobs", timeout=900)
        assert len(calls) == 1
        assert 0 < calls[0]["timeout"] <= 2
        assert calls[0]["allow_redirects"] is False
        assert session.adapters["https://"].max_retries.total == 0


def test_runtime_transport_refuses_expired_deadline(monkeypatch):
    requests = pytest.importorskip("requests")
    with requests.Session() as session:
        monkeypatch.setattr(
            session, "post", lambda *args, **kwargs: pytest.fail("unexpected send")
        )
        _guard_submission(session, monotonic() - 1)
        with pytest.raises(DeadlineBeforeSubmission):
            session.post("https://invalid.example/jobs")
