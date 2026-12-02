"""Remote Braket QAOA worker; package only this file and ``qaoa_core.py``.

Payload v1 contains ``schema_version``, ``device_arn``, ``qubo``, and ``config``.
The binary QUBO has node-order ``linear`` coefficients, unique indexed
``quadratic`` terms ``[[i, j, coefficient], ...]`` (i < j), and an ``offset``.
Config requires ``reps``, ``max_evaluations``, ``evaluation_shots``, and
``final_shots``. Optional ``initial_parameters`` lists gammas, then betas.

Result v1 contains the selected device ARN, evaluation trace (parameters,
objective, shots, task_arn), best evaluated parameters/objective, optimizer
diagnostics, and a separate final count histogram, shot total and task ARN.
Final bitstrings are in node order, not Qiskit classical register order.
"""

import json
import math
from collections.abc import Mapping
from hashlib import sha256
from numbers import Integral
from pathlib import Path

from .qaoa_core import (
    coefficient_scale,
    initial_point,
    optimize_parameters,
    positive_integer,
)

__all__ = ["execute", "main"]

SCHEMA_VERSION = 1
INPUT_CHANNEL = "payload"
INPUT_FILENAME = "payload.json"


def _finite_number(value, name):
    if type(value) not in (int, float):
        raise ValueError(f"{name} must be a finite JSON number")
    try:
        converted = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} must be a finite JSON number") from exc
    if not math.isfinite(converted):
        raise ValueError(f"{name} must be a finite JSON number")
    return converted


def _parse_payload(payload):
    if not isinstance(payload, Mapping):
        raise ValueError("payload must be a JSON object")  # noqa: TRY004 - invalid wire schema
    version = payload.get("schema_version")
    if type(version) is not int or version != SCHEMA_VERSION:
        raise ValueError("unsupported worker payload schema_version")
    device_arn = payload.get("device_arn")
    if not isinstance(device_arn, str) or not device_arn.strip():
        raise ValueError("device_arn must be a nonempty string")
    qubo = payload.get("qubo")
    if not isinstance(qubo, Mapping):
        raise ValueError("qubo must be a JSON object")  # noqa: TRY004 - invalid wire schema
    linear = qubo.get("linear")
    if not isinstance(linear, list) or not linear:
        raise ValueError("qubo.linear must be a nonempty array of linear coefficients")
    linear = tuple(_finite_number(value, f"qubo.linear[{i}]") for i, value in enumerate(linear))
    quadratic = qubo.get("quadratic")
    if not isinstance(quadratic, list):
        raise ValueError("qubo.quadratic must be an array of quadratic terms")  # noqa: TRY004
    terms = {}
    for k, term in enumerate(quadratic):
        if not isinstance(term, list) or len(term) != 3:
            raise ValueError(f"qubo.quadratic[{k}] must be [i, j, coefficient]")
        i, j, value = term
        if type(i) is not int or type(j) is not int or not 0 <= i < j < len(linear):
            raise ValueError(f"qubo.quadratic[{k}] must have indices 0 <= i < j < len(linear)")
        if (i, j) in terms:
            raise ValueError(f"qubo.quadratic[{k}] duplicates term ({i}, {j})")
        terms[i, j] = _finite_number(value, f"qubo.quadratic[{k}][2]")
    offset = _finite_number(qubo.get("offset"), "qubo.offset")
    config = payload.get("config")
    if not isinstance(config, Mapping):
        raise ValueError("config must be a JSON object")  # noqa: TRY004 - invalid wire schema
    reps = positive_integer(config.get("reps"), "reps")
    max_evaluations = positive_integer(config.get("max_evaluations"), "max_evaluations")
    evaluation_shots = positive_integer(config.get("evaluation_shots"), "evaluation_shots")
    final_shots = positive_integer(config.get("final_shots"), "final_shots")
    params = None
    if "initial_parameters" in config:
        params = config["initial_parameters"]
        if not isinstance(params, list) or len(params) != 2 * reps:
            raise ValueError("initial_parameters must contain 2 * reps finite values")
        params = [_finite_number(value, "initial_parameters") for value in params]
    return device_arn, linear, terms, offset, reps, max_evaluations, evaluation_shots, final_shots, params


def uses_ionq_gate_set(device_arn):
    """Use a decomposition for IonQ's advertised (non-verbatim) gates."""
    return ":device/qpu/ionq/" in device_arn


def _build_circuit(linear, quadratic, parameters, reps, *, ionq=False):
    from braket.circuits import Circuit

    scale = coefficient_scale((*linear, *quadratic.values()))
    qubits = range(len(linear))
    circuit = Circuit().h(qubits)
    for gamma, beta in zip(parameters[:reps], parameters[reps:], strict=True):
        for i, coefficient in enumerate(linear):
            if coefficient:
                angle = -gamma * (coefficient / scale)
                if ionq:
                    circuit.rz(i, angle)
                else:
                    circuit.phaseshift(i, angle)
        for (i, j), coefficient in quadratic.items():
            angle = -gamma * (coefficient / scale)
            if ionq:
                # delta_i * delta_j = (delta_i + delta_j - (delta_i XOR delta_j)) / 2.
                # Replacing phase shifts with Rz changes only a global phase.
                half = angle / 2
                circuit.rz(i, half).rz(j, half).cnot(i, j).rz(j, -half).cnot(i, j)
            else:
                circuit.cphaseshift(i, j, angle)
        for i in qubits:
            circuit.rx(i, 2 * beta)
    # Braket implicitly measures all circuit qubits for a positive-shot run.
    return circuit


