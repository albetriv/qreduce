"""Exercise offline coordination without provider credentials or SDKs."""

import multiprocessing
import os
import sqlite3
from time import monotonic

import pytest

from qreduce.solving.mwis.ibm_qpu_journal import (
    BindingMismatch,
    JournalError,
    JournalPersistenceError,
    QPUJournal,
    StoredSubmission,
    UncertainSubmission,
)
from qreduce.solving.mwis.ibm_qpu_offline import (
    DeadlineBeforeSubmission,
    OfflineQPUCore,
    WaitTimeout,
)

ARGS = {"run_id": "run", "round_id": 1, "qubo": b"qubo", "circuit": b"circuit", "device": "qpu", "shots": 42}


class Client:
    def __init__(self):
        self.submissions = 0
        self.recoveries = 0
        self.fail = False

    def submit(self, device, circuit, shots, *, deadline, correlation_id):
        self.submissions += 1
        self.submitted_tag = correlation_id
        if self.fail:
            raise TimeoutError("ambiguous")
        return "job"

    def recover(self, device, job_id, timeout, *, correlation_id):
        self.recoveries += 1
        self.recovered_tag = correlation_id
        return device, job_id, timeout


class _CrashingClient:
    def submit(self, *args, **kwargs):
        os._exit(73)


def _crash_during_send(path):
    OfflineQPUCore(QPUJournal(path), _CrashingClient()).submit(**ARGS, metadata=b"metadata")


def test_submit_and_separate_recover(tmp_path):
    client = Client()
    core = OfflineQPUCore(QPUJournal(tmp_path / "j"), client)
    with pytest.raises(JournalError):
        core.recover(**ARGS)
    assert core.submit(**ARGS) == core.submit(**ARGS) == "job"
    assert client.submissions == 1
    device, job_id, remaining = core.recover(**ARGS, timeout=3)
    assert (device, job_id) == ("qpu", "job")
    assert 0 < remaining <= 3
    with pytest.raises(WaitTimeout) as timed_out:
        core.recover(**ARGS, timeout=0)
    assert timed_out.value.job_id == "job"
    assert core.recover(**ARGS)[1] == "job"
    assert client.submissions == 1


@pytest.mark.parametrize(
    "field,value", [("qubo", b"other"), ("circuit", b"other"), ("device", "other"),
                    ("shots", 43), ("metadata", b"other")],
)
def test_binding_rejects_changes(tmp_path, field, value):
    client = Client()
    core = OfflineQPUCore(QPUJournal(tmp_path / "j"), client)
    core.submit(**ARGS)
    with pytest.raises(BindingMismatch):
        core.recover(**(ARGS | {field: value}))
    with pytest.raises(BindingMismatch):
        core.submit(**(ARGS | {field: value}))
    assert client.submissions == 1 and client.recoveries == 0


def test_ambiguous_submission_never_retried(tmp_path):
    client = Client()
    client.fail = True
    core = OfflineQPUCore(QPUJournal(tmp_path / "j"), client)
    with pytest.raises(UncertainSubmission) as failed_send:
        core.submit(**ARGS)
    with pytest.raises(UncertainSubmission):
        core.submit(**ARGS)
    with pytest.raises(UncertainSubmission) as recovery:
        core.recover(run_id="run", round_id=1)
    assert failed_send.value.correlation_id == recovery.value.correlation_id == client.submitted_tag
    assert client.submissions == 1 and client.recoveries == 0


def test_reconcile_verified_job_under_submission_lock(tmp_path):
    path = tmp_path / ".ibm-qpu-jobs" / "run.sqlite3"
    client = Client()
    core = OfflineQPUCore(QPUJournal(path), client)
    identity = {"run_id": "run", "round_id": 1, "job_id": "adopted"}
    with pytest.raises(JournalError, match="journal not found"):
        core.reconcile(**identity)
    assert not path.parent.exists()
    client.fail = True
    with pytest.raises(UncertainSubmission):
        core.submit(**ARGS, metadata=b"metadata")
    assert path.is_file()

    checked = []

    def verify(device, job_id, timeout, *, correlation_id):
        assert len(checked) == 1
        assert (device, job_id, correlation_id) == ("qpu", "adopted", client.submitted_tag)
        assert 0 < timeout <= 3
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT job_id FROM submissions").fetchone() == (None,)
        with pytest.raises(JournalPersistenceError):
            OfflineQPUCore(QPUJournal(path, timeout=0), client).submit(**ARGS)
        return True

    client.verify = verify
    stored = core.reconcile(**identity, timeout=3, validate=checked.append)
    assert isinstance(stored, StoredSubmission)
    assert checked == [stored]
    assert (stored.qubo, stored.circuit, stored.metadata) == (b"qubo", b"circuit", b"metadata")
    assert QPUJournal(path).recover_submission("run", 1) == stored
    del client.verify  # no verification on same-ID replay or a conflicting ID
    assert core.reconcile(**identity) == stored
    with pytest.raises(BindingMismatch):
        core.reconcile(**(identity | {"job_id": "other"}))
    assert core.submit(**ARGS, metadata=b"metadata") == "adopted"
    assert client.submissions == 1 and client.recoveries == 0


