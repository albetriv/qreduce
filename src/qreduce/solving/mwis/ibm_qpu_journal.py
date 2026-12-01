"""Durable fail-closed QPU submission journal, independent of provider SDKs.

All participants must use the same stable path on a local filesystem. Hold
``submission`` across the remote call and persist its ID before releasing it.
An intent without an ID is ambiguous and is never automatically retried.
"""

import os
import sqlite3
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from hashlib import sha256
from json import dumps
from math import ceil
from pathlib import Path
from time import monotonic


class JournalError(RuntimeError):
    """The journal cannot safely authorize this operation."""


class BindingMismatch(JournalError):
    """A run and round already have a different submission binding."""


class UncertainSubmission(JournalError):
    """An existing intent has no job ID; reconciliation is required."""

    def __init__(self, message, *, correlation_id=None):
        """Attach the stable provider tag if available."""
        super().__init__(message)
        self.correlation_id = correlation_id


class JournalPersistenceError(JournalError):
    """The journal could not reliably read or persist submission state."""

    def __init__(self, message, *, job_id=None, correlation_id=None):
        """Attach the known remote ID and correlation tag, if available."""
        super().__init__(message)
        self.job_id = job_id
        self.correlation_id = correlation_id


@dataclass(frozen=True)
class SubmissionBinding:
    """Exact submission identifiers including artifact fingerprints.

    Artifact-backed rows use SHA-256 for all three artifacts. Metadata is
    absent only for legacy binding-only rows, which cannot recover artifacts.
    """

    run_id: str
    round_id: str
    qubo: str
    circuit: str
    device: str
    shots: int
    metadata: str | None = None

    def __post_init__(self):
        for name in ("run_id", "round_id", "qubo", "circuit", "device"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value or value != value.strip():
                raise ValueError(f"{name} must be a nonempty, trimmed string")
        if type(self.shots) is not int or self.shots <= 0:
            raise ValueError("shots must be a positive integer")
        if self.metadata is not None and (
            not isinstance(self.metadata, str) or not self.metadata or self.metadata != self.metadata.strip()
        ):
            raise ValueError("metadata fingerprint must be a nonempty, trimmed string")

    @property
    def correlation_id(self):
        """Stable provider tag for reconciling an intent without a job ID."""
        payload = dumps(
            (self.run_id, self.round_id, self.qubo, self.circuit, self.device,
             self.shots, self.metadata), separators=(",", ":"),
        ).encode("ascii")
        return "qreduce-" + sha256(payload).hexdigest()[:48]


@dataclass(frozen=True)
class StoredSubmission:
    """A known job and the exact serialized artifacts committed with its intent."""

    binding: SubmissionBinding
    job_id: str
    qubo: bytes
    circuit: bytes
    metadata: bytes

    @property
    def correlation_id(self):
        """Return the provider tag associated with this submission."""
        return self.binding.correlation_id


def _artifact_hashes(qubo, circuit, metadata):
    if not isinstance(qubo, bytes) or not qubo or not isinstance(circuit, bytes) or not circuit:
        raise ValueError("QUBO and circuit must be nonempty serialized bytes")
    if not isinstance(metadata, bytes):
        raise TypeError("metadata must be serialized bytes")
    return tuple(sha256(value).hexdigest() for value in (qubo, circuit, metadata))


def _job_id(row_id, binding):
    if not isinstance(row_id, str) or not row_id or row_id != row_id.strip():
        raise UncertainSubmission(
            "intent has no valid job ID; reconcile before any retry",
            correlation_id=binding.correlation_id,
        )
    return row_id


_CREATE = """
CREATE TABLE IF NOT EXISTS submissions (
    run_id TEXT NOT NULL, round_id TEXT NOT NULL, qubo TEXT NOT NULL,
    circuit TEXT NOT NULL, device TEXT NOT NULL, shots INTEGER NOT NULL,
    job_id TEXT, qubo_bytes BLOB, circuit_bytes BLOB, metadata_bytes BLOB,
    metadata_hash TEXT, PRIMARY KEY (run_id, round_id)
)
"""
_SELECT = """
SELECT qubo, circuit, device, shots, job_id, qubo_bytes, circuit_bytes,
       metadata_bytes, metadata_hash FROM submissions WHERE run_id = ? AND round_id = ?
"""
_ARTIFACT_COLUMNS = {
    "qubo_bytes": "BLOB", "circuit_bytes": "BLOB",
    "metadata_bytes": "BLOB", "metadata_hash": "TEXT",
}


class Submission:
    """A lock-scoped submission decision and its durable job ID, if any."""

    def __init__(self, connection, binding, job_id):
        """Initialize a submission scoped to the journal connection."""
        self._connection = connection
        self.binding = binding
        self.job_id = job_id
        self._active = True
        self._discarded = False

    @property
    def should_submit(self):
        """Whether this new intent authorizes a submission."""
        return self.job_id is None and self._active and not self._discarded

    def discard_unsent(self):
        """Remove this new intent only when the caller knows no send was attempted."""
        if not self.should_submit:
            raise JournalError("only a new unidentified intent can be discarded")
        self._write(
            "DELETE FROM submissions WHERE run_id = ? AND round_id = ? AND job_id IS NULL", (),
        )
        self._discarded = True

    def record_job_id(self, job_id):
        """Durably record the remote ID while the submission lock is held."""
        if not self._active or self._discarded:
            raise JournalError("submission context is closed")
        if not isinstance(job_id, str) or not job_id or job_id != job_id.strip():
            raise ValueError("job_id must be a nonempty, trimmed string")
        if self.job_id is not None:
            if self.job_id != job_id:
                raise JournalError("job ID is already bound")
            return
        self._write(
            "UPDATE submissions SET job_id = ? WHERE run_id = ? AND round_id = ? AND job_id IS NULL",
            (job_id,), job_id=job_id,
        )
        self.job_id = job_id

    def _write(self, sql, params, *, job_id=None):
        try:
            self._connection.execute("BEGIN IMMEDIATE")
            cursor = self._connection.execute(
                sql, (*params, self.binding.run_id, self.binding.round_id),
            )
            if cursor.rowcount != 1:
                raise JournalError("intent changed unexpectedly")
            self._connection.commit()
        except (sqlite3.Error, JournalError) as exc:
            with suppress(sqlite3.Error):
                self._connection.rollback()
            raise JournalPersistenceError(
                "could not durably update the submission intent", job_id=job_id,
                correlation_id=self.binding.correlation_id,
            ) from exc


class QPUJournal:
    """SQLite journal with a separate lock held across durable commits.

    Never remove, rename, copy or replace either database while in use.
    """

    def __init__(self, path, *, timeout=30.0):
        """Configure the journal path and SQLite lock timeout."""
        self.path = Path(path).absolute()
        self.lock_path = Path(str(self.path) + ".lock")
        self.timeout = timeout

    def _connect(self, path, deadline=None, *, create=True):
        # Create private files without changing the process-wide umask.
        if create:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
            os.close(fd)
        timeout = self.timeout
        if deadline is not None:
            # SQLite truncates this to milliseconds. Round the remaining time until the deadline
            # up so a deadline-limited lock timeout is not reported early.
            remaining = max(0.0, deadline - monotonic())
            if remaining < timeout:
                timeout = (ceil(remaining * 1000) + 0.5) / 1000
        # mode=rw avoids silently creating an empty database on recovery.
        connection = sqlite3.connect(
            path.as_uri() + "?mode=rw", uri=True, timeout=timeout, isolation_level=None,
        )
        try:
            connection.execute("PRAGMA journal_mode=DELETE")
            connection.execute("PRAGMA synchronous=EXTRA")
            return connection
        except BaseException:
            connection.close()
            raise

    @contextmanager
    def _locked_existing(self, run_id, round_id, deadline):
        if not self.path.is_file() or not self.lock_path.is_file():
            raise JournalError("journal not found")
        lock = db = None
        try:
            try:
                lock = self._connect(self.lock_path, deadline, create=False)
                lock.execute("BEGIN EXCLUSIVE")
                db = self._connect(self.path, deadline, create=False)
                row = self._select_existing(db, run_id, round_id)
            except (sqlite3.Error, OSError) as exc:
                raise JournalPersistenceError("could not read the submission journal") from exc
            yield db, row
        finally:
            if db is not None:
                db.close()
            if lock is not None:
                lock.close()

    @staticmethod
    def _select_existing(db, run_id, round_id):
        columns = {row[1] for row in db.execute("PRAGMA table_info(submissions)")}
        if not columns:
            raise JournalError("submission not found")
        # Legacy rows can still be used for binding-checked ID lookup.
        query = _SELECT if _ARTIFACT_COLUMNS.keys() <= columns else (
            "SELECT qubo, circuit, device, shots, job_id, NULL, NULL, NULL, NULL"
            " FROM submissions WHERE run_id = ? AND round_id = ?"
        )
        row = db.execute(query, (run_id, round_id)).fetchone()
        if row is None:
            raise JournalError("submission not found")
        return row

    def _recover_row(self, run_id, round_id, deadline):
        with self._locked_existing(run_id, round_id, deadline) as (_, row):
            return row

    def recover_job_id(self, binding, *, deadline=None):
        """Read an existing binding without ever creating an intent."""
        if not isinstance(binding, SubmissionBinding):
            raise TypeError("binding must be a SubmissionBinding")
        row = self._recover_row(binding.run_id, binding.round_id, deadline)
        self._check_binding(row, binding)
        return _job_id(row[4], binding)

    def recover_submission(self, run_id, round_id, *, deadline=None):
        """Load and verify the job ID and artifact bytes by run and round."""
        round_id = str(round_id)
        row = self._recover_row(run_id, round_id, deadline)
        binding = self._stored_binding(run_id, round_id, row)
        job_id = _job_id(row[4], binding)
        self._check_artifacts(row, binding, job_id=job_id)
        return StoredSubmission(binding, job_id, *row[5:8])

    def variational_run(self, run_id, round_id, *, reserve=False, deadline=None):
        """Reserve a variational round once, or inspect it without creating files.

        Reserving again is forbidden: recovering jobs must never restart COBYLA.
        Individual submissions use explicit round-scoped evaluation identities.
        """
        if not reserve and (not self.path.exists() or not self.lock_path.exists()):
            return False
        lock = db = None
        try:
            lock = self._connect(self.lock_path, deadline, create=reserve)
            lock.execute("BEGIN EXCLUSIVE")
            db = self._connect(self.path, deadline, create=reserve)
            if reserve:
                db.execute("BEGIN IMMEDIATE")
                db.execute(_CREATE)
                db.execute("CREATE TABLE IF NOT EXISTS variational_runs "
                           "(run_id TEXT NOT NULL, round_id TEXT NOT NULL, PRIMARY KEY(run_id, round_id))")
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='variational_runs'").fetchone()
            found = bool(exists and db.execute(
                "SELECT 1 FROM variational_runs WHERE run_id=? AND round_id=?", (run_id, str(round_id)),
            ).fetchone())
            if reserve:
                legacy = db.execute("SELECT 1 FROM submissions WHERE run_id=? AND round_id=?",
                                    (run_id, str(round_id))).fetchone()
                if found or legacy:
                    raise JournalError("Round already started; recover existing jobs, do not restart COBYLA.")
                db.execute("INSERT INTO variational_runs VALUES (?, ?)", (run_id, str(round_id)))
                db.commit()
            return found
        except (sqlite3.Error, OSError) as exc:
            raise JournalPersistenceError("could not access variational round state") from exc
        finally:
            if db is not None:
                db.close()
            if lock is not None:
                lock.close()

    def reconcile(self, run_id, round_id, job_id, *, verify, validate=None, deadline=None):
        """Adopt an explicit ID only after read-only verification under the submission lock.

        The verifier receives (device, job_id, correlation_id); it must raise on
        failure or return False to reject the ID. No intent is ever created or
        cleared here. A repeated request for the committed ID is idempotent.
        """
        if not isinstance(job_id, str) or not job_id or job_id != job_id.strip():
            raise ValueError("job_id must be a nonempty, trimmed string")
        if not callable(verify):
            raise TypeError("verify must be callable")
        round_id = str(round_id)
        with self._locked_existing(run_id, round_id, deadline) as (db, row):
            binding = self._stored_binding(run_id, round_id, row)
            if row[4] is not None and row[4] != job_id:
                raise BindingMismatch("submission is already bound to a different job ID")
            self._check_artifacts(row, binding, job_id=row[4])
            stored = StoredSubmission(binding, job_id, *row[5:8])
            if validate is not None:
                validate(stored)
            if row[4] is None:
                if verify(binding.device, job_id, binding.correlation_id) is False:
                    raise BindingMismatch("provider did not verify the job ID for this submission")
                decision = Submission(db, binding, None)
                decision.record_job_id(job_id)
            return stored

    @staticmethod
    def _stored_binding(run_id, round_id, row):
        try:
            return SubmissionBinding(run_id, round_id, *row[:4], metadata=row[8])
        except ValueError as exc:
            raise JournalPersistenceError("stored submission binding is invalid", job_id=row[4]) from exc

    @staticmethod
    def _check_binding(row, binding):
        if (*row[:4], row[8]) != (
            binding.qubo, binding.circuit, binding.device, binding.shots, binding.metadata,
        ):
            raise BindingMismatch("run and round have a different binding")

    @staticmethod
    def _check_artifacts(row, binding, *, job_id):
        try:
            hashes = _artifact_hashes(*row[5:8])
        except (TypeError, ValueError):
            hashes = None
        if hashes != (binding.qubo, binding.circuit, binding.metadata):
            raise JournalPersistenceError(
                "stored submission artifacts are missing or do not match their binding",
                job_id=job_id, correlation_id=binding.correlation_id,
            )

    @contextmanager
    def submission(self, binding, *, qubo=None, circuit=None, metadata=None, deadline=None):
        """Persist intent under lock; yield a new or previously identified job.

        Existing unidentified intents raise UncertainSubmission. Exceptions or
        process death after intent creation leave that intent in place.
        """
        if not isinstance(binding, SubmissionBinding):
            raise TypeError("binding must be a SubmissionBinding")
        if (
            (binding.metadata is not None or any(v is not None for v in (qubo, circuit, metadata)))
            and _artifact_hashes(qubo, circuit, metadata) != (binding.qubo, binding.circuit, binding.metadata)
        ):
            raise BindingMismatch("provided artifacts do not match their binding")
        lock = db = decision = None
        try:
            lock = self._connect(self.lock_path, deadline)
            lock.execute("BEGIN EXCLUSIVE")
            db = self._connect(self.path, deadline)
            db.execute("BEGIN IMMEDIATE")
            db.execute(_CREATE)
            columns = {row[1] for row in db.execute("PRAGMA table_info(submissions)")}
            for name, sql_type in _ARTIFACT_COLUMNS.items():
                if name not in columns:
                    db.execute(f"ALTER TABLE submissions ADD COLUMN {name} {sql_type}")
            row = db.execute(_SELECT, (binding.run_id, binding.round_id)).fetchone()
            if row is not None:
                self._check_binding(row, binding)
                job_id = _job_id(row[4], binding)
                if binding.metadata is not None:
                    self._check_artifacts(row, binding, job_id=job_id)
            else:
                db.execute(
                    """INSERT INTO submissions (run_id, round_id, qubo, circuit, device, shots,
                       qubo_bytes, circuit_bytes, metadata_bytes, metadata_hash)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (binding.run_id, binding.round_id, binding.qubo, binding.circuit, binding.device,
                     binding.shots, qubo, circuit, metadata, binding.metadata),
                )
                job_id = None
            db.commit()
            decision = Submission(db, binding, job_id)
            yield decision
        except (sqlite3.Error, OSError) as exc:
            if decision is not None:
                raise  # the context body may raise unrelated errors
            raise JournalPersistenceError(
                "could not durably establish the submission intent",
                correlation_id=binding.correlation_id,
            ) from exc
        finally:
            if decision is not None:
                decision._active = False
            if db is not None:
                db.close()
            if lock is not None:
                lock.close()
