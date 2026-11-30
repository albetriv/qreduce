"""Translate the pinned IBM Runtime API into the QPU coordinator protocol."""

from functools import wraps
from io import BytesIO
from time import monotonic

from qreduce.cloud_tls import cloud_ca_environment
from qreduce.solving.mwis.ibm_credentials import resolve_ibm_credentials
from qreduce.solving.mwis.ibm_qpu_offline import DeadlineBeforeSubmission


class DeviceMismatch(ValueError):
    """The selected device or retrieved job does not match the submission."""


class RemoteJobFailure(RuntimeError):
    """A terminal provider state, without provider exception text."""

    def __init__(self, state: str):
        """Record the normalized terminal state."""
        self.state = state
        super().__init__(state)


def _with_ibm_ca(operation):
    """Keep Requests trust configured for the complete IBM SDK operation."""
    @wraps(operation)
    def wrapped(*args, **kwargs):
        with cloud_ca_environment("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
            return operation(*args, **kwargs)

    return wrapped


def _guard_submission(session, deadline):
    # Runtime 0.43.1 retries some POST responses and sets a 900-second timeout.
    # This session belongs to this client only; prevent transport replays too.
    from requests.adapters import HTTPAdapter

    for prefix in ("https://", "http://"):
        session.adapters[prefix].close()
        session.mount(prefix, HTTPAdapter(max_retries=0))
    post = session.post

    def send_once(*args, **kwargs):
        if deadline is not None:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise DeadlineBeforeSubmission(
                    "IBM submission deadline expired before sending."
                )
            kwargs["timeout"] = remaining
        return post(*args, **kwargs, allow_redirects=False)

    session.post = send_once
    return post


class IBMRuntimeClient:
    """Submit one QPY circuit in job mode and recover by verified tag and device."""

    def __init__(self):
        """Defer service initialization until a verified operation needs it."""
        self._service = None
        self.backend = None

    @property
    @_with_ibm_ca
    def service(self):
        """Initialize the Runtime SDK on first use."""
        if self._service is None:
            from qiskit_ibm_runtime import QiskitRuntimeService

            credentials = resolve_ibm_credentials()
            self._service = QiskitRuntimeService(
                channel="ibm_quantum_platform",
                token=credentials.token,
                instance=credentials.instance,
            )
        return self._service

    @_with_ibm_ca
    def prepare(self, device, logical_circuit, shots):
        """Resolve a real device and compile the measured circuit for its target."""
        from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager

        backend = self.service.backend(device)
        config = backend.configuration()
        max_shots = getattr(config, "max_shots", None)
        if (
            backend.name != device
            or config.simulator
            or not backend.status().operational
            or backend.num_qubits < logical_circuit.num_qubits
            or (max_shots is not None and shots > max_shots)
        ):
            raise DeviceMismatch("Incompatible IBM device or shot count.")
        self.backend = backend
        return generate_preset_pass_manager(
            backend=backend,
            optimization_level=1,
            seed_transpiler=17,
        ).run(logical_circuit)

    @_with_ibm_ca
    def submit(self, device, circuit, shots, *, deadline, correlation_id):
        """Send the exact persisted circuit once; never retry at application level."""
        from qiskit import qpy
        from qiskit_ibm_runtime import SamplerV2

        if self.backend is None or self.backend.name != device:
            raise DeviceMismatch("IBM device was not prepared.")
        (prepared,) = qpy.load(BytesIO(circuit))
        sampler = SamplerV2(
            mode=self.backend, options={"environment": {"job_tags": [correlation_id]}}
        )
        if deadline is not None and monotonic() >= deadline:
            raise DeadlineBeforeSubmission(
                "IBM submission deadline expired before sending."
            )
        session = self.service._active_api_client._session
        post = _guard_submission(session, deadline)
        try:
            return sampler.run([prepared], shots=shots).job_id()
        finally:
            session.post = post

    @_with_ibm_ca
    def recover(self, device, job_id, timeout, *, correlation_id):
        """Read a job and verify its provenance before extracting counts."""
        from qiskit_ibm_runtime.exceptions import (
            RuntimeInvalidStateError,
            RuntimeJobFailureError,
            RuntimeJobMaxTimeoutError,
            RuntimeJobTimeoutError,
        )

        deadline = None if timeout is None else monotonic() + timeout

        def remaining():
            if deadline is None:
                return None
            value = deadline - monotonic()
            if value <= 0:
                raise TimeoutError("IBM wait budget expired.")
            return value

        try:
            job = self._verified_job(device, job_id, remaining, correlation_id)
            output = job.result(timeout=remaining())
        except RuntimeJobTimeoutError:
            raise TimeoutError(
                "IBM local wait expired; job was not cancelled."
            ) from None
        except RuntimeJobMaxTimeoutError:
            raise RemoteJobFailure("remote_time_limit") from None
        except RuntimeInvalidStateError:
            raise RemoteJobFailure("cancelled") from None
        except RuntimeJobFailureError:
            raise RemoteJobFailure("remote_failed") from None
        try:
            (publication,) = output
            return publication.data.c.get_counts()
        except (TypeError, ValueError, AttributeError):
            raise ValueError("Unexpected IBM measurement payload.") from None

    @_with_ibm_ca
    def verify(self, device, job_id, timeout, *, correlation_id):
        """Verify a reconciliation candidate without requesting results or submitting."""
        deadline = None if timeout is None else monotonic() + timeout

        def remaining():
            value = None if deadline is None else deadline - monotonic()
            if value is not None and value <= 0:
                raise TimeoutError("IBM reconciliation wait expired.")
            return value

        self._verified_job(device, job_id, remaining, correlation_id)
        remaining()
        return True

    def _verified_job(self, device, job_id, remaining, correlation_id):
        remaining()
        job = self.service.job(job_id)
        if (
            job.job_id() != job_id
            or job.primitive_id != "sampler"
            or correlation_id not in (job.tags or ())
        ):
            raise DeviceMismatch("IBM job identity or correlation tag mismatch.")
        backend = job.backend(timeout=remaining())
        if backend is None or backend.name != device:
            raise DeviceMismatch("IBM job device mismatch.")
        return job
