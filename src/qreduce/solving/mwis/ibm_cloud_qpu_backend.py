"""Compile, submit and recover auditable MWIS jobs on IBM Quantum Runtime."""

import json
from importlib.util import find_spec
from io import BytesIO
from time import monotonic
from types import SimpleNamespace

from qreduce.artifacts.metadata import canonical_json_bytes
from qreduce.capabilities import RuntimeCapabilities
from qreduce.mwis.graph import CanonicalMWISProblem, ReductionGraph
from qreduce.mwis.ising import qubo_to_ising
from qreduce.mwis.qubo import CanonicalQubo
from qreduce.solving.mwis.compilation import validate_compilation_request
from qreduce.solving.mwis.contracts import (
    CompiledMISJob,
    MISBackendResult,
    MISCompilationResult,
    MISCompletionStatus,
)
from qreduce.solving.mwis.ibm_counts import decode_counts
from qreduce.solving.mwis.ibm_credentials import IBMCredentialsError
from qreduce.solving.mwis.ibm_local_backend import (
    BETA,
    GAMMA,
    _qubo_scale,
    build_qaoa_circuit,
)
from qreduce.solving.mwis.ibm_qpu_journal import (
    JournalError,
    JournalPersistenceError,
    QPUJournal,
    UncertainSubmission,
)
from qreduce.solving.mwis.ibm_qpu_offline import (
    DeadlineBeforeSubmission,
    OfflineQPUCore,
    WaitTimeout,
)
from qreduce.solving.mwis.ibm_qpu_runtime import (
    DeviceMismatch,
    IBMRuntimeClient,
    RemoteJobFailure,
)
from qreduce.solving.mwis.normalization import normalize_backend_result
from qreduce.status import BackendFamily, ExecutionMode, ProblemForm, TerminalReason

DEFAULT_SHOTS = 1024
MAX_SHOTS = 100_000


def _decode_counts(counts, job, request):
    return decode_counts(counts, job, "cloud_qpu", request.execution_parameters)


def _measurement_map(circuit, width):
    if (
        len(circuit.cregs) != 1
        or circuit.cregs[0].name != "c"
        or circuit.num_clbits != width
    ):
        raise ValueError("IBM circuit must have one canonical measurement register.")
    mapping = {}
    for instruction in circuit.data:
        if instruction.operation.name == "measure":
            bit = circuit.find_bit(instruction.clbits[0]).index
            if bit in mapping:
                raise ValueError("Duplicate IBM measurement bit.")
            mapping[bit] = circuit.find_bit(instruction.qubits[0]).index
    if set(mapping) != set(range(width)) or len(set(mapping.values())) != width:
        raise ValueError("Incomplete IBM measurement map.")
    return [mapping[i] for i in range(width)]


def _load_submission(stored):
    from qiskit import qpy

    document = json.loads(stored.metadata)
    graph = document["graph"]
    qubo = json.loads(stored.qubo)
    (circuit,) = qpy.load(BytesIO(stored.circuit))
    if (
        document["version"] != 1
        or graph["node_ids"] != qubo["node_order"]
        or _measurement_map(circuit, len(qubo["node_order"]))
        != document["measurement_qubits"]
    ):
        raise ValueError(
            "IBM artifacts do not match the persisted measurement contract."
        )
    reduction_graph = ReductionGraph(
        tuple(graph["node_ids"]),
        graph["node_weights"],
        tuple(map(tuple, graph["edges"])),
        {tuple(item["edge"]): item["reason"] for item in graph["edge_reasons"]},
        graph["graph_policy_id"],
        graph["graph_policy_version"],
    )
    canonical_qubo = CanonicalQubo(
        tuple(qubo["node_order"]),
        qubo["linear"],
        {tuple(item["edge"]): item["coefficient"] for item in qubo["quadratic"]},
        qubo["offset"],
        qubo["lambda_edge"],
        qubo["proof_condition_satisfied"],
    )
    return document, CanonicalMWISProblem(
        reduction_graph, canonical_qubo, qubo_to_ising(canonical_qubo)
    )