def test_reconcile_failure_preserves_uncertain_intent(tmp_path):
    client = Client()
    client.fail = True
    core = OfflineQPUCore(QPUJournal(tmp_path / "j"), client)
    identity = {"run_id": "run", "round_id": 1, "job_id": "candidate"}
    with pytest.raises(UncertainSubmission):
        core.submit(**ARGS)

    with pytest.raises(ValueError):
        core.reconcile(**(identity | {"job_id": " "}))
    with pytest.raises(JournalError, match="submission not found"):
        core.reconcile(**(identity | {"round_id": 2}))

    def reject_artifacts(_):
        raise BindingMismatch("unexpected artifacts")

    with pytest.raises(BindingMismatch, match="unexpected artifacts"):
        core.reconcile(**identity, validate=reject_artifacts)
    with pytest.raises(WaitTimeout):
        core.reconcile(**identity, timeout=0)

    def verify_timeout(*args, **kwargs):
        raise TimeoutError("provider timeout")

    client.verify = verify_timeout
    with pytest.raises(WaitTimeout) as timed_out:
        core.reconcile(**identity)
    assert timed_out.value.job_id == "candidate"
    client.verify = lambda *args, **kwargs: False
    with pytest.raises(BindingMismatch, match="did not verify"):
        core.reconcile(**identity)
    with pytest.raises(UncertainSubmission):
        core.submit(**ARGS)
    assert client.submissions == 1 and client.recoveries == 0


def test_process_death_after_durable_intent_never_reissues_send(tmp_path):
    path = tmp_path / "journal"
    process = multiprocessing.get_context("spawn").Process(target=_crash_during_send, args=(path,))
    process.start()
    process.join(15)
    if process.is_alive():
        process.terminate()
        process.join()
    assert process.exitcode == 73
    client = Client()
    core = OfflineQPUCore(QPUJournal(path), client)
    with pytest.raises(UncertainSubmission) as recovery:
        core.recover(run_id="run", round_id=1)
    with pytest.raises(UncertainSubmission) as submission:
        core.submit(**ARGS, metadata=b"metadata")
    assert recovery.value.correlation_id == submission.value.correlation_id
    assert client.recoveries == client.submissions == 0
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT metadata_bytes, job_id FROM submissions").fetchone() == (b"metadata", None)


def test_exact_artifacts_committed_before_send_and_recovered_after_restart(tmp_path):
    path = tmp_path / "journal"
    metadata = b"\x00decode metadata\xff"

    class InspectingClient(Client):
        def submit(self, device, circuit, shots, **kwargs):
            with sqlite3.connect(path) as db:
                assert db.execute(
                    "SELECT qubo_bytes, circuit_bytes, metadata_bytes, job_id FROM submissions",
                ).fetchone() == (ARGS["qubo"], circuit, metadata, None)
            return super().submit(device, circuit, shots, **kwargs)

    submitting = InspectingClient()
    core = OfflineQPUCore(QPUJournal(path), submitting)
    assert core.submit(**ARGS, metadata=metadata) == "job"
    receiving = Client()
    core = OfflineQPUCore(QPUJournal(path), receiving)

    def validate(stored):
        assert receiving.recoveries == 0
        assert (stored.qubo, stored.circuit, stored.metadata) == (ARGS["qubo"], ARGS["circuit"], metadata)

    stored, result = core.recover_with_artifacts(run_id="run", round_id=1, validate=validate)
    assert result == ("qpu", "job", None)
    assert submitting.submitted_tag == stored.correlation_id == receiving.recovered_tag
    assert receiving.submissions == 0