def _canonical_counts(counts, measured_qubits, n, shots):
    qubits = tuple(measured_qubits)
    if (
        len(qubits) != n
        or any(isinstance(i, bool) or not isinstance(i, Integral) for i in qubits)
        or set(qubits) != set(range(n))
    ):
        raise ValueError("measured_qubits must be a permutation of all logical QUBO indices")
    columns = {q: i for i, q in enumerate(qubits)}
    order = [columns[i] for i in range(n)]
    if not isinstance(counts, Mapping) or not counts:
        raise ValueError("measurement_counts must be a nonempty mapping")
    canonical = {}
    for bits, count in counts.items():
        if not isinstance(bits, str) or len(bits) != n or set(bits) - {"0", "1"}:
            raise ValueError("measurement_counts contains an invalid bitstring")
        canonical["".join(bits[i] for i in order)] = positive_integer(count, "measurement count")
    if sum(canonical.values()) != shots:
        raise ValueError("measurement counts do not sum to requested shots")
    return dict(sorted(canonical.items()))


def _expected_energy(counts, linear, quadratic, offset, shots):
    def energy(bits):
        delta = tuple(int(bit) for bit in bits)
        return offset + sum(h * bit for h, bit in zip(linear, delta, strict=True)) + sum(
            coefficient * delta[i] * delta[j] for (i, j), coefficient in quadratic.items()
        )

    return math.fsum((count / shots) * energy(bits) for bits, count in counts.items())


def execute(payload, sampler, *, checkpoint=None):
    """Optimize remotely, then sample the best observed point in a separate task.

    ``sampler(circuit, shots)`` returns ``(measurement_counts, measured_qubits,
    task_arn)``. The columns in each histogram bitstring must follow the
    supplied ``measured_qubits``. Only the production sampler needs AWS.
    ``checkpoint(snapshot)`` receives the cumulative diagnostic trace after
    each evaluation, before any subsequent evaluation or final sampling.
    """
    device_arn, linear, quadratic, offset, reps, max_evaluations, evaluation_shots, final_shots, params = (
        _parse_payload(payload)
    )
    if not callable(sampler):
        raise TypeError("sampler must be callable")
    initial = initial_point(reps, params)
    evaluations = []
    payload_hash = sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()).hexdigest()

    def sample(parameters, shots):
        circuit = _build_circuit(linear, quadratic, parameters, reps, **circuit_options)
        counts, qubits, task_arn = sampler(circuit, shots)
        if task_arn is not None and (not isinstance(task_arn, str) or not task_arn.strip()):
            raise ValueError("task_arn must be a nonempty string or null")
        return _canonical_counts(counts, qubits, len(linear), shots), task_arn

    circuit_options = {"ionq": True} if uses_ionq_gate_set(device_arn) else {}

    def objective(parameters):
        counts, task_arn = sample(parameters, evaluation_shots)
        value = _expected_energy(counts, linear, quadratic, offset, evaluation_shots)
        evaluations.append({
            "parameters": list(parameters), "objective": value,
            "shots": evaluation_shots, "task_arn": task_arn,
        })
        if checkpoint is not None:
            checkpoint({
                "schema_version": 1,
                "scope": "partial_evaluations",
                "device_arn": device_arn,
                "payload_sha256": payload_hash,
                "evaluations": [{**row, "parameters": row["parameters"].copy()} for row in evaluations],
            })
        return value

    best = optimize_parameters(objective, initial, max_evaluations)
    final_counts, final_task_arn = sample(best.parameters, final_shots)
    return {
        "schema_version": SCHEMA_VERSION,
        "device_arn": device_arn,
        "evaluations": evaluations,
        "best_parameters": list(best.parameters),
        "best_objective": best.objective,
        "optimizer_success": best.success,
        "optimizer_message": best.message,
        "final_counts": final_counts,
        "final_shots": final_shots,
        "final_task_arn": final_task_arn,
    }


def main():
    """Explicit Hybrid Job entry point (``qreduce_braket_job.aws_braket_worker:main``)."""
    from braket.aws import AwsDevice
    from braket.jobs import (
        get_hyperparameters,
        get_input_data_dir,
        get_job_device_arn,
        save_job_result,
    )
    from braket.jobs_data import PersistedJobDataFormat

    with (Path(get_input_data_dir(INPUT_CHANNEL)) / INPUT_FILENAME).open(encoding="utf-8") as source:
        payload = json.load(source)
    target, *_ = _parse_payload(payload)
    actual = get_job_device_arn()
    if actual != target:
        raise ValueError(f"Hybrid Job device ARN mismatch: expected {target!r}, got {actual!r}")
    device = AwsDevice(actual)
    uri = get_hyperparameters()["qreduce_partial_s3_uri"]
    bucket, key = uri.removeprefix("s3://").split("/", 1)

    def checkpoint(snapshot):
        # Write via the execution role before launching the next paid task.
        # This does not depend on container shutdown or managed checkpoint sync.
        device.aws_session.s3_client.put_object(
            Bucket=bucket, Key=key,
            Body=json.dumps(snapshot, allow_nan=False).encode(), ContentType="application/json",
        )

    def sampler(circuit, shots):
        # The Braket SDK attaches the container's job token to these tasks.
        task = device.run(circuit, shots=shots)
        result = task.result()
        if result is None:
            raise RuntimeError(f"Braket task {task.id} produced no result")
        return result.measurement_counts, result.measured_qubits, task.id

    save_job_result(execute(payload, sampler, checkpoint=checkpoint), data_format=PersistedJobDataFormat.PLAINTEXT)


if __name__ == "__main__":
    main()