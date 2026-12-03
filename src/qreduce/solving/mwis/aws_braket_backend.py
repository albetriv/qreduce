"""MWIS adapter for a single Amazon Braket Hybrid Job per round."""

import re
from collections.abc import Mapping
from hashlib import sha256
from importlib.util import find_spec
from math import isfinite
from time import monotonic, sleep

from qreduce.artifacts.metadata import sha256_hex
from qreduce.capabilities import RuntimeCapabilities
from qreduce.solving.mwis.aws_braket_client import (
    BraketClientError,
    BraketUncertainSubmission,
    _json_bytes,
    aws_error_category,
)
from qreduce.solving.mwis.compilation import validate_compilation_request
from qreduce.solving.mwis.contracts import (
    CompiledMISJob,
    MISBackendResult,
    MISCompilationResult,
    MISCompletionStatus,
    RawMISSample,
)
from qreduce.status import BackendFamily, ExecutionMode, ProblemForm, TerminalReason

SOLVER_ID = "aws_braket_hybrid"
SV1_ARN = "arn:aws:braket:::device/quantum-simulator/amazon/sv1"


def qaoa_config(reps, max_evaluations, evaluation_shots, final_shots):
    """Resolve an explicit, deterministic initial point shared across devices."""
    values = {
        "reps": reps,
        "max_evaluations": max_evaluations,
        "evaluation_shots": evaluation_shots,
        "final_shots": final_shots,
    }
    if any(type(value) is not int or value < 1 for value in values.values()):
        raise ValueError("All Braket QAOA settings must be positive integers.")
    if max_evaluations < 2 * reps + 2:
        raise ValueError(
            "COBYLA requires a budget of at least 2 * reps + 2 evaluations."
        )
    return {**values, "initial_parameters": [0.8] * reps + [0.4] * reps}


def job_payload(qubo, device_arn, config):
    """Serialize binary coefficients by canonical node index, without local identifiers."""
    indices = {node: i for i, node in enumerate(qubo.node_order)}
    terms = [
        (*sorted((indices[left], indices[right])), coefficient)
        for (left, right), coefficient in qubo.quadratic.items()
    ]
    return {
        "schema_version": 1,
        "device_arn": device_arn,
        "config": dict(config),
        "qubo": {
            "linear": [qubo.linear[node] for node in qubo.node_order],
            "quadratic": [list(term) for term in sorted(terms)],
            "offset": qubo.offset,
        },
    }


def resource_estimate(options, config):
    """Separate classical runtime cap from the maximum device workload; do not infer price."""
    evaluations = config["max_evaluations"]
    return {
        "classical": {
            "instance_type": options.instance_type,
            "instance_count": 1,
            "remote_runtime_limit_seconds": options.max_runtime_seconds,
        },
        "device": {
            "arn": options.device_arn,
            "max_evaluation_tasks": evaluations,
            "evaluation_shots_per_task": config["evaluation_shots"],
            "final_tasks": 1,
            "final_shots": config["final_shots"],
            "max_total_shots": evaluations * config["evaluation_shots"]
            + config["final_shots"],
        },
        "estimated_cost": None,
    }


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _task(arn, job):
    return (
        isinstance(arn, str)
        and re.fullmatch(
            re.escape(":".join(job.split(":")[:5])) + r":quantum-task/[^\s]+",
            arn,
        )
        is not None
    )


