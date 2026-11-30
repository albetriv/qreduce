"""Provider-independent submission coordinator; no SDK or network is created here.

The client implements submit(device, circuit, shots, *, deadline, correlation_id),
recover(device, job_id, timeout, *, correlation_id), and read-only
verify(device, job_id, timeout, *, correlation_id) for explicit reconciliation. A deadline is an
absolute time.monotonic() timestamp; a timeout is a relative wait in seconds.
Artifacts are serialized bytes; serialization and compatibility are the caller's
responsibility. No timeout here cancels a remote job.
"""

import sqlite3
from math import isfinite
from time import monotonic

from qreduce.solving.mwis.ibm_qpu_journal import (
    BindingMismatch,
    JournalPersistenceError,
    StoredSubmission,
    SubmissionBinding,
    UncertainSubmission,
    _artifact_hashes,
)


class DeadlineBeforeSubmission(TimeoutError):
    """The local deadline expired before any remote send was attempted."""


class WaitTimeout(TimeoutError):
    """Local recovery timed out. A remote job was not cancelled."""

    def __init__(self, job_id):
        """Retain the remote ID if the journal made it available."""
        super().__init__("local wait expired; remote work was not cancelled")
        self.job_id = job_id


def binding_for(*, run_id, round_id, qubo, circuit, device, shots, metadata=b""):
    """Bind exact serialized artifacts to the run, device and shot count."""
    qubo_hash, circuit_hash, metadata_hash = _artifact_hashes(qubo, circuit, metadata)
    return SubmissionBinding(
        run_id, str(round_id), qubo_hash, circuit_hash, device, shots, metadata_hash,
    )


def _validate_time(value, name):
    if value is not None and (
        isinstance(value, bool) or not isinstance(value, (int, float))
        or not isfinite(value) or (name == "timeout" and value < 0)
    ):
        raise ValueError(f"invalid {name}")


def _expired(deadline):
    return deadline is not None and monotonic() >= deadline


def _lock_deadline(exc, deadline):
    code = getattr(exc.__cause__, "sqlite_errorcode", 0)
    return _expired(deadline) and (code & 0xff) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


class OfflineQPUCore:
    """Coordinate explicit submission and separate recovery with an injected client."""

    def __init__(self, journal, client):
        """Initialize the coordinator with its journal and client."""
        self.journal = journal
        self.client = client

    def submit(self, *, run_id, round_id, qubo, circuit, device, shots, metadata=b"", deadline=None):
        """Submit at most once for a recorded intent; never wait for a result."""
        _validate_time(deadline, "deadline")
        binding = binding_for(run_id=run_id, round_id=round_id, qubo=qubo,
                              circuit=circuit, device=device, shots=shots, metadata=metadata)
        if _expired(deadline):
            raise DeadlineBeforeSubmission("deadline expired before establishing intent")
        entered_journal = False
        try:
            with self.journal.submission(
                binding, qubo=qubo, circuit=circuit, metadata=metadata, deadline=deadline,
            ) as intent:
                entered_journal = True
                if not intent.should_submit:
                    return intent.job_id
                try:
                    if _expired(deadline):
                        raise DeadlineBeforeSubmission("deadline expired before submission")
                    job_id = self.client.submit(
                        device, circuit, shots, deadline=deadline,
                        correlation_id=binding.correlation_id,
                    )
                    if not isinstance(job_id, str) or not job_id or job_id != job_id.strip():
                        raise ValueError("provider did not return a valid job ID")
                except DeadlineBeforeSubmission:
                    # The client may only signal this before initiating a send.
                    intent.discard_unsent()
                    raise
                except Exception as exc:
                    raise UncertainSubmission(
                        "send outcome unknown; reconcile before any retry",
                        correlation_id=binding.correlation_id,
                    ) from exc
                # Always persist a known ID, even when the deadline elapsed in submit.
                intent.record_job_id(job_id)
                return intent.job_id
        except JournalPersistenceError as exc:
            if not entered_journal and _lock_deadline(exc, deadline):
                raise DeadlineBeforeSubmission("deadline expired while entering the journal") from exc
            raise

    def reconcile(self, *, run_id, round_id, job_id, timeout=None, validate=None) -> StoredSubmission:
        """Verify and persist an explicit job ID without submitting or fetching results."""
        _validate_time(timeout, "timeout")
        deadline = None if timeout is None else monotonic() + timeout

        def verify(device, candidate, correlation_id):
            remaining = None if deadline is None else deadline - monotonic()
            if remaining is not None and remaining <= 0:
                raise WaitTimeout(candidate)
            try:
                verified = self.client.verify(device, candidate, remaining, correlation_id=correlation_id)
            except TimeoutError as exc:
                raise WaitTimeout(candidate) from exc
            if _expired(deadline):
                raise WaitTimeout(candidate)
            return verified

        try:
            return self.journal.reconcile(
                run_id, round_id, job_id, verify=verify, validate=validate, deadline=deadline,
            )
        except JournalPersistenceError as exc:
            if _lock_deadline(exc, deadline) and exc.job_id is None:
                raise WaitTimeout(job_id) from exc
            raise

    def recover(self, *, run_id, round_id, qubo=None, circuit=None, device=None, shots=None,
                metadata=b"", timeout=None, deadline=None):
        """Return the raw result, optionally checking an expected legacy-style binding."""
        validate = None
        if any(value is not None for value in (qubo, circuit, device, shots)) or metadata != b"":
            expected = binding_for(run_id=run_id, round_id=round_id, qubo=qubo,
                                   circuit=circuit, device=device, shots=shots, metadata=metadata)

            def validate(stored):
                if stored.binding != expected:
                    raise BindingMismatch("run and round have a different binding")

        _, result = self.recover_with_artifacts(
            run_id=run_id, round_id=round_id, timeout=timeout, deadline=deadline, validate=validate,
        )
        return result

    def recover_with_artifacts(self, *, run_id, round_id, timeout=None, deadline=None, validate=None):
        """Recover by identity; verify artifacts and run validation before provider access."""
        _validate_time(timeout, "timeout")
        _validate_time(deadline, "deadline")
        if timeout is not None:
            wait_deadline = monotonic() + timeout
            deadline = wait_deadline if deadline is None else min(deadline, wait_deadline)
        try:
            stored = self.journal.recover_submission(run_id, round_id, deadline=deadline)
        except JournalPersistenceError as exc:
            if _lock_deadline(exc, deadline):
                raise WaitTimeout(exc.job_id) from exc
            raise
        if _expired(deadline):
            raise WaitTimeout(stored.job_id)
        if validate is not None:
            validate(stored)
        remaining = None if deadline is None else deadline - monotonic()
        if remaining is not None and remaining <= 0:
            raise WaitTimeout(stored.job_id)
        try:
            result = self.client.recover(
                stored.binding.device, stored.job_id, remaining, correlation_id=stored.correlation_id,
            )
        except TimeoutError as exc:
            raise WaitTimeout(stored.job_id) from exc
        if _expired(deadline):
            raise WaitTimeout(stored.job_id)
        return stored, result
