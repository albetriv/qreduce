"""Offline journal tests, including actual cross-process exclusion."""

import multiprocessing
import os
import sqlite3
from dataclasses import replace
from time import monotonic

import pytest

from qreduce.solving.mwis.ibm_qpu_journal import (
    BindingMismatch,
    JournalError,
    JournalPersistenceError,
    QPUJournal,
    SubmissionBinding,
    UncertainSubmission,
)
from qreduce.solving.mwis.ibm_qpu_offline import (
    DeadlineBeforeSubmission,
    OfflineQPUCore,
    WaitTimeout,
)

BINDING = SubmissionBinding("run", "round", "qubo-hash", "circuit-hash", "device", 100)


def _hold(path, ready, release):
    with QPUJournal(path).submission(BINDING) as intent:
        ready.set()
        release.wait(10)
        intent.record_job_id("remote-1")


def _crash(path):
    with QPUJournal(path).submission(BINDING):
        os._exit(0)


def test_persist_and_recover(tmp_path):
    journal = QPUJournal(tmp_path / "journal.db")
    with journal.submission(BINDING) as intent:
        assert intent.should_submit
        # A different connection sees the committed intent before submission.
        with sqlite3.connect(journal.path) as db:
            assert db.execute("SELECT job_id FROM submissions").fetchone() == (None,)
        intent.record_job_id("remote-1")
        assert not intent.should_submit
    with pytest.raises(JournalError):
        intent.record_job_id("remote-1")
    with QPUJournal(journal.path).submission(BINDING) as recovered:
        assert not recovered.should_submit
        assert recovered.job_id == "remote-1"
        with pytest.raises(JournalError):
            recovered.record_job_id("different")


@pytest.mark.parametrize("field,value", [("qubo", "q2"), ("circuit", "c2"), ("device", "d2"), ("shots", 101)])
def test_binding_mismatch(tmp_path, field, value):
    journal = QPUJournal(tmp_path / "journal")
    with journal.submission(BINDING) as intent:
        intent.record_job_id("id")
    with pytest.raises(BindingMismatch), journal.submission(replace(BINDING, **{field: value})):
        pass


def test_uncertain_on_exception_and_crash(tmp_path):
    path = tmp_path / "journal"
    process = multiprocessing.get_context("spawn").Process(target=_crash, args=(path,))
    process.start()
    process.join(15)
    assert process.exitcode == 0
    with pytest.raises(UncertainSubmission), QPUJournal(path).submission(BINDING):
        pass
    other = replace(BINDING, round_id="other")
    with pytest.raises(RuntimeError), QPUJournal(path).submission(other):
        raise RuntimeError("submission failed")
    with pytest.raises(UncertainSubmission), QPUJournal(path).submission(other):
        pass


def test_cross_process_exclusion(tmp_path):
    path = tmp_path / "journal"
    ctx = multiprocessing.get_context("spawn")
    ready, release = ctx.Event(), ctx.Event()
    process = ctx.Process(target=_hold, args=(path, ready, release))
    process.start()
    try:
        assert ready.wait(15)
        with pytest.raises(JournalPersistenceError), QPUJournal(path, timeout=0.1).submission(BINDING):
            pytest.fail("lock was not held")
        core = OfflineQPUCore(QPUJournal(path, timeout=5), object())
        with pytest.raises(DeadlineBeforeSubmission):
            core.submit(run_id="other", round_id=1, qubo=b"q", circuit=b"c", device="device",
                        shots=100, deadline=monotonic() + 0.05)
        with pytest.raises(WaitTimeout):
            core.recover(run_id="run", round_id="round", timeout=0.05)
    finally:
        release.set()
        process.join(15)
        if process.is_alive():
            process.terminate()
            process.join()
    assert process.exitcode == 0
    with QPUJournal(path).submission(BINDING) as intent:
        assert intent.job_id == "remote-1"


def test_legacy_row_is_not_reissued_or_misrepresented_as_recoverable_artifacts(tmp_path):
    journal = QPUJournal(tmp_path / "journal")
    journal.lock_path.touch()
    with sqlite3.connect(journal.path) as db:
        db.execute("""CREATE TABLE submissions (run_id TEXT, round_id TEXT, qubo TEXT, circuit TEXT,
                      device TEXT, shots INTEGER, job_id TEXT, PRIMARY KEY (run_id, round_id))""")
        db.execute("INSERT INTO submissions VALUES (?, ?, ?, ?, ?, ?, ?)", (
            BINDING.run_id, BINDING.round_id, BINDING.qubo, BINDING.circuit,
            BINDING.device, BINDING.shots, "legacy-job",
        ))
    assert journal.recover_job_id(BINDING) == "legacy-job"
    with pytest.raises(JournalPersistenceError, match="artifacts"):
        journal.recover_submission(BINDING.run_id, BINDING.round_id)
    with journal.submission(BINDING) as existing:
        assert existing.job_id == "legacy-job" and not existing.should_submit
    assert journal.recover_job_id(BINDING) == "legacy-job"


@pytest.mark.parametrize("field,value", [("run_id", ""), ("round_id", " x"), ("shots", True), ("shots", 0)])
def test_invalid_binding(field, value):
    with pytest.raises(ValueError):
        replace(BINDING, **{field: value})
