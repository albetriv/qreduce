"""Offline tests of the Braket worker and its job entry point."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from qreduce.solving.mwis import aws_braket_worker as worker
from qreduce.solving.mwis import qaoa_core


@pytest.fixture
def payload():
    return {
        "schema_version": 1,
        "device_arn": "arn:aws:braket:::device/quantum-simulator/amazon/sv1",
        "qubo": {"linear": [-7, -3, -1], "quadratic": [[0, 1, 8]], "offset": 4},
        "config": {"reps": 1, "max_evaluations": 2, "evaluation_shots": 4, "final_shots": 7},
    }


def test_permuted_measured_qubits_scoring_and_best_point(monkeypatch, payload):
    calls = []
    monkeypatch.setattr(worker, "_build_circuit", lambda linear, quadratic, parameters, reps: parameters)

    def sampler(parameters, shots):
        calls.append((parameters, shots))
        raw_counts = [{"001": 2, "011": 2}, {"100": 4}, {"010": 5, "001": 2}][len(calls) - 1]
        return raw_counts, [2, 1, 0], f"task:{len(calls)}"

    def overrun(objective, initial, *, method, options):
        assert method == "COBYLA"
        assert list(initial) == [0.8, 0.4]
        assert options["maxiter"] >= 2
        assert objective(initial) == -0.5  # mean of E(100) = -3 and E(110) = 2
        assert objective([0.3, 0.4]) == 3  # E(001) = 3
        objective([0.9, 0.9])  # must not submit another evaluation

    original = qaoa_core.optimize_parameters
    monkeypatch.setattr(worker, "optimize_parameters", lambda *a: original(*a, minimizer=overrun))
    result = worker.execute(payload, sampler)

    assert result == {
        "schema_version": 1,
        "device_arn": payload["device_arn"],
        "evaluations": [
            {"parameters": [0.8, 0.4], "objective": -0.5, "shots": 4, "task_arn": "task:1"},
            {"parameters": [0.3, 0.4], "objective": 3, "shots": 4, "task_arn": "task:2"},
        ],
        "best_parameters": [0.8, 0.4], "best_objective": -0.5,
        "optimizer_success": False, "optimizer_message": "Maximum evaluation count reached",
        "final_counts": {"010": 5, "100": 2}, "final_shots": 7, "final_task_arn": "task:3",
    }
    assert calls == [((0.8, 0.4), 4), ((0.3, 0.4), 4), ((0.8, 0.4), 7)]
    assert json.loads(json.dumps(result, allow_nan=False)) == result


@pytest.mark.parametrize(("section", "key", "value"), [
    (None, "schema_version", True), (None, "schema_version", 2),
    (None, "device_arn", ""),
    ("config", "reps", True), ("config", "evaluation_shots", 0),
    ("config", "max_evaluations", 2.0), ("config", "initial_parameters", [0.1]),
    ("config", "initial_parameters", [0.1, "0.2"]),
    ("qubo", "linear", []), ("qubo", "linear", [float("nan")]),
    ("qubo", "quadratic", [[0, 1, 2], [0, 1, 3]]),
    ("qubo", "quadratic", [[2, 1, 3]]), ("qubo", "quadratic", [[0, 3, 3]]),
    ("qubo", "offset", float("inf")),
])
def test_invalid_payload_never_samples(payload, section, key, value):
    (payload if section is None else payload[section])[key] = value
    with pytest.raises(ValueError):
        worker.execute(payload, lambda *args: pytest.fail("must not sample malformed input"))


@pytest.mark.parametrize(("counts", "qubits", "message"), [
    ({"100": 4}, [0, 1, 1], "permutation"),
    ({"100": 4}, [0, 1], "permutation"),
    ({"20": 4}, [0, 1, 2], "invalid bitstring"),
    ({"100": True}, [0, 1, 2], "positive integer"),
    ({"100": 3}, [0, 1, 2], "sum to requested shots"),
])
def test_invalid_measurements_fail_closed(monkeypatch, payload, counts, qubits, message):
    monkeypatch.setattr(worker, "_build_circuit", lambda *args: None)
    with pytest.raises(ValueError, match=message):
        worker.execute(payload, lambda circuit, shots: (counts, qubits, None))


@pytest.fixture
def job_environment(monkeypatch, tmp_path, payload):
    (tmp_path / "payload.json").write_text(json.dumps(payload), encoding="utf-8")
    jobs = ModuleType("braket.jobs")
    jobs_data = ModuleType("braket.jobs_data")
    aws = ModuleType("braket.aws")
    monkeypatch.setitem(sys.modules, "braket.jobs", jobs)
    monkeypatch.setitem(sys.modules, "braket.jobs_data", jobs_data)
    monkeypatch.setitem(sys.modules, "braket.aws", aws)
    jobs.get_job_device_arn = lambda: payload["device_arn"]
    jobs.get_hyperparameters = lambda: {"qreduce_partial_s3_uri": "s3://test-bucket/job/partial.json"}
    jobs_data.PersistedJobDataFormat = SimpleNamespace(PLAINTEXT="plaintext")

    def get_input(channel):
        assert channel == "payload"
        return str(tmp_path)

    jobs.get_input_data_dir = get_input
    return jobs, aws


def test_main_no_device_fallback(job_environment):
    jobs, aws = job_environment
    jobs.get_job_device_arn = lambda: "different"
    jobs.save_job_result = lambda *args: pytest.fail("must not save on mismatch")
    aws.AwsDevice = lambda *args: pytest.fail("must not instantiate on mismatch")
    with pytest.raises(ValueError, match="device ARN mismatch"):
        worker.main()


def test_main_device_and_persisted_task_ids(job_environment, monkeypatch, payload):
    jobs, aws = job_environment
    saved = []
    shots_seen = []
    checkpoints = []
    def save_job_result(result, *, data_format):
        assert data_format == "plaintext"
        saved.append(result)

    jobs.save_job_result = save_job_result
    monkeypatch.setattr(worker, "_build_circuit", lambda *args: "native circuit")
    payload["config"]["max_evaluations"] = 1
    (Path(jobs.get_input_data_dir("payload")) / "payload.json").write_text(json.dumps(payload), encoding="utf-8")

    def create_device(arn):
        assert arn == payload["device_arn"]

        def run(circuit, *, shots):
            assert circuit == "native circuit"
            shots_seen.append(shots)
            return SimpleNamespace(
                id=f"task:{len(shots_seen)}",
                result=lambda: SimpleNamespace(measurement_counts={"010": shots}, measured_qubits=[0, 1, 2]),
            )

        def put_object(*, Bucket, Key, Body, ContentType):
            assert (Bucket, Key, ContentType) == ("test-bucket", "job/partial.json", "application/json")
            assert shots_seen == [4]
            checkpoints.append(json.loads(Body))

        return SimpleNamespace(run=run, aws_session=SimpleNamespace(s3_client=SimpleNamespace(put_object=put_object)))

    aws.AwsDevice = create_device
    worker.main()
    assert shots_seen == [4, 7]
    assert saved[0]["evaluations"][0]["task_arn"] == "task:1"
    assert saved[0]["final_task_arn"] == "task:2"
    assert checkpoints[0]["scope"] == "partial_evaluations"
    assert checkpoints[0]["evaluations"] == saved[0]["evaluations"]
    assert "final_counts" not in checkpoints[0]


def test_incremental_checkpoint_survives_final_sampling_failure(monkeypatch, payload):
    monkeypatch.setattr(worker, "_build_circuit", lambda *args: None)
    checkpoints = []
    calls = []

    def sampler(circuit, shots):
        if shots == payload["config"]["final_shots"]:
            raise RuntimeError("sampling interrupted")
        calls.append(shots)
        return {"010": shots}, [0, 1, 2], f"task:{len(calls)}"

    with pytest.raises(RuntimeError, match="interrupted"):
        worker.execute(payload, sampler, checkpoint=checkpoints.append)
    assert len(checkpoints) > 1
    assert [len(row["evaluations"]) for row in checkpoints] == list(range(1, len(calls) + 1))


def test_native_braket_circuit_and_offline_local_simulator(payload):
    devices = pytest.importorskip("braket.devices")
    seen = []
    simulator = devices.LocalSimulator()

    def sampler(circuit, shots):
        assert [int(q) for q in circuit.qubits] == [0, 1, 2]
        seen.append(shots)
        result = simulator.run(circuit, shots=shots).result()
        return result.measurement_counts, result.measured_qubits, None

    payload["config"]["max_evaluations"] = 6
    output = worker.execute(payload, sampler)
    assert 1 <= len(output["evaluations"]) <= 6
    assert seen == [4] * len(output["evaluations"]) + [7]
    assert sum(output["final_counts"].values()) == 7


def test_native_braket_phase_angles_and_layers():
    pytest.importorskip("braket.circuits")
    circuit = worker._build_circuit((-7, -3, -1), {(0, 1): 8}, (0.8, 0.6, 0.4, -0.2), 2)
    instructions = list(circuit.instructions)
    assert [ins.operator.name for ins in instructions[:3]] == ["H"] * 3
    names = ["PhaseShift"] * 3 + ["CPhaseShift"] + ["Rx"] * 3
    assert [ins.operator.name for ins in instructions[3:]] == names * 2
    assert [list(ins.target) for ins in instructions[3:10]] == [[0], [1], [2], [0, 1], [0], [1], [2]]
    assert [ins.operator.angle for ins in instructions[3:]] == pytest.approx([
        0.7, 0.3, 0.1, -0.8, 0.8, 0.8, 0.8,
        0.525, 0.225, 0.075, -0.6, -0.4, -0.4, -0.4,
    ])


def test_ionq_circuit_matches_logical_unitary_up_to_global_phase():
    pytest.importorskip("braket.circuits")
    import numpy as np

    args = ((-7, -3, -1), {(0, 1): 8, (1, 2): 5}, (0.8, 0.6, 0.4, -0.2), 2)
    ideal = worker._build_circuit(*args).to_unitary()
    ionq_circuit = worker._build_circuit(*args, ionq=True)
    assert {ins.operator.name for ins in ionq_circuit.instructions} == {"H", "Rx", "Rz", "CNot"}
    actual = ionq_circuit.to_unitary()
    phase = np.vdot(ideal, actual) / ideal.shape[0]
    assert abs(phase) == pytest.approx(1.0)
    np.testing.assert_allclose(actual, phase * ideal, atol=1e-12)


def test_packaged_entry_is_independent_of_qreduce_and_braket_at_import(tmp_path):
    package = tmp_path / "qreduce_braket_job"
    package.mkdir()
    (package / "__init__.py").touch()
    for path in (worker.__file__, qaoa_core.__file__):
        shutil.copyfile(path, package / Path(path).name)
    subprocess.run(
        [
            sys.executable, "-c",
            (
                "import sys; from qreduce_braket_job.aws_braket_worker import execute, main; "
                "assert callable(execute) and callable(main); "
                "assert 'qreduce' not in sys.modules and 'braket' not in sys.modules"
            ),
        ],
        cwd=tmp_path, check=True,
    )