def _samples(counts, job, params):
    samples = decode_counts(counts, job, "cloud_qpu", params)
    if sum(sample.occurrence_count for sample in samples) != params["shots"]:
        raise ValueError("IBM measurement count differs from the bound shot count.")
    return samples


class IBMCloudQPUMISBackend:
    """Execute one explicitly selected QPU through a mandatory durable journal."""

    provider_id = "ibm"
    backend_id = "cloud_qpu"

    def __init__(self, journal_path=None, client_factory=None):
        """Configure the journal path and optional provider-client injection."""
        self.journal_path = journal_path
        self.client_factory = client_factory

    def capabilities(self):
        """Report availability without initializing the provider or accessing files."""
        sdk = find_spec("qiskit") is not None and (
            self.client_factory is not None
            or find_spec("qiskit_ibm_runtime") is not None
        )
        reason = (
            TerminalReason.MIS_SDK_DEPENDENCY_UNAVAILABLE
            if not sdk
            else TerminalReason.MIS_BACKEND_UNAVAILABLE
            if self.journal_path is None
            else None
        )
        return RuntimeCapabilities(
            provider_id=self.provider_id,
            backend_id=self.backend_id,
            backend_family=BackendFamily.GATE_BASED,
            execution_mode=ExecutionMode.REMOTE,
            runtime_available=reason is None,
            supported_problem_forms=frozenset({ProblemForm.QUBO}),
            supports_random_seed=False,
            supports_solution_count=True,
            supports_execution_time_limit=True,
            supports_compilation_time_limit=False,
            supports_async_execution=False,
            supports_cancellation=False,
            supports_remote_qpu=True,
            requires_transpilation=True,
            required_sdk="qiskit-ibm-runtime",
            required_credentials=True,
            supported_parameter_names=frozenset({"shots"}),
            runtime_terminal_reason=reason,
            diagnostic_message=(
                "Install IBM Runtime with: poetry install --with experiments"
                if not sdk
                else "IBM QPU requires a durable journal path."
                if reason
                else None
            ),
        )

    def compile(self, problem, request):
        """Compile the provider-neutral job; device routing is execution preflight."""
        started = monotonic()
        capabilities = self.capabilities()
        validation = validate_compilation_request(problem, request, capabilities)
        reason = validation.terminal_reason if not validation.is_valid else None
        message = "; ".join(issue.message for issue in validation.issues) or None
        if reason is None and (
            not request.requested_device_id
            or request.requested_device_id != request.requested_device_id.strip()
            or not problem.graph.node_ids
        ):
            reason = TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH
            message = "A nonempty problem and explicit QPU device are required."
        params = (
            {}
            if reason
            else {
                "gamma": GAMMA,
                "beta": BETA,
                "depth": 1,
                "qubo_scale": _qubo_scale(problem.qubo),
            }
        )
        job = (
            None
            if reason
            else CompiledMISJob(
                compiled_job_id=f"{request.run_id}:round:{request.round_index}:ibm-cloud-qpu",
                run_id=request.run_id,
                round_index=request.round_index,
                node_order=request.node_order,
                problem_form=ProblemForm.QUBO,
                compiled_problem=problem,
                requested_provider_id=request.requested_provider_id,
                requested_backend_id=request.requested_backend_id,
                effective_provider_id=self.provider_id,
                effective_backend_id=self.backend_id,
                backend_family=BackendFamily.GATE_BASED,
                execution_mode=ExecutionMode.REMOTE,
                effective_device_id=request.requested_device_id,
                runtime_seconds=monotonic() - started,
                effective_compilation_parameters=params,
                capabilities_snapshot=capabilities,
            )
        )
        return MISCompilationResult(
            compiled_job=job,
            requested_provider_id=request.requested_provider_id,
            requested_backend_id=request.requested_backend_id,
            effective_provider_id=self.provider_id if job else None,
            effective_backend_id=self.backend_id if job else None,
            runtime_seconds=monotonic() - started,
            completion_status=MISCompletionStatus.COMPLETED
            if job
            else MISCompletionStatus.FAILED,
            terminal_reason=reason,
            diagnostic_message=message,
            effective_compilation_parameters=params,
        )

    def _core(self):
        if self.journal_path is None:
            raise JournalError("IBM QPU requires a durable journal path.")
        return OfflineQPUCore(
            QPUJournal(self.journal_path), (self.client_factory or IBMRuntimeClient)()
        )

    def _result(
        self,
        job,
        started,
        params,
        *,
        samples=(),
        reason=None,
        message=None,
        timed_out=False,
    ):
        return MISBackendResult(
            samples=samples,
            requested_provider_id=job.requested_provider_id,
            requested_backend_id=job.requested_backend_id,
            effective_provider_id=self.provider_id,
            effective_backend_id=self.backend_id,
            backend_family=BackendFamily.GATE_BASED,
            execution_mode=ExecutionMode.REMOTE,
            capabilities_snapshot=self.capabilities(),
            runtime_seconds=monotonic() - started,
            effective_device_id=job.effective_device_id,
            effective_execution_parameters=params,
            completion_status=(
                MISCompletionStatus.TIME_LIMITED
                if timed_out
                else MISCompletionStatus.FAILED
                if reason
                else MISCompletionStatus.COMPLETED
            ),
            terminal_reason=reason,
            diagnostic_message=message,
        )

    def solve(self, compiled_job, request):
        """Submit against a persistent binding and wait within the remaining local budget."""
        started = monotonic()
        seconds = request.residual_time_budget_seconds
        deadline = started + seconds if seconds else None
        shots = request.execution_parameters.get("shots", DEFAULT_SHOTS)
        params = {"shots": shots}
        phase = "preflight"
        job = compiled_job

        def fail(reason, message, *, timed_out=False):
            return self._result(
                job,
                started,
                params,
                reason=reason,
                message=message,
                timed_out=timed_out,
            )

        if (
            request.compiled_job_id != job.compiled_job_id
            or request.run_id != job.run_id
            or request.round_index != job.round_index
            or request.node_order != job.node_order
            or job.effective_provider_id != self.provider_id
            or job.effective_backend_id != self.backend_id
            or not job.effective_device_id
            or request.random_seed is not None
            or set(request.execution_parameters) - {"shots"}
            or type(shots) is not int
            or not 1 <= shots <= MAX_SHOTS
        ):
            return fail(
                TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH,
                "Invalid IBM QPU execution request.",
            )
        capabilities = self.capabilities()
        if not capabilities.runtime_available:
            return fail(
                capabilities.runtime_terminal_reason, capabilities.diagnostic_message
            )
        try:
            from qiskit import qpy

            core = self._core()
            problem = job.compiled_problem
            logical, gamma, beta = build_qaoa_circuit(problem.qubo)
            circuit = core.client.prepare(
                job.effective_device_id,
                logical.assign_parameters({gamma: GAMMA, beta: BETA}),
                shots,
            )
            mapping = _measurement_map(circuit, len(job.node_order))
            if (
                circuit.layout is not None
                and circuit.layout.final_index_layout() != mapping
            ):
                raise DeviceMismatch(
                    "IBM transpilation changed the canonical measurement order."
                )
            stream = BytesIO()
            qpy.dump(circuit, stream)
            params.update(
                circuit_depth=circuit.depth(),
                physical_qubits=circuit.num_qubits,
                measurement_qubits=mapping,
            )
            metadata = canonical_json_bytes(
                {
                    "version": 1,
                    "graph": problem.graph.to_dict(),
                    "measurement_qubits": mapping,
                    "compiled_job_id": job.compiled_job_id,
                    "compilation": job.effective_compilation_parameters,
                }
            )
            phase = "submission"
            params["job_id"] = core.submit(
                run_id=job.run_id,
                round_id=job.round_index,
                qubo=canonical_json_bytes(problem.qubo.to_dict()),
                circuit=stream.getvalue(),
                device=job.effective_device_id,
                shots=shots,
                metadata=metadata,
                deadline=deadline,
            )
            phase = "recovery"
            stored, counts = core.recover_with_artifacts(
                run_id=job.run_id,
                round_id=job.round_index,
                deadline=deadline,
                validate=_load_submission,
            )
            params.update(
                correlation_id=stored.correlation_id, submission_state="completed"
            )
            phase = "decode"
            return self._result(
                job, started, params, samples=_samples(counts, job, params)
            )
        except DeadlineBeforeSubmission:
            params.update(submission_state="not_submitted")
            return fail(
                TerminalReason.MIS_EXECUTION_TIME_BUDGET_EXHAUSTED,
                "IBM deadline expired before sending.",
                timed_out=True,
            )
        except WaitTimeout as error:
            params.update(job_id=error.job_id, submission_state="local_wait_expired")
            return fail(
                TerminalReason.MIS_EXECUTION_TIME_BUDGET_EXHAUSTED,
                "IBM local wait expired; the job was not cancelled.",
                timed_out=True,
            )
        except (UncertainSubmission, JournalPersistenceError) as error:
            params.update(
                correlation_id=error.correlation_id,
                submission_state="submission_uncertain",
            )
            if getattr(error, "job_id", None):
                params["job_id"] = error.job_id
            return fail(
                TerminalReason.MIS_REMOTE_SUBMISSION_FAILED,
                "IBM submission requires reconciliation; do not resubmit.",
            )
        except RemoteJobFailure as error:
            params.update(submission_state=error.state)
            return fail(
                TerminalReason.MIS_EXECUTION_FAILED, f"IBM job ended: {error.state}."
            )
        except IBMCredentialsError:
            return fail(
                TerminalReason.MIS_CREDENTIALS_UNAVAILABLE,
                "IBM credentials unavailable.",
            )
        except ImportError:
            return fail(
                TerminalReason.MIS_SDK_DEPENDENCY_UNAVAILABLE,
                "IBM Runtime SDK unavailable.",
            )
        except (DeviceMismatch, JournalError):
            return fail(
                TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH,
                f"IBM {phase} binding or device rejected.",
            )
        except Exception:  # noqa: BLE001 - Provider errors must not leak account details.
            reason = {
                "preflight": TerminalReason.MIS_TRANSPILATION_FAILED,
                "decode": TerminalReason.MIS_RESULT_NORMALIZATION_FAILED,
            }.get(phase, TerminalReason.MIS_EXECUTION_FAILED)
            return fail(
                reason, f"IBM operation failed during {phase}; no retry attempted."
            )

    def reconcile(self, run_id, round_index, job_id, timeout=None):
        """Bind a positively verified remote job to an uncertain local intent."""
        stored = self._core().reconcile(
            run_id=run_id,
            round_id=round_index,
            job_id=job_id,
            timeout=timeout,
            validate=_load_submission,
        )
        return {
            "run_id": run_id,
            "round_index": round_index,
            "job_id": stored.job_id,
            "device": stored.binding.device,
            "correlation_id": stored.correlation_id,
        }

    def recover(self, run_id, round_index, timeout=None):
        """Recover from durable artifacts only and return canonically scored samples."""
        started = monotonic()
        loaded = None

        def validate(stored):
            nonlocal loaded
            try:
                loaded = _load_submission(stored)
            except (ValueError, TypeError, KeyError) as error:
                raise JournalError("Invalid IBM recovery artifacts.") from error

        stored, counts = self._core().recover_with_artifacts(
            run_id=run_id,
            round_id=round_index,
            timeout=timeout,
            validate=validate,
        )
        document, problem = loaded
        job = SimpleNamespace(
            compiled_job_id=document["compiled_job_id"],
            node_order=problem.graph.node_ids,
            effective_compilation_parameters=document["compilation"],
            requested_provider_id=self.provider_id,
            requested_backend_id=self.backend_id,
            effective_device_id=stored.binding.device,
        )
        params = {
            "shots": stored.binding.shots,
            "job_id": stored.job_id,
            "correlation_id": stored.correlation_id,
            "submission_state": "completed",
        }
        execution = self._result(
            job, started, params, samples=_samples(counts, job, params)
        )
        normalized = normalize_backend_result(problem, execution)
        if normalized.terminal_reason:
            raise JournalError("IBM recovery result failed canonical normalization.")
        return {
            "run_id": run_id,
            "round_index": round_index,
            "job_id": stored.job_id,
            "device": stored.binding.device,
            "node_order": list(job.node_order),
            "shots": stored.binding.shots,
            "samples": [sample.to_dict() for sample in normalized.samples],
        }