def _validate_evaluations(document, payload, job_arn):
    config = payload["config"]
    if (
        type(document["schema_version"]) is not int
        or document["schema_version"] != 1
        or document["device_arn"] != payload["device_arn"]
    ):
        raise ValueError("Unexpected Braket worker schema or device.")
    rows = document["evaluations"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= config["max_evaluations"]:
        raise ValueError("Invalid Braket evaluation budget.")
    tasks = []
    for row in rows:
        point = row["parameters"]
        if (
            not isinstance(point, list)
            or len(point) != 2 * config["reps"]
            or not all(map(_number, point))
        ):
            raise ValueError("Invalid Braket evaluation point.")
        if (
            not _number(row["objective"])
            or type(row["shots"]) is not int
            or row["shots"] != config["evaluation_shots"]
        ):
            raise ValueError("Invalid Braket evaluation energy or shots.")
        tasks.append(row["task_arn"])
    if (
        rows[0]["parameters"] != config["initial_parameters"]
        or not all(_task(arn, job_arn) for arn in tasks)
        or len(set(tasks)) != len(tasks)
    ):
        raise ValueError("Invalid Braket initial point or evaluation task ARN.")
    return rows, tasks


def validate_partial_evaluations(document, payload, job_arn):
    """Bind a diagnostic checkpoint to the payload and return only trace fields."""
    if (
        document.get("scope") != "partial_evaluations"
        or document.get("payload_sha256") != sha256(_json_bytes(payload)).hexdigest()
    ):
        raise ValueError("Braket checkpoint does not match the submitted payload.")
    rows, _ = _validate_evaluations(document, payload, job_arn)
    return [
        {key: row[key] for key in ("parameters", "objective", "shots", "task_arn")}
        for row in rows
    ]


def validate_worker_result(result, payload, job_arn):
    """Verify the worker trace and decode only final counts in canonical node order."""
    config = payload["config"]
    rows, tasks = _validate_evaluations(result, payload, job_arn)
    minimum = min(row["objective"] for row in rows)
    if (
        not _number(result["best_objective"])
        or result["best_objective"] != minimum
        or not any(
            row["parameters"] == result["best_parameters"]
            and row["objective"] == minimum
            for row in rows
        )
        or type(result["optimizer_success"]) is not bool
        or not isinstance(result["optimizer_message"], str)
    ):
        raise ValueError("Braket optimizer result does not match the evaluated trace.")
    tasks.append(result["final_task_arn"])
    if not all(_task(arn, job_arn) for arn in tasks) or len(set(tasks)) != len(tasks):
        raise ValueError("Invalid or duplicated Braket task ARN.")
    counts = result["final_counts"]
    n = len(payload["qubo"]["linear"])
    if (
        not isinstance(counts, dict)
        or type(result["final_shots"]) is not int
        or result["final_shots"] != config["final_shots"]
        or any(
            not isinstance(bits, str)
            or len(bits) != n
            or set(bits) - {"0", "1"}
            or type(count) is not int
            or count < 1
            for bits, count in counts.items()
        )
        or sum(counts.values()) != config["final_shots"]
    ):
        raise ValueError("Invalid Braket final counts.")
    return counts


class AWSBraketHybridMISBackend:
    """Compile locally, then submit or recover a bound remote optimization job."""

    provider_id = "aws_braket"
    backend_id = SOLVER_ID

    def __init__(
        self, *, client=None, round_client_factory=None, expected_identity=None,
        needs_sdk=True, resume=False,
    ):
        """Bind transport and optional trusted identity before pipeline execution."""
        self.client = client
        self.round_client_factory = round_client_factory
        self.expected_identity = expected_identity
        self.needs_sdk = needs_sdk
        self.resume = resume

    def capabilities(self):
        """Report availability without importing optional AWS modules or contacting AWS."""
        installed = not self.needs_sdk or (
            find_spec("braket") is not None and find_spec("boto3") is not None
        )
        available = installed and self.client is not None
        return RuntimeCapabilities(
            self.provider_id,
            self.backend_id,
            BackendFamily.GATE_BASED,
            ExecutionMode.REMOTE,
            available,
            frozenset({ProblemForm.QUBO}),
            supports_random_seed=False,
            supports_execution_time_limit=True,
            supports_compilation_time_limit=True,
            supports_async_execution=True,
            supports_cancellation=True,
            supports_remote_qpu=True,
            required_sdk="amazon-braket-sdk",
            required_credentials=True,
            supported_parameter_names=frozenset({"qaoa", "local_wait_seconds"}),
            supported_device_ids=(
                frozenset({self.client.options.device_arn}) if self.client else None
            ),
            runtime_terminal_reason=None
            if available
            else (
                TerminalReason.MIS_SDK_DEPENDENCY_UNAVAILABLE
                if not installed
                else TerminalReason.MIS_BACKEND_UNAVAILABLE
            ),
            diagnostic_message=None
            if available
            else "Install the experiments dependency group and bind an explicit Braket job client.",
        )

    def compile(self, problem, request):
        """Reject nonmatching graph, QUBO or target before creating an executable job."""
        started = monotonic()
        caps = self.capabilities()
        validation = validate_compilation_request(problem, request, caps)
        reason = validation.terminal_reason
        diagnostic = "; ".join(issue.message for issue in validation.issues)
        device = request.requested_device_id
        identity = self.expected_identity
        if validation.is_valid and (
            device is None
            or problem.qubo is None
            or (
                identity is not None
                and (
                    identity["graph_sha256"] != sha256_hex(problem.graph.to_dict())
                    or identity["qubo_sha256"] != sha256_hex(problem.qubo.to_dict())
                )
            )
        ):
            reason = TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH
            diagnostic = (
                "Braket device, graph or QUBO differs from the declared identity."
            )
        job = (
            None
            if reason
            else CompiledMISJob(
                f"{request.run_id}:round:{request.round_index}:braket",
                request.run_id,
                request.round_index,
                request.node_order,
                ProblemForm.QUBO,
                problem,
                request.requested_provider_id,
                request.requested_backend_id,
                self.provider_id,
                self.backend_id,
                caps.backend_family,
                caps.execution_mode,
                device,
                monotonic() - started,
                {},
                caps,
            )
        )
        return MISCompilationResult(
            job,
            request.requested_provider_id,
            request.requested_backend_id,
            self.provider_id,
            self.backend_id,
            monotonic() - started,
            completion_status=MISCompletionStatus.FAILED
            if reason
            else MISCompletionStatus.COMPLETED,
            terminal_reason=reason,
            diagnostic_message=diagnostic or None,
        )

    def solve(self, compiled_job, request):
        """Wait locally without cancelling; return canonical-order final samples only."""
        started = monotonic()
        caps = self.capabilities()
        status = MISCompletionStatus.FAILED
        reason = TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH
        diagnostic = "Invalid Braket job or execution settings."
        samples = ()
        meta = {
            "job_arn": None,
            "job_state": None,
            "device_arn": compiled_job.effective_device_id,
            "problem_identity": self.expected_identity,
            "actual_cost": None,
        }
        phase = "settings"
        try:
            if not caps.runtime_available or (
                compiled_job.compiled_job_id,
                compiled_job.run_id,
                compiled_job.round_index,
                compiled_job.node_order,
                compiled_job.effective_provider_id,
                compiled_job.effective_backend_id,
                compiled_job.effective_device_id,
            ) != (
                request.compiled_job_id,
                request.run_id,
                request.round_index,
                request.node_order,
                self.provider_id,
                self.backend_id,
                self.client.options.device_arn,
            ):
                raise ValueError(diagnostic)
            config = request.execution_parameters["qaoa"]
            if not isinstance(config, Mapping) or config != qaoa_config(
                *(
                    config[key]
                    for key in (
                        "reps",
                        "max_evaluations",
                        "evaluation_shots",
                        "final_shots",
                    )
                )
            ):
                raise ValueError(diagnostic)
            wait = request.execution_parameters["local_wait_seconds"]
            if not _number(wait) or wait <= 0:
                raise ValueError(diagnostic)
            if request.remaining_time_seconds > 0:
                wait = min(wait, request.remaining_time_seconds)
            deadline = started + wait
            payload = job_payload(
                compiled_job.compiled_problem.qubo, meta["device_arn"], config
            )
            client = (
                self.round_client_factory(request.round_index)
                if self.round_client_factory is not None else self.client
            )
            meta.update(
                qaoa=dict(config),
                resource_estimate=resource_estimate(client.options, config),
            )
            phase = "submit"
            if self.resume:
                arn = client.recover(payload=payload)
            else:
                report = client.preflight(
                    qubit_count=len(request.node_order),
                    shots=(config["evaluation_shots"], config["final_shots"]),
                )
                if report["device_type"] != (
                    "SIMULATOR" if meta["device_arn"] == SV1_ARN else "QPU"
                ):
                    raise BraketClientError(
                        "Device type reported by Braket does not match the requested target."
                    )
                if monotonic() >= deadline:
                    raise TimeoutError
                arn = client.submit(payload)
            if not arn:
                raise BraketClientError(
                    "No correlated job found; no new job was submitted."
                )
            meta["job_arn"] = arn
            phase = "wait"
            while monotonic() < deadline:
                try:
                    state = client.state(arn)
                except Exception as error:  # noqa: BLE001 - SDK and transport errors vary
                    category = aws_error_category(error)
                    meta["poll_error_category"] = category
                    raise BraketClientError(f"Braket polling failed: {category}.") from error
                meta["job_state"] = state
                if state == "COMPLETED":
                    break
                if state in {"FAILED", "CANCELLED"}:
                    if self.resume:
                        try:
                            partial = client.partial_evaluations(arn)
                            if partial is not None:
                                meta["partial_evaluations"] = validate_partial_evaluations(
                                    partial, payload, arn,
                                )
                        except (KeyError, TypeError, ValueError, OverflowError):
                            meta["partial_diagnostic"] = "Invalid Braket partial checkpoint."
                        except Exception as error:  # noqa: BLE001 - optional evidence must not mask terminal state
                            meta["partial_diagnostic"] = aws_error_category(error)
                    raise BraketClientError(f"Braket job finished with state {state}.")
                sleep(max(0, min(5, deadline - monotonic())))
            else:
                raise TimeoutError
            phase = "decode"
            observation = client.describe_job(arn)
            if (
                observation["device_arn"] != meta["device_arn"]
                or observation["job_state"] != "COMPLETED"
                or observation["device_type"]
                != ("SIMULATOR" if meta["device_arn"] == SV1_ARN else "QPU")
            ):
                raise ValueError("Effective AWS job device or status mismatch.")
            meta.update(observation)
            worker = client.result(arn)
            counts = validate_worker_result(worker, payload, arn)
            if monotonic() >= deadline:
                raise TimeoutError
            meta["result"] = worker
            samples = tuple(
                RawMISSample(
                    f"braket-{bits}",
                    request.node_order,
                    tuple(map(int, bits)),
                    count,
                    source_provider_id=self.provider_id,
                    source_backend_id=self.backend_id,
                )
                for bits, count in sorted(counts.items())
            )
            status, reason, diagnostic = MISCompletionStatus.COMPLETED, None, None
        except TimeoutError:
            status, reason = (
                MISCompletionStatus.TIME_LIMITED,
                TerminalReason.MIS_EXECUTION_TIME_LIMIT_EXHAUSTED,
            )
            diagnostic = (
                "Local Braket wait expired; no cancellation or retry was requested."
            )
        except BraketUncertainSubmission as error:
            meta.update(
                job_arn=error.job_arn,
                correlation_id=error.correlation_id,
                job_state="SUBMISSION_UNCERTAIN",
            )
            reason, diagnostic = TerminalReason.MIS_REMOTE_SUBMISSION_FAILED, str(error)
        except Exception as error:  # noqa: BLE001 - optional SDK callers have heterogeneous exceptions.
            reason = {
                "settings": reason,
                "submit": TerminalReason.MIS_REMOTE_SUBMISSION_FAILED,
                "wait": TerminalReason.MIS_EXECUTION_FAILED,
                "decode": TerminalReason.MIS_RESULT_NORMALIZATION_FAILED,
            }[phase]
            diagnostic = (
                str(error)
                if isinstance(error, BraketClientError)
                else f"Braket operation failed during {phase}: {aws_error_category(error)}."
            )
        return MISBackendResult(
            samples,
            compiled_job.requested_provider_id,
            compiled_job.requested_backend_id,
            self.provider_id,
            self.backend_id,
            caps.backend_family,
            caps.execution_mode,
            caps,
            monotonic() - started,
            effective_execution_parameters={
                "aws_braket": meta,
                **({"effective_shots": sum(sample.occurrence_count for sample in samples)}
                   if status is MISCompletionStatus.COMPLETED else {}),
            },
            completion_status=status,
            terminal_reason=reason,
            diagnostic_message=diagnostic,
            effective_device_id=meta["device_arn"],
        )
