"""Local weighted Pulser compilation and QuTiP sampling."""

from collections.abc import Mapping
from importlib.metadata import version
from time import perf_counter

from qreduce.config import DEFAULT_MIS_SHOTS
from qreduce.capabilities import RuntimeCapabilities
from qreduce.solving.mwis.audit import WeightEncodingMode
from qreduce.solving.mwis.compilation import validate_compilation_request
from qreduce.solving.mwis.contracts import (
    CompiledMISJob,
    MISBackendResult,
    MISCompilationResult,
    MISCompletionStatus,
    RawMISSample,
)
from qreduce.solving.mwis.dmm_compiler import compile_dmm
from qreduce.solving.mwis.pasqal_mapping import diagnose_layout, search_layout
from qreduce.solving.mwis.presolve import PresolveStatus, try_presolve
from qreduce.status import BackendFamily, ExecutionMode, ProblemForm, TerminalReason

LOCAL_QUTIP_MAX_ATOMS = 12

# Payload version: increment when changing payload structure
PAYLOAD_VERSION = 4  # Weighted DMM sequences only.


def _presolve_matches_qubo(problem):
    """Only certify graph presolve when its objective is the canonical QUBO."""
    return (
        all(problem.qubo.linear[node] == -problem.graph.node_weights[node]
            for node in problem.graph.node_ids)
        and all(value == 0 for value in problem.qubo.quadratic.values())
    )