@pytest.mark.parametrize("column", ["qubo_bytes", "circuit_bytes", "metadata_bytes"])
def test_corrupt_artifacts_never_reach_provider(tmp_path, column):
    journal, client = QPUJournal(tmp_path / "journal"), Client()
    core = OfflineQPUCore(journal, client)
    core.submit(**ARGS)
    with sqlite3.connect(journal.path) as db:
        db.execute(f"UPDATE submissions SET {column} = ?", (b"tampered",))
    with pytest.raises(JournalPersistenceError, match="artifacts") as error:
        core.recover(run_id="run", round_id=1)
    assert error.value.job_id == "job"
    assert client.recoveries == 0


def test_recovery_validation_can_reject_before_provider(tmp_path):
    client = Client()
    core = OfflineQPUCore(QPUJournal(tmp_path / "j"), client)
    core.submit(**ARGS)

    def reject(stored):
        raise ValueError("invalid metadata")

    with pytest.raises(ValueError, match="invalid metadata"):
        core.recover_with_artifacts(run_id="run", round_id=1, validate=reject)
    assert client.recoveries == 0


def test_known_unsent_deadline_does_not_poison_identity(tmp_path):
    class DeadlineClient(Client):
        def submit(self, device, circuit, shots, *, deadline, correlation_id):
            if deadline is not None:
                raise DeadlineBeforeSubmission("proved unsent")
            return super().submit(device, circuit, shots, deadline=deadline, correlation_id=correlation_id)

    client = DeadlineClient()
    journal = QPUJournal(tmp_path / "j")
    core = OfflineQPUCore(journal, client)
    with pytest.raises(DeadlineBeforeSubmission):
        core.submit(**ARGS, deadline=monotonic() - 1)
    assert not journal.path.exists()
    with pytest.raises(DeadlineBeforeSubmission, match="proved unsent"):
        core.submit(**ARGS, deadline=monotonic() + 5)
    with pytest.raises(JournalError, match="submission not found"):
        journal.recover_submission("run", 1)
    assert core.submit(**ARGS) == "job"
    assert client.submissions == 1


def test_late_job_id_is_persisted_but_wait_timeout_has_job_id(tmp_path, monkeypatch):
    tick = 10

    class LateClient(Client):
        def submit(self, *args, **kwargs):
            nonlocal tick
            tick = 30
            return super().submit(*args, **kwargs)

    monkeypatch.setattr("qreduce.solving.mwis.ibm_qpu_offline.monotonic", lambda: tick)
    journal, client = QPUJournal(tmp_path / "j"), LateClient()
    core = OfflineQPUCore(journal, client)
    assert core.submit(**ARGS, deadline=20) == "job"
    with pytest.raises(WaitTimeout) as timeout:
        core.recover(run_id="run", round_id=1, deadline=20)
    assert timeout.value.job_id == journal.recover_submission("run", 1).job_id == "job"
    assert client.recoveries == 0


def test_provider_wait_timeout_preserves_known_id(tmp_path):
    class SlowClient(Client):
        def recover(self, *args, **kwargs):
            raise TimeoutError("provider timeout")

    core = OfflineQPUCore(QPUJournal(tmp_path / "j"), SlowClient())
    core.submit(**ARGS)
    with pytest.raises(WaitTimeout) as timeout:
        core.recover(run_id="run", round_id=1)
    assert timeout.value.job_id == "job"
    assert core.submit(**ARGS) == "job"
    assert core.client.submissions == 1


def test_failed_job_id_persistence_is_typed_and_never_resubmitted(tmp_path):
    journal = QPUJournal(tmp_path / "j")

    class UnwritableClient(Client):
        def submit(self, *args, **kwargs):
            with sqlite3.connect(journal.path) as db:
                db.execute("""CREATE TRIGGER refuse_id BEFORE UPDATE OF job_id ON submissions
                              BEGIN SELECT RAISE(ABORT, 'write failure'); END""")
            return super().submit(*args, **kwargs)

    client = UnwritableClient()
    core = OfflineQPUCore(journal, client)
    with pytest.raises(JournalPersistenceError) as persistence:
        core.submit(**ARGS)
    assert persistence.value.job_id == "job"
    assert persistence.value.correlation_id == client.submitted_tag
    with pytest.raises(UncertainSubmission):
        core.submit(**ARGS)
    assert client.submissions == 1


def test_unwritable_journal_blocks_provider_send(tmp_path):
    client = Client()
    parent = tmp_path / "parent_is_a_file"
    parent.touch()
    journal = QPUJournal(parent / "journal")
    core = OfflineQPUCore(journal, client)
    with pytest.raises(JournalPersistenceError) as error:
        core.submit(**ARGS)
    assert error.value.job_id is None
    assert client.submissions == 0
