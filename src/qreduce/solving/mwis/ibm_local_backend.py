"""Offline QAOA sampling of the canonical MWIS QUBO with Qiskit Aer."""

from importlib import import_module
from time import perf_counter

from qreduce.capabilities import RuntimeCapabilities
from qreduce.solving.mwis.compilation import validate_compilation_request
from qreduce.solving.mwis.contracts import (
    CompiledMISJob,
    MISBackendRequest,
    MISBackendResult,
    MISCompilationRequest,
    MISCompilationResult,
    MISCompletionStatus,
)
from qreduce.solving.mwis.ibm_counts import decode_counts
from qreduce.status import BackendFamily, ExecutionMode, ProblemForm, TerminalReason

MAX_VARIABLES = 20
MAX_SHOTS = 100_000
GAMMA = 0.8
BETA = 0.4


def _qubo_scale(qubo):
    return max([abs(v) for v in (*qubo.linear.values(), *qubo.quadratic.values())] or [1.0]) or 1.0


def build_qaoa_circuit(qubo):
    """Build a reusable one-layer circuit from canonical binary QUBO terms.

    Qubit i represents delta_i. Qiskit count strings list the highest bit first.
    The QUBO offset is a global phase and does not affect probabilities.
    """
    from qiskit import QuantumCircuit
    from qiskit.circuit import Parameter

    n = len(qubo.node_order)
    circuit = QuantumCircuit(n, n)
    gamma, beta = Parameter("gamma"), Parameter("beta")
    indices = {node: i for i, node in enumerate(qubo.node_order)}
    scale = _qubo_scale(qubo)
    for i in range(n):
        circuit.h(i)
    for node, coefficient in qubo.linear.items():
        circuit.p(-gamma * coefficient / scale, indices[node])
    for (left, right), coefficient in qubo.quadratic.items():
        circuit.cp(-gamma * coefficient / scale, indices[left], indices[right])
    for i in range(n):
        circuit.rx(2 * beta, i)
    circuit.measure(range(n), range(n))
    return circuit, gamma, beta


class IBMLocalSimulatorMISBackend:
    """Execute fixed-parameter QAOA locally, without credentials or network access."""

    provider_id = "ibm"
    backend_id = "local_simulator"

    def capabilities(self):
        """Report availability of the optional Aer runtime."""
        try:
            import_module("qiskit")
            import_module("qiskit_aer")
            available = True
        except ImportError:
            available = False
        return RuntimeCapabilities(
            provider_id=self.provider_id,
            backend_id=self.backend_id,
            backend_family=BackendFamily.GATE_BASED,
            execution_mode=ExecutionMode.LOCAL,
            runtime_available=available,
            supported_problem_forms=frozenset({ProblemForm.QUBO}),
            supports_random_seed=True,
            supports_solution_count=True,
            supports_execution_time_limit=False,
            supports_compilation_time_limit=False,
            supports_async_execution=False,
            supports_cancellation=False,
            supports_local_simulator=True,
            maximum_variables=MAX_VARIABLES,
            supported_parameter_names=frozenset({"shots"}),
            required_sdk="qiskit and qiskit-aer",
            runtime_terminal_reason=None
            if available
            else TerminalReason.MIS_SDK_DEPENDENCY_UNAVAILABLE,
            diagnostic_message=None
            if available
            else "Install Qiskit Aer with: poetry install --with experiments",
        )

    def compile(self, problem, request: MISCompilationRequest) -> MISCompilationResult:
        """Validate and prepare a canonical QUBO job."""
        started = perf_counter()
        capabilities = self.capabilities()
        validation = validate_compilation_request(problem, request, capabilities)
        reason = validation.terminal_reason if not validation.is_valid else None
        message = (
            "; ".join(issue.message for issue in validation.issues) if reason else None
        )
        if reason is None and not problem.graph.node_ids:
            reason, message = (
                TerminalReason.MIS_COMPILATION_FAILED,
                "Aer requires at least one variable.",
            )
        job = None
        if reason is None:
            params = {"gamma": GAMMA, "beta": BETA, "depth": 1, "qubo_scale": _qubo_scale(problem.qubo)}
            job = CompiledMISJob(
                compiled_job_id=f"{request.run_id}:round:{request.round_index}:ibm-local-simulator",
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
                execution_mode=ExecutionMode.LOCAL,
                effective_device_id=None,
                runtime_seconds=perf_counter() - started,
                effective_compilation_parameters=params,
                capabilities_snapshot=capabilities,
            )
        return MISCompilationResult(
            compiled_job=job,
            requested_provider_id=request.requested_provider_id,
            requested_backend_id=request.requested_backend_id,
            effective_provider_id=self.provider_id if job else None,
            effective_backend_id=self.backend_id if job else None,
            runtime_seconds=perf_counter() - started,
            completion_status=MISCompletionStatus.COMPLETED
            if job
            else MISCompletionStatus.FAILED,
            terminal_reason=reason,
            diagnostic_message=message,
            effective_compilation_parameters=job.effective_compilation_parameters
            if job
            else {},
        )

    def solve(
        self, compiled_job: CompiledMISJob, request: MISBackendRequest
    ) -> MISBackendResult:
        """Sample locally and return unscored canonical-order bit vectors."""
        started = perf_counter()
        reason, message, samples = None, None, ()
        params = dict(request.execution_parameters)
        shots = params.get("shots", request.requested_solution_count)
        params["shots"] = shots
        params["seed_simulator"] = request.random_seed
        if (
            request.compiled_job_id != compiled_job.compiled_job_id
            or request.run_id != compiled_job.run_id
            or request.round_index != compiled_job.round_index
        ):
            reason = TerminalReason.MIS_EXECUTION_FAILED
        elif request.node_order != compiled_job.node_order:
            reason = TerminalReason.MIS_RESULT_NORMALIZATION_FAILED
        elif (
            compiled_job.effective_provider_id != self.provider_id
            or compiled_job.effective_backend_id != self.backend_id
            or set(request.execution_parameters) - {"shots"}
        ):
            reason = TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH
        elif isinstance(shots, bool) or not isinstance(shots, int) or not 1 <= shots <= MAX_SHOTS:
            reason, message = (
                TerminalReason.INVALID_CONFIGURATION,
                f"shots must be an integer between 1 and {MAX_SHOTS}.",
            )
        elif request.random_seed is not None and (
            isinstance(request.random_seed, bool)
            or not isinstance(request.random_seed, int)
            or not 0 <= request.random_seed <= 2**32 - 1
        ):
            reason, message = (
                TerminalReason.INVALID_CONFIGURATION,
                "random_seed must be an integer between 0 and 4294967295, or None.",
            )
        else:
            try:
                from qiskit_aer import AerSimulator

                circuit, gamma, beta = build_qaoa_circuit(
                    compiled_job.compiled_problem.qubo
                )
                circuit = circuit.assign_parameters({gamma: GAMMA, beta: BETA})
                counts = (
                    AerSimulator()
                    .run(circuit, shots=shots, seed_simulator=request.random_seed)
                    .result()
                    .get_counts()
                )
                samples = decode_counts(counts, compiled_job, self.backend_id, params)
            except ImportError:
                reason, message = (
                    TerminalReason.MIS_SDK_DEPENDENCY_UNAVAILABLE,
                    "Qiskit Aer is unavailable.",
                )
            except Exception as error:  # noqa: BLE001 - Normalize optional SDK failures.
                reason, message = (
                    TerminalReason.MIS_EXECUTION_FAILED,
                    f"Aer execution failed: {error}",
                )
        return MISBackendResult(
            samples=samples,
            requested_provider_id=compiled_job.requested_provider_id,
            requested_backend_id=compiled_job.requested_backend_id,
            effective_provider_id=self.provider_id,
            effective_backend_id=self.backend_id,
            backend_family=BackendFamily.GATE_BASED,
            execution_mode=ExecutionMode.LOCAL,
            capabilities_snapshot=self.capabilities(),
            runtime_seconds=perf_counter() - started,
            effective_execution_parameters=params,
            completion_status=MISCompletionStatus.FAILED
            if reason
            else MISCompletionStatus.COMPLETED,
            terminal_reason=reason,
            diagnostic_message=message,
        )