class PasqalLocalMISBackend:
    """Compile and sample a fidelity-verified weighted neutral-atom model."""

    provider_id = "pasqal"
    backend_id = "pasqal_local"

    def capabilities(self):
        """Probe the optional SDK and declare only supported execution controls."""
        try:
            from pulser import Register  # noqa: F401
            from pulser.backend import BitStrings, EmulationConfig  # noqa: F401
            from pulser_simulation import QutipBackendV2  # noqa: F401

            available = True
        except (ImportError, AttributeError):
            available = False
        return RuntimeCapabilities(
            provider_id=self.provider_id,
            backend_id=self.backend_id,
            backend_family=BackendFamily.NEUTRAL_ATOM,
            execution_mode=ExecutionMode.LOCAL,
            runtime_available=available,
            supported_problem_forms=frozenset({ProblemForm.MIS_GRAPH}),
            supports_random_seed=False,
            supports_execution_time_limit=False,
            supports_compilation_time_limit=False,
            supports_async_execution=False,
            supports_cancellation=False,
            supports_local_simulator=True,
            requires_geometric_mapping=True,
            supported_parameter_names=frozenset({"shots"}),
            supported_compilation_parameter_names=frozenset(
                {"layout_attempts", "layout_seed"}
            ),
            required_sdk="pulser",
            maximum_variables=LOCAL_QUTIP_MAX_ATOMS,
            runtime_terminal_reason=None
            if available
            else TerminalReason.MIS_SDK_DEPENDENCY_UNAVAILABLE,
            diagnostic_message=None
            if available
            else "Pulser local SDK is unavailable or incompatible.",
        )

    def compile(self, problem, request):
        """Presolve edgeless graphs or compile a certified weighted sequence."""
        start = perf_counter()
        caps = self.capabilities()
        validation = validate_compilation_request(problem, request, caps)

        def fail(reason, message):
            return MISCompilationResult(
                None,
                request.requested_provider_id,
                request.requested_backend_id,
                None,
                None,
                perf_counter() - start,
                MISCompletionStatus.FAILED,
                terminal_reason=reason,
                diagnostic_message=message,
            )

        if not validation.is_valid:
            return fail(
                validation.terminal_reason,
                "; ".join(i.message for i in validation.issues),
            )
        if (
            request.requested_device_id not in (None, "WeightedAnalogDevice")
            or request.remaining_time_seconds > 0
        ):
            return fail(
                TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH,
                "Unsupported target or compilation time limit.",
            )
        params = request.compilation_parameters
        attempts = params.get("layout_attempts", 1000)
        seed = params.get("layout_seed", 0)

        if isinstance(seed, bool) or not isinstance(seed, int):
            return fail(
                TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH,
                "layout_seed must be an integer.",
            )

        if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts < 1:
            return fail(TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH, "layout_attempts must be a positive integer.")
        # Check for exact presolve opportunity (edgeless graphs)
        presolve_result = try_presolve(
            problem.graph, requested_backend_id=self.backend_id
        )

        if presolve_result.status == PresolveStatus.APPLIED and not _presolve_matches_qubo(problem):
            return fail(TerminalReason.MIS_COMPILATION_FAILED, "Presolve graph does not match canonical QUBO.")

        if presolve_result.status == PresolveStatus.APPLIED:
            # Edgeless graph: return presolve result without backend execution
            elapsed = perf_counter() - start
            payload = {
                "presolve_applied": True,
                "presolve_reason": presolve_result.reason.value if presolve_result.reason else None,
                "presolve_delta": list(presolve_result.delta) if presolve_result.delta is not None else None,
                "presolve_weight": presolve_result.selection_weight,
                "presolve_size": presolve_result.num_selected,
                "is_certified_optimal": presolve_result.is_certified_optimal,
                "node_order": list(request.node_order),
                "target": "WeightedAnalogDevice",
                "sdk_version": "presolve",
                "weight_encoding_mode": WeightEncodingMode.NOT_APPLICABLE.value,
            }
            job = CompiledMISJob(
                compiled_job_id=f"{request.run_id}:round:{request.round_index}:pasqal-presolve",
                run_id=request.run_id,
                round_index=request.round_index,
                node_order=request.node_order,
                problem_form=ProblemForm.MIS_GRAPH,
                compiled_problem=problem,
                requested_provider_id=request.requested_provider_id,
                requested_backend_id=request.requested_backend_id,
                effective_provider_id="qreduce",
                effective_backend_id="presolve_exact",
                backend_family=BackendFamily.CLASSICAL_EXACT,
                execution_mode=ExecutionMode.LOCAL,
                effective_device_id=None,
                runtime_seconds=elapsed,
                effective_compilation_parameters=params,
                capabilities_snapshot=caps,
                provider_payload_type="pasqal.presolve",
                provider_payload_version=PAYLOAD_VERSION,
                provider_payload=payload,
            )
            return MISCompilationResult(
                job,
                request.requested_provider_id,
                request.requested_backend_id,
                "qreduce",
                "presolve_exact",
                elapsed,
                MISCompletionStatus.COMPLETED,
                effective_compilation_parameters=params,
            )

        # Search geometries until both device constraints and canonical fidelity hold.
        try:
            from pulser import Register
            from pulser.devices import WeightedAnalogDevice

            from qreduce.solving.mwis.pasqal_mapping import LayoutSearchExhausted

            device = WeightedAnalogDevice
            last_error = None
            compiled = None

            def accept(coords):
                nonlocal last_error, compiled
                try:
                    register = Register({node: coords[node] for node in problem.qubo.node_order})
                    device.validate_register(register)
                    compiled = compile_dmm(problem, register, device, scale=2.0, amplitude=3.0, max_nodes=LOCAL_QUTIP_MAX_ATOMS)
                    return True
                except ValueError as error:
                    last_error = str(error)
                    return False

            try:
                coords, diag = search_layout(
                    problem.graph, 10.0, 1.0, attempts=attempts, seed=seed,
                    min_distance=device.min_atom_distance, accept=accept,
                )
            except LayoutSearchExhausted as error:
                if error.geometric_candidates and last_error:
                    raise ValueError(f"layout search exhausted; candidate rejected: {last_error}") from error
                raise
            payload = {
                "physical_validation_scope": "diagonal_endpoint_not_dynamics",
                "presolve_applied": False,
                "sequence_abstract_repr": compiled.sequence.to_abstract_repr(),
                "target": "WeightedAnalogDevice",
                "node_order": list(request.node_order),
                "coordinates": [list(coords[n]) for n in request.node_order],
                "mapping": diag,
                "sdk_version": version("pulser-core"),
                "weight_encoding_mode": WeightEncodingMode.PHYSICALLY_ENCODED.value,
                "detunings": list(compiled.detunings),
                "fidelity": compiled.report.to_dict(),
            }
        except (ValueError, TypeError) as error:
            return fail(TerminalReason.MIS_DEVICE_MAPPING_FAILED, str(error))
        except Exception as error:  # noqa: BLE001 - normalize provider failures at the adapter boundary
            return fail(
                TerminalReason.MIS_COMPILATION_FAILED,
                f"Pulser compilation failed ({type(error).__name__}).",
            )
        elapsed = perf_counter() - start
        job = CompiledMISJob(
            compiled_job_id=f"{request.run_id}:round:{request.round_index}:pasqal-local",
            run_id=request.run_id,
            round_index=request.round_index,
            node_order=request.node_order,
            problem_form=ProblemForm.MIS_GRAPH,
            compiled_problem=problem,
            requested_provider_id=request.requested_provider_id,
            requested_backend_id=request.requested_backend_id,
            effective_provider_id=self.provider_id,
            effective_backend_id=self.backend_id,
            backend_family=BackendFamily.NEUTRAL_ATOM,
            execution_mode=ExecutionMode.LOCAL,
            effective_device_id="WeightedAnalogDevice",
            runtime_seconds=elapsed,
            effective_compilation_parameters=params,
            capabilities_snapshot=caps,
            provider_payload_type="pasqal.pulser.sequence",
            provider_payload_version=PAYLOAD_VERSION,
            provider_payload=payload,
        )
        return MISCompilationResult(
            job,
            request.requested_provider_id,
            request.requested_backend_id,
            self.provider_id,
            self.backend_id,
            elapsed,
            MISCompletionStatus.COMPLETED,
            effective_compilation_parameters=params,
        )

    def solve(self, compiled_job, request):
        """Execute compiled job: return presolve result or run Pulser simulation.

        If the job contains presolve results (edgeless graph), return them directly
        without any simulation. Otherwise, run the Pulser sequence and collect samples.

        Validation order:
        1. Common validations (identity, parameters) apply to BOTH presolve and Pulser paths
        2. SDK availability check applies only to Pulser path
        3. Payload-specific checks apply to respective paths
        """
        start = perf_counter()
        caps = self.capabilities()
        shots = request.execution_parameters.get(
            "shots", DEFAULT_MIS_SHOTS
        )

        def result(samples, reason=None, message=None):
            effective_parameters = request.execution_parameters
            if reason is None:
                effective_parameters = (
                    {"requested_shots": shots, "effective_shots": 0, "deterministic_result_count": 1}
                    if compiled_job.provider_payload_type == "pasqal.presolve"
                    else {"shots": shots, "effective_shots": shots}
                )
            return MISBackendResult(
                samples=tuple(samples),
                requested_provider_id=compiled_job.requested_provider_id,
                requested_backend_id=compiled_job.requested_backend_id,
                effective_provider_id=compiled_job.effective_provider_id,
                effective_backend_id=compiled_job.effective_backend_id,
                backend_family=compiled_job.backend_family,
                execution_mode=ExecutionMode.LOCAL,
                capabilities_snapshot=caps,
                runtime_seconds=perf_counter() - start,
                effective_execution_parameters=effective_parameters,
                completion_status=MISCompletionStatus.FAILED
                if reason
                else MISCompletionStatus.COMPLETED,
                terminal_reason=reason,
                diagnostic_message=message,
                effective_device_id=compiled_job.effective_device_id,
            )

        # =====================================================================
        # Common validations for BOTH presolve and Pulser paths
        # =====================================================================

        # Validate job identity
        if (
            request.compiled_job_id != compiled_job.compiled_job_id
            or request.run_id != compiled_job.run_id
            or request.round_index != compiled_job.round_index
            or request.node_order != compiled_job.node_order
            or compiled_job.effective_provider_id != ("qreduce" if compiled_job.provider_payload_type == "pasqal.presolve" else self.provider_id)
            or compiled_job.effective_backend_id != ("presolve_exact" if compiled_job.provider_payload_type == "pasqal.presolve" else self.backend_id)
        ):
            return result(
                [],
                TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH,
                "Job identity mismatch.",
            )

        # Validate execution parameters (apply to both paths)
        if (
            set(request.execution_parameters) - {"shots"}
            or isinstance(shots, bool)
            or not isinstance(shots, int)
            or shots < 1
        ):
            return result(
                [],
                TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH,
                "Invalid execution parameters: shots must be a positive integer.",
            )

        # random_seed and time limit not supported by this backend
        if request.random_seed is not None:
            return result(
                [],
                TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH,
                "Sampling random_seed not supported by this backend.",
            )

        if request.remaining_time_seconds > 0:
            return result(
                [],
                TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH,
                "Execution time limit not supported by this backend.",
            )

        # =====================================================================
        # Handle presolve case (edgeless graph resolved at compile time)
        # =====================================================================
        payload = compiled_job.provider_payload
        if compiled_job.provider_payload_type == "pasqal.presolve":
            expected = try_presolve(compiled_job.compiled_problem.graph, requested_backend_id=self.backend_id)
            if (
                compiled_job.provider_payload_version != PAYLOAD_VERSION
                or expected.status != PresolveStatus.APPLIED
                or not _presolve_matches_qubo(compiled_job.compiled_problem)
                or not isinstance(payload, Mapping)
                or payload.get("presolve_applied") is not True
                or payload.get("node_order") != list(compiled_job.node_order)
                or payload.get("presolve_delta") != list(expected.delta or ())
                or any(type(bit) is not int for bit in payload.get("presolve_delta", ()))
                or payload.get("presolve_weight") != expected.selection_weight
                or isinstance(payload.get("presolve_weight"), bool)
                or payload.get("presolve_size") != expected.num_selected
                or type(payload.get("presolve_size")) is not int
                or payload.get("is_certified_optimal") is not True
                or payload.get("presolve_reason") != expected.reason.value
            ):
                return result(
                    [],
                    TerminalReason.MIS_EXECUTION_FAILED,
                    "Invalid presolve payload.",
                )

            presolve_delta = payload.get("presolve_delta")
            if presolve_delta is None:
                return result(
                    [],
                    TerminalReason.MIS_EXECUTION_FAILED,
                    "Missing presolve delta.",
                )

            # Create single sample from presolve result
            # Note: occurrence_count=1 because this is a deterministic exact result,
            # not a statistical sample from repeated measurements.
            # source_provider_id="qreduce" because this is computed by QReduce's
            # exact presolve algorithm, not by Pasqal/Pulser backend execution.
            sample = RawMISSample(
                raw_sample_id=f"{compiled_job.compiled_job_id}:presolve:exact",
                node_order=compiled_job.node_order,
                delta=tuple(presolve_delta),
                occurrence_count=1,  # Deterministic result, not statistical sample
                source_provider_id="qreduce",  # Computed by QReduce, not Pasqal
                source_backend_id="presolve_exact",
                effective_compilation_parameters=compiled_job.effective_compilation_parameters,
                effective_execution_parameters={
                    "requested_shots": shots,  # Record what was requested
                    "effective_shots": 0,
                    "deterministic_result_count": 1,  # But only 1 deterministic result produced
                    "presolve_reason": payload.get("presolve_reason"),
                    "is_certified_optimal": payload.get("is_certified_optimal", True),
                    "weight_encoding_mode": WeightEncodingMode.NOT_APPLICABLE.value,
                },
                raw_backend_metadata={
                    "presolve_weight": payload.get("presolve_weight"),
                    "presolve_size": payload.get("presolve_size"),
                },
            )
            return result([sample])

        # =====================================================================
        # Standard Pulser simulation path
        # =====================================================================

        # SDK availability (only needed for Pulser, not presolve)
        if not caps.runtime_available:
            return result(
                [],
                TerminalReason.MIS_SDK_DEPENDENCY_UNAVAILABLE,
                caps.diagnostic_message,
            )

        # Atom count limit (only relevant for Pulser simulation)
        if len(compiled_job.node_order) > LOCAL_QUTIP_MAX_ATOMS:
            return result(
                [],
                TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH,
                f"Local QuTiP limit: {LOCAL_QUTIP_MAX_ATOMS} atoms.",
            )

        try:
            import json

            from pulser import Sequence
            from pulser.backend import BitStrings, EmulationConfig
            from pulser.devices import WeightedAnalogDevice
            from pulser_simulation import QutipBackendV2

            if (
                compiled_job.provider_payload_type != "pasqal.pulser.sequence"
                or compiled_job.provider_payload_version != PAYLOAD_VERSION
                or not isinstance(payload, Mapping)
                or payload.get("target") != "WeightedAnalogDevice"
                or compiled_job.effective_device_id != "WeightedAnalogDevice"
                or payload.get("weight_encoding_mode") != WeightEncodingMode.PHYSICALLY_ENCODED.value
                or payload.get("node_order") != list(compiled_job.node_order)
                or tuple(compiled_job.compiled_problem.qubo.node_order) != tuple(compiled_job.node_order)
            ):
                raise ValueError("invalid payload")
            seq = Sequence.from_abstract_repr(payload["sequence_abstract_repr"])
            if tuple(seq.register.qubit_ids) != tuple(compiled_job.node_order):
                raise ValueError("invalid atom order")
            if seq.device != WeightedAnalogDevice:
                raise ValueError("invalid device")
            WeightedAnalogDevice.validate_register(seq.register)
            coords = {node: tuple(float(v) for v in seq.register.qubits[node])
                      for node in compiled_job.node_order}
            if not diagnose_layout(compiled_job.compiled_problem.graph, coords, 10.0, 1.0)["valid"]:
                raise ValueError("invalid geometry")
            # Recompile from the canonical problem and actual register; never trust
            # endpoint metadata or a serialized sequence supplied by the caller.
            checked = compile_dmm(compiled_job.compiled_problem, seq.register, WeightedAnalogDevice, scale=2.0, amplitude=3.0,
                                  max_nodes=LOCAL_QUTIP_MAX_ATOMS)
            if json.loads(seq.to_abstract_repr()) != json.loads(checked.sequence.to_abstract_repr()):
                raise ValueError("sequence does not match verified compilation")
            simulation = QutipBackendV2(
                seq,
                config=EmulationConfig(
                    default_num_shots=shots, observables=[BitStrings()]
                ),
            ).run()
            atom_order = tuple(simulation.atom_order)
            expected = tuple(seq.register.qubit_ids)
            if len(atom_order) != len(expected) or set(atom_order) != set(expected):
                raise ValueError("invalid result atom order")
            positions = tuple(atom_order.index(atom) for atom in expected)
            counts = simulation.final_bitstrings
            if sum(counts.values()) != shots:
                raise ValueError("shot count mismatch")

            # Extract pulse strategy info for sample metadata
            weight_encoding = WeightEncodingMode.PHYSICALLY_ENCODED.value
            pulse_strategy_info = {"strategy_id": "weighted_dmm"}

            samples = []
            for i, (bits, count) in enumerate(sorted(counts.items())):
                if len(bits) != len(compiled_job.node_order) or set(bits) - {"0", "1"}:
                    raise ValueError("invalid bitstring")
                samples.append(
                    RawMISSample(
                        raw_sample_id=f"{compiled_job.compiled_job_id}:sample:{i:04d}",
                        node_order=compiled_job.node_order,
                        delta=tuple(int(bits[position]) for position in positions),
                        occurrence_count=count,
                        source_provider_id=self.provider_id,
                        source_backend_id=self.backend_id,
                        effective_compilation_parameters=compiled_job.effective_compilation_parameters,
                        effective_execution_parameters={
                            "shots": shots,
                            "weight_encoding_mode": weight_encoding,
                            "pulse_strategy_id": pulse_strategy_info.get("strategy_id"),
                        },
                    )
                )
            return result(samples)
        except Exception as error:  # noqa: BLE001 - normalize provider failures at the adapter boundary
            return result(
                [],
                TerminalReason.MIS_EXECUTION_FAILED,
                f"Pulser execution failed ({type(error).__name__}).",
            )
