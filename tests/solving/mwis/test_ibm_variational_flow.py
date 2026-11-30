"""Exercise variational QPU submission and recovery without network access."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from io import BytesIO
from threading import Barrier
from types import SimpleNamespace

import pytest

from qreduce.artifacts.metadata import canonical_json_bytes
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
from qreduce.solving.mwis.ibm_qpu_journal import (
    JournalError,
    QPUJournal,
    UncertainSubmission,
)
from qreduce.solving.mwis.ibm_qpu_offline import binding_for
from qreduce.solving.mwis.ibm_qpu_runtime import RemoteJobFailure
from qreduce.status import BackendFamily, ExecutionMode, ProblemForm, TerminalReason


class ScriptedClient:
    def __init__(self, failure=None):
        self.failure = failure
        self.prepared = []
        self.submitted = []
        self.recovered = []
        self.counts = [
            {"00": 2, "10": 2},  # Mean QUBO energy 2, including offset.
            {"01": 3, "10": 1},  # Mean -0.5: the best evaluated point.
            {"11": 4},  # Mean 4, including the edge penalty.
            {"10": 4},  # Separate final sample, not the best evaluation's counts.
        ]

    def prepare(self, device, circuit, shots):
        assert device == "offline-qpu"
        assert shots == 4
        assert not circuit.parameters
        self.prepared.append(circuit)
        return circuit

    def submit(self, device, circuit, shots, *, deadline, correlation_id):
        from qiskit import qpy

        assert device == "offline-qpu"
        assert shots == 4
        assert deadline is not None
        (loaded,) = qpy.load(BytesIO(circuit))
        assert not loaded.parameters
        record = {
            "job_id": f"remote-{len(self.submitted)}",
            "correlation_id": correlation_id,
            "parameters": loaded.metadata["qaoa_parameters"],
        }
        self.submitted.append(record)
        return record["job_id"]

    def recover(self, device, job_id, timeout, *, correlation_id):
        index = int(job_id.split("-")[1])
        assert device == "offline-qpu"
        assert timeout > 0
        assert correlation_id == self.submitted[index]["correlation_id"]
        self.recovered.append(job_id)
        if index == 1 and self.failure is not None:
            raise self.failure
        return self.counts[index]


@pytest.fixture
def flow(tmp_path, monkeypatch):
    pytest.importorskip("qiskit")
    variational = pytest.importorskip("qreduce.solving.mwis.ibm_qaoa_variational")
    points = ([0.8, 0.8, 0.4, 0.4], [1.8, 0.8, 0.4, 0.4], [0.8, 1.8, 0.4, 0.4])
    objectives = []

    def minimize(objective, initial, *, method, options):
        assert method == "COBYLA"
        # SciPy's simplex minimum may exceed the enforced remote-call budget.
        assert options["maxiter"] >= 3
        assert list(initial) == points[0]
        for point in points:
            objectives.append(objective(point))
        return SimpleNamespace(success=True, message="offline optimization complete")

    monkeypatch.setattr(variational, "minimize", minimize)
    graph = ReductionGraph(
        ("heavy", "light"), {"heavy": 4, "light": 2},
        (("heavy", "light"),), {("heavy", "light"): "test conflict"}, "test", "1",
    )
    qubo = replace(build_mwis_qubo(graph, 7), offset=3.0)
    problem = CanonicalMWISProblem(graph, qubo, qubo_to_ising(qubo))
    client = ScriptedClient()
    path = tmp_path / "journal.sqlite3"
    backend = IBMCloudQPUMISBackend(path, lambda: client)
    compilation = backend.compile(
        problem,
        MISCompilationRequest(
            run_id="variational-run", round_index=0, node_order=graph.node_ids,
            requested_provider_id="ibm", requested_backend_id="cloud_qpu",
            requested_device_id="offline-qpu", required_problem_form=ProblemForm.QUBO,
            residual_time_budget_seconds=60,
            requested_backend_family=BackendFamily.GATE_BASED,
            requested_execution_mode=ExecutionMode.REMOTE,
        ),
    )
    assert compilation.completion_status == MISCompletionStatus.COMPLETED
    job = compilation.compiled_job
    request = MISBackendRequest(
        job.run_id, 0, job.compiled_job_id, graph.node_ids, None, 1, 60,
        {"shots": 4, "qaoa_reps": 2, "qaoa_maxiter": 3},
    )
    return SimpleNamespace(
        backend=backend, client=client, job=job, request=request,
        path=path, journal=QPUJournal(path), points=points, objectives=objectives,
    )


def _stored(flow, submission_id):
    return flow.journal.recover_submission(flow.job.run_id, f"0/qaoa/{submission_id}")


def _assert_restart_rejected(flow, monkeypatch):
    def unexpected_optimizer(*args, **kwargs):
        pytest.fail("COBYLA must not restart for an already reserved run/round")

    monkeypatch.setattr(
        "qreduce.solving.mwis.ibm_qaoa_variational.minimize", unexpected_optimizer,
    )
    before = (len(flow.client.prepared), len(flow.client.submitted), len(flow.client.recovered))
    # A new adapter instance must respect the durable reservation too.
    restarted = IBMCloudQPUMISBackend(flow.path, lambda: flow.client)
    result = restarted.solve(flow.job, flow.request)
    assert result.completion_status == MISCompletionStatus.FAILED
    assert result.terminal_reason == TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH
    assert before == (
        len(flow.client.prepared), len(flow.client.submitted), len(flow.client.recovered),
    )


def test_multiple_evaluations_and_distinct_final_job(flow, monkeypatch):
    result = flow.backend.solve(flow.job, flow.request)
    assert result.completion_status == MISCompletionStatus.COMPLETED
    assert result.terminal_reason is None
    params = result.effective_execution_parameters
    identities = ["eval:0", "eval:1", "eval:2", "final"]
    assert [record["submission_id"] for record in params["jobs"]] == identities
    assert [record["submission_id"] for record in params["evaluations"]] == identities[:-1]
    assert flow.objectives == pytest.approx([2.0, -0.5, 4.0])
    assert [record["objective"] for record in params["jobs"]] == pytest.approx([2, -0.5, 4, 1])
    assert params["qaoa_objective"] == pytest.approx(-0.5)
    assert params["qaoa_evaluations"] == 3
    assert params["qaoa_optimal_parameters"] == flow.points[1]
    assert params["maximum_total_shots"] == 16
    assert params["submission_state"] == "completed"
    assert len(flow.client.prepared) == len(flow.client.submitted) == 4
    assert len({record["job_id"] for record in flow.client.submitted}) == 4
    assert len({record["correlation_id"] for record in flow.client.submitted}) == 4
    for identity, record, remote in zip(identities, params["jobs"], flow.client.submitted):
        stored = _stored(flow, identity)
        assert record["job_id"] == stored.job_id == remote["job_id"]
        assert record["correlation_id"] == stored.correlation_id == remote["correlation_id"]
        metadata = json.loads(stored.metadata)["qaoa"]
        assert metadata["submission_id"] == identity
        assert metadata["parameters"] == record["parameters"] == remote["parameters"]
        assert metadata["optimizer"] == "COBYLA"
        assert metadata["reps"] == 2
        assert metadata["max_evaluations"] == 3
    assert params["jobs"][-1]["parameters"] == flow.points[1]
    assert params["job_id"] == "remote-3"
    assert params["correlation_id"] == _stored(flow, "final").correlation_id
    assert len(result.samples) == 1
    assert tuple(result.samples[0].delta) == (0, 1)
    assert result.samples[0].occurrence_count == 4
    _assert_restart_rejected(flow, monkeypatch)
    recovered = flow.backend.recover(flow.job.run_id, 0, timeout=10)
    assert recovered["job_id"] == "remote-3"
    assert recovered["samples"][0]["delta"] == [0, 1]
    assert len(flow.client.submitted) == 4


def test_missing_maxiter_rejected_before_provider_or_journal_access(flow, monkeypatch):
    def unexpected_core():
        pytest.fail("Invalid execution must not create a client or reserve a run")

    monkeypatch.setattr(flow.backend, "_core", unexpected_core)
    request = replace(flow.request, execution_parameters={"shots": 4})
    result = flow.backend.solve(flow.job, request)
    assert result.completion_status == MISCompletionStatus.FAILED
    assert result.terminal_reason == TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH
    assert not result.samples
    assert not flow.client.prepared
    assert not flow.client.submitted
    assert not flow.path.exists()
    assert not flow.journal.lock_path.exists()


@pytest.mark.parametrize(
    "failure,status,reason,state",
    [
        (RemoteJobFailure("remote_failed"), MISCompletionStatus.FAILED,
         TerminalReason.MIS_EXECUTION_FAILED, "remote_failed"),
        (TimeoutError("private-provider-detail"), MISCompletionStatus.TIME_LIMITED,
         TerminalReason.MIS_EXECUTION_TIME_BUDGET_EXHAUSTED, "local_wait_expired"),
        (RuntimeError("private-provider-detail"), MISCompletionStatus.FAILED,
         TerminalReason.MIS_EXECUTION_FAILED, None),
    ],
    ids=["remote-failure", "local-timeout", "provider-error"],
)
def test_later_evaluation_failure_retains_jobs_without_final(
    flow, monkeypatch, failure, status, reason, state,
):
    flow.client.failure = failure
    result = flow.backend.solve(flow.job, flow.request)
    assert result.completion_status == status
    assert result.terminal_reason == reason
    assert "private-provider-detail" not in result.diagnostic_message
    assert not result.samples
    params = result.effective_execution_parameters
    assert params["submission_id"] == "eval:1"
    assert params["job_id"] == "remote-1"
    if state is not None:
        assert params["submission_state"] == state
    assert [record["submission_id"] for record in params["jobs"]] == ["eval:0", "eval:1"]
    assert len(params["evaluations"]) == 1
    assert params["evaluations"][0]["objective"] == pytest.approx(2)
    assert flow.objectives == pytest.approx([2])
    assert len(flow.client.submitted) == len(flow.client.prepared) == 2
    for index, record in enumerate(params["jobs"]):
        stored = _stored(flow, f"eval:{index}")
        assert stored.job_id == record["job_id"] == f"remote-{index}"
        assert stored.correlation_id == flow.client.submitted[index]["correlation_id"]
        assert json.loads(stored.metadata)["qaoa"]["submission_id"] == f"eval:{index}"
    assert _stored(flow, "eval:0").correlation_id != _stored(flow, "eval:1").correlation_id
    with pytest.raises(JournalError, match="submission not found"):
        _stored(flow, "final")
    _assert_restart_rejected(flow, monkeypatch)
    # Explicit read-only recovery can retrieve the interrupted evaluation later.
    flow.client.failure = None
    recovered = flow.backend.recover(flow.job.run_id, 0, timeout=10, submission_id="eval:1")
    assert recovered["job_id"] == "remote-1"
    assert recovered["qaoa"]["submission_id"] == "eval:1"
    assert recovered["qaoa"]["parameters"] == flow.points[1]
    with pytest.raises(JournalError, match="submission not found"):
        flow.backend.recover(flow.job.run_id, 0, timeout=10)
    assert len(flow.client.submitted) == 2


def test_legacy_single_job_recovers_without_submission_id(flow, monkeypatch):
    from qiskit import qpy

    from qreduce.solving.mwis.ibm_local_backend import (
        BETA,
        GAMMA,
        _qubo_scale,
        build_qaoa_circuit,
    )

    problem = flow.job.compiled_problem
    circuit, gamma, beta = build_qaoa_circuit(problem.qubo)
    circuit = circuit.assign_parameters({gamma: GAMMA, beta: BETA})
    stream = BytesIO()
    qpy.dump(circuit, stream)
    # Historical single-job metadata has no qaoa submission identity.
    compilation = {
        "gamma": GAMMA, "beta": BETA, "depth": 1,
        "qubo_scale": _qubo_scale(problem.qubo),
    }
    metadata = canonical_json_bytes({
        "version": 1, "graph": problem.graph.to_dict(),
        "measurement_qubits": [0, 1], "compiled_job_id": "legacy-job",
        "compilation": compilation,
    })
    artifacts = {
        "qubo": canonical_json_bytes(problem.qubo.to_dict()),
        "circuit": stream.getvalue(), "metadata": metadata,
    }
    binding = binding_for(
        run_id="legacy-run", round_id=0, device="offline-qpu", shots=4,
        **artifacts,
    )
    with flow.journal.submission(binding, **artifacts) as intent:
        intent.record_job_id("legacy-remote")

    def forbidden(*args, **kwargs):
        pytest.fail("Legacy recovery must not prepare, submit, or optimize")

    calls = []

    def recover(device, job_id, timeout, *, correlation_id):
        calls.append((device, job_id, correlation_id))
        assert timeout > 0
        return {"01": 4}

    monkeypatch.setattr(flow.client, "prepare", forbidden)
    monkeypatch.setattr(flow.client, "submit", forbidden)
    monkeypatch.setattr(flow.client, "recover", recover)
    monkeypatch.setattr("qreduce.solving.mwis.ibm_qaoa_variational.minimize", forbidden)
    recovered = flow.backend.recover("legacy-run", 0, timeout=10)
    assert calls == [("offline-qpu", "legacy-remote", binding.correlation_id)]
    assert recovered["job_id"] == "legacy-remote"
    assert recovered["qaoa"] is None
    assert recovered["samples"][0]["delta"] == [1, 0]
    assert recovered["samples"][0]["selection_weight"] == 4
    assert recovered["samples"][0]["occurrence_count"] == 4
    assert not flow.journal.variational_run("legacy-run", 0)
    assert flow.journal.recover_submission("legacy-run", 0).metadata == metadata


@pytest.mark.parametrize("attempt", range(3))
def test_concurrent_variational_reservation_has_exactly_one_winner(tmp_path, attempt):
    path = tmp_path / f"race-{attempt}.sqlite3"
    barrier = Barrier(8)

    def reserve():
        journal = QPUJournal(path, timeout=10)
        barrier.wait(timeout=10)
        try:
            journal.variational_run("race-run", 0, reserve=True)
        except JournalError as error:
            # Lock/persistence errors must not masquerade as correct rejection.
            assert type(error) is JournalError
            assert "Round already started" in str(error)
            return False
        return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        winners = list(pool.map(lambda _: reserve(), range(8)))
    assert winners.count(True) == 1
    assert winners.count(False) == 7
    journal = QPUJournal(path)
    assert journal.variational_run("race-run", 0)
    with pytest.raises(JournalError, match="Round already started"):
        journal.variational_run("race-run", 0, reserve=True)
    # The reservation is scoped to the run and round, not globally.
    journal.variational_run("race-run", 1, reserve=True)
    journal.variational_run("another-run", 0, reserve=True)


def test_uncertain_second_evaluation_requires_tag_verified_reconciliation(flow, monkeypatch):
    submit = flow.client.submit

    def uncertain_submit(*args, **kwargs):
        job_id = submit(*args, **kwargs)
        if job_id == "remote-1":
            # Provider accepted the send, but its response was lost locally.
            raise TimeoutError("private-provider-detail")
        return job_id

    monkeypatch.setattr(flow.client, "submit", uncertain_submit)
    result = flow.backend.solve(flow.job, flow.request)
    assert result.completion_status == MISCompletionStatus.FAILED
    assert result.terminal_reason == TerminalReason.MIS_REMOTE_SUBMISSION_FAILED
    assert "private-provider-detail" not in result.diagnostic_message
    assert not result.samples
    params = result.effective_execution_parameters
    assert params["submission_state"] == "submission_uncertain"
    assert params["submission_id"] == "eval:1"
    tag = params["correlation_id"]
    assert tag == flow.client.submitted[1]["correlation_id"]
    assert tag != _stored(flow, "eval:0").correlation_id
    assert len(params["evaluations"]) == 1
    assert flow.objectives == pytest.approx([2])
    with pytest.raises(UncertainSubmission) as caught:
        _stored(flow, "eval:1")
    assert caught.value.correlation_id == tag
    with pytest.raises(UncertainSubmission):
        flow.backend.recover(flow.job.run_id, 0, timeout=10, submission_id="eval:1")
    assert flow.client.recovered == ["remote-0"]
    _assert_restart_rejected(flow, monkeypatch)

    verified = []

    def verify(device, job_id, timeout, *, correlation_id):
        verified.append((device, job_id, correlation_id))
        assert timeout > 0
        assert device == "offline-qpu"
        assert correlation_id == tag
        return job_id == "remote-1"

    monkeypatch.setattr(flow.client, "verify", verify, raising=False)
    with pytest.raises(JournalError, match="did not verify"):
        flow.backend.reconcile(
            flow.job.run_id, 0, "wrong-job", timeout=10, submission_id="eval:1",
        )
    with pytest.raises(UncertainSubmission):
        _stored(flow, "eval:1")
    reconciled = flow.backend.reconcile(
        flow.job.run_id, 0, "remote-1", timeout=10, submission_id="eval:1",
    )
    assert reconciled["job_id"] == "remote-1"
    assert reconciled["correlation_id"] == tag
    stored = _stored(flow, "eval:1")
    assert stored.correlation_id == tag
    assert stored.job_id == "remote-1"
    metadata = json.loads(stored.metadata)["qaoa"]
    assert metadata["submission_id"] == "eval:1"
    assert metadata["parameters"] == flow.points[1]
    recovered = flow.backend.recover(
        flow.job.run_id, 0, timeout=10, submission_id="eval:1",
    )
    assert recovered["job_id"] == "remote-1"
    assert recovered["qaoa"] == metadata
    assert verified == [
        ("offline-qpu", "wrong-job", tag), ("offline-qpu", "remote-1", tag),
    ]
    with pytest.raises(JournalError, match="submission not found"):
        flow.backend.recover(flow.job.run_id, 0, timeout=10)
    assert len(flow.client.submitted) == 2
    assert len(flow.client.prepared) == 2