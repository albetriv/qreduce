"""Offline QAOA sampling of the canonical MWIS QUBO with Qiskit Aer."""

import logging
from importlib import import_module
from time import perf_counter

from qreduce.config import DEFAULT_MIS_SHOTS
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
DEFAULT_QAOA_REPS = 2
DEFAULT_QAOA_MAXITER = 100
logger = logging.getLogger(__name__)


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


def _optimize_qaoa(qubo, reps, maxiter, seed, shots):
    """Optimize the exact canonical binary objective with shot-based Qiskit QAOA."""
    import numpy as np
    from qiskit import QuantumCircuit
    from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
    from qiskit_aer import AerSimulator
    from qiskit_aer.primitives import SamplerV2
    from qiskit_optimization import QuadraticProgram
    from qiskit_optimization.algorithms import MinimumEigenOptimizer
    from qiskit_optimization.minimum_eigensolvers import QAOA
    from qiskit_optimization.optimizers import COBYLA

    indices = {node: i for i, node in enumerate(qubo.node_order)}
    program = QuadraticProgram()
    for i in range(len(indices)):
        program.binary_var(name=f"delta_{i}")
    program.minimize(
        constant=qubo.offset,
        linear={indices[node]: coefficient for node, coefficient in qubo.linear.items()},
        quadratic={(indices[left], indices[right]): coefficient
                   for (left, right), coefficient in qubo.quadratic.items()},
    )
    operator, operator_offset = program.to_ising()
    # A constant objective has no cost parameters. Sample the uniform initial state.
    if not any(abs(complex(coefficient)) > 0 for coefficient in operator.coeffs):
        logger.info("QAOA: constant objective; optimization skipped, sampling uniform state objective=%s", qubo.offset)
        circuit = QuantumCircuit(len(indices))
        circuit.h(range(len(indices)))
        circuit.measure_all()
        return circuit, {
            "qaoa_optimizer": None,
            "qaoa_initial_parameters": [],
            "qaoa_optimal_parameters": [],
            "qaoa_parameter_names": [],
            "qaoa_optimization_seconds": 0.0,
            "qaoa_objective": float(qubo.offset),
            "qaoa_operator_offset": float(operator_offset),
            "qaoa_evaluations": 0,
        }

    simulator = AerSimulator()
    pass_manager = generate_preset_pass_manager(optimization_level=0, backend=simulator)
    initial = np.random.default_rng(seed).uniform(0, 1, 2 * reps)

    def callback(evaluation, parameters, operator_objective, _metadata):
        # Qiskit's callback evaluates the Ising operator without its offset.
        logger.info(
            "QAOA: evaluation=%d parameters=%s operator_objective=%s "
            "operator_offset=%s qubo_objective=%s",
            evaluation, [float(value) for value in parameters],
            float(operator_objective.real), float(operator_offset),
            float(operator_objective.real + operator_offset),
        )

    qaoa = QAOA(
        sampler=SamplerV2(default_shots=shots, seed=seed),
        optimizer=COBYLA(maxiter=maxiter), reps=reps, initial_point=initial,
        pass_manager=pass_manager, callback=callback,
    )
    started = perf_counter()
    result = MinimumEigenOptimizer(qaoa).solve(program)
    elapsed = perf_counter() - started
    eigen = result.min_eigen_solver_result
    if eigen is None or eigen.optimal_point is None:
        raise ValueError("QAOA did not return optimized parameters.")
    circuit = qaoa.ansatz.assign_parameters(eigen.optimal_point)
    return circuit, {
        "qaoa_optimizer": "COBYLA",
        "qaoa_initial_parameters": initial.tolist(),
        "qaoa_optimal_parameters": [float(value) for value in eigen.optimal_point],
        "qaoa_parameter_names": [str(parameter) for parameter in qaoa.ansatz.parameters],
        "qaoa_optimization_seconds": elapsed,
        "qaoa_objective": float(eigen.eigenvalue.real + operator_offset),
        "qaoa_operator_offset": float(operator_offset),
        "qaoa_evaluations": int(eigen.cost_function_evals),
    }


class IBMLocalSimulatorMISBackend:
    """Execute variational QAOA locally, without credentials or network access."""

    provider_id = "ibm"
    backend_id = "local_simulator"

    def capabilities(self):
        """Report availability of the optional Aer runtime."""
        try:
            import_module("qiskit")
            import_module("qiskit_aer")
            import_module("qiskit_optimization")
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
            supports_execution_time_limit=False,
            supports_compilation_time_limit=False,
            supports_async_execution=False,
            supports_cancellation=False,
            supports_local_simulator=True,
            maximum_variables=MAX_VARIABLES,
            supported_parameter_names=frozenset({"shots", "qaoa_reps", "qaoa_maxiter"}),
            required_sdk="qiskit, qiskit-aer and qiskit-optimization",
            runtime_terminal_reason=None
            if available
            else TerminalReason.MIS_SDK_DEPENDENCY_UNAVAILABLE,
            diagnostic_message=None
            if available
            else "Qiskit, Qiskit Aer and qiskit-optimization are required.",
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
            params = {}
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
        shots = params.get("shots", DEFAULT_MIS_SHOTS)
        params["shots"] = shots
        params["seed_simulator"] = request.random_seed
        reps = params.setdefault("qaoa_reps", DEFAULT_QAOA_REPS)
        maxiter = params.setdefault("qaoa_maxiter", DEFAULT_QAOA_MAXITER)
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
            or set(request.execution_parameters) - {"shots", "qaoa_reps", "qaoa_maxiter"}
        ):
            reason = TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH
        elif isinstance(shots, bool) or not isinstance(shots, int) or not 1 <= shots <= MAX_SHOTS:
            reason, message = (
                TerminalReason.INVALID_CONFIGURATION,
                f"shots must be an integer between 1 and {MAX_SHOTS}.",
            )
        elif type(reps) is not int or reps < 1 or type(maxiter) is not int or maxiter < 1:
            reason, message = (
                TerminalReason.INVALID_CONFIGURATION,
                "qaoa_reps and qaoa_maxiter must be positive integers.",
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

                qubo = compiled_job.compiled_problem.qubo
                logger.info("QAOA: optimizing qubits=%d reps=%d maxiter=%d", len(qubo.node_order), reps, maxiter)
                circuit, optimization_metadata = _optimize_qaoa(qubo, reps, maxiter, request.random_seed, shots)
                params.update(optimization_metadata)
                logger.info(
                    "QAOA: optimization completed optimizer=%s evaluations=%s "
                    "qubo_objective=%s parameter_names=%s optimal_parameters=%s elapsed_seconds=%s",
                    params.get("qaoa_optimizer"), params.get("qaoa_evaluations"),
                    params.get("qaoa_objective"), params.get("qaoa_parameter_names"),
                    params.get("qaoa_optimal_parameters"), params.get("qaoa_optimization_seconds"),
                )
                logger.info(
                    "QAOA: final circuit prepared; "
                    "starting Aer shots=%d seed=%s",
                    shots, request.random_seed,
                )
                counts = (
                    AerSimulator()
                    .run(circuit, shots=shots, seed_simulator=request.random_seed)
                    .result()
                    .get_counts()
                )
                samples = decode_counts(counts, compiled_job, self.backend_id, params)
                if sum(sample.occurrence_count for sample in samples) != shots:
                    raise ValueError("IBM measurement count differs from the requested shots.")
                params["effective_shots"] = shots
                logger.info(
                    "QAOA: Aer completed run_id=%s round=%s measured_shots=%d "
                    "distinct_bitstrings=%d elapsed_seconds=%.3f",
                    request.run_id, request.round_index,
                    sum(sample.occurrence_count for sample in samples), len(samples),
                    perf_counter() - started,
                )
            except ImportError:
                reason, message = (
                    TerminalReason.MIS_SDK_DEPENDENCY_UNAVAILABLE,
                    "Qiskit, Qiskit Aer or qiskit-optimization is unavailable.",
                )
            except Exception as error:  # noqa: BLE001 - Normalize optional SDK failures.
                samples = ()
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
