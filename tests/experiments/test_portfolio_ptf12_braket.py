"""Exercise standalone Braket PTF12 generation and recovery without AWS."""

from types import SimpleNamespace

import pytest

from qreduce.experiments.artifacts import load_experiment_run
from qreduce.experiments.portfolio_mv.braket_ptf12 import (
    _check_target,
    braket_main,
    build_braket_ptf12_inputs,
    run_ptf12_braket,
)
from qreduce.notebooks.portfolio_mv_braket import load_braket_ptf12
from qreduce.solving.mwis.aws_braket_backend import SV1_ARN, qaoa_config

ARN_PREFIX = "arn:aws:braket:us-east-1:123456789012:"
JOB_ARN = ARN_PREFIX + "job/test"


class FakeClient:
    options = SimpleNamespace(
        device_arn=SV1_ARN, instance_type="ml.m5.large", max_runtime_seconds=600
    )

    def __init__(self):
        self.payload = None
        self.submissions = 0
        self.recoveries = 0
        self.complete = False

    def preflight(self, *, qubit_count, shots):
        assert qubit_count == 12
        assert shots == (8, 32)
        return {"device_type": "SIMULATOR"}

    def submit(self, payload):
        self.payload = payload
        self.submissions += 1
        return JOB_ARN

    def recover(self, *, payload):
        assert payload == self.payload
        self.recoveries += 1
        return JOB_ARN

    def state(self, arn):
        assert arn == JOB_ARN
        return "COMPLETED" if self.complete else "RUNNING"

    def describe_job(self, arn):
        assert arn == JOB_ARN
        return {
            "job_state": "COMPLETED",
            "device_arn": SV1_ARN,
            "device_type": "SIMULATOR",
        }

    def result(self, arn):
        assert arn == JOB_ARN
        initial = self.payload["config"]["initial_parameters"]
        return {
            "schema_version": 1,
            "device_arn": SV1_ARN,
            "evaluations": [
                {
                    "parameters": initial,
                    "objective": -1.0,
                    "shots": 8,
                    "task_arn": ARN_PREFIX + "quantum-task/iteration",
                }
            ],
            "best_parameters": initial,
            "best_objective": -1.0,
            "optimizer_success": False,
            "optimizer_message": "fake",
            "final_counts": {"111101101111": 32},
            "final_shots": 32,
            "final_task_arn": ARN_PREFIX + "quantum-task/final",
        }


def test_saved_references_preserve_historical_braket_identity():
    _, _, resolved, metadata, identity = build_braket_ptf12_inputs(
        "test", SV1_ARN, qaoa_config(1, 4, 8, 32), 60
    )
    assert resolved.reduction.candidate_domain_max_items == 7
    assert resolved.classical_solve.classical_solver_id == "cplex"
    assert metadata["generation_policy"]["random_seed"] == 42
    assert identity.problem_sha256 == "6b6809864511b4d5f562af9d0b0b4fbf124640243c2c36e663e50bf4c391df37"
    assert identity.graph_sha256 == "cb5c00431e8c548ae77a97c3a6f8ec406bad6b2a67dba99026d95f93b4a2f530"
    assert identity.qubo_sha256 == "7ae0291ab3ea4678220b0fd2ef7cf9f06bd16f25b0fe0e29b58780218ef3c415"


def test_cli_uses_sdk_defaults_without_resource_flags(monkeypatch, capsys):
    from qreduce.solving.mwis.aws_braket_client import BraketJobClient

    def preflight(client, *, qubit_count, shots):
        assert client.options.role_arn is None and client.options.bucket is None
        assert qubit_count == 12 and shots == (128, 1024)
        return {"bucket_verified": False}

    monkeypatch.setattr(BraketJobClient, "preflight", preflight)
    args = ["--run-id", "sv1_preflight", "--device-arn", SV1_ARN, "--region", "us-east-1",
            "--reps", "1", "--max-evaluations", "12", "--evaluation-shots", "128",
            "--final-shots", "1024", "--local-wait-seconds", "180", "--remote-runtime-seconds", "600"]
    assert braket_main(["preflight", *args]) == 0
    assert '"bucket_verified": false' in capsys.readouterr().out
    for flag in ("--role-arn", "--bucket"):
        with pytest.raises(SystemExit) as error:
            braket_main(["preflight", *args, flag, "unused"])
        assert error.value.code == 2
        assert f"unrecognized arguments: {flag}" in capsys.readouterr().err


def test_missing_references_block_submission(tmp_path):
    from qreduce.experiments.artifacts import ExperimentArtifactError

    client = FakeClient()
    with pytest.raises(ExperimentArtifactError, match="ptf_12_reduce_aer"):
        run_ptf12_braket(
            output_root=tmp_path, run_id="missing_refs", client=client,
            config=qaoa_config(1, 4, 8, 32), local_wait_seconds=60,
            reference_root=tmp_path,
        )
    assert client.submissions == 0


def test_timeout_then_recover_and_validate_offline(tmp_path):
    pytest.importorskip("cplex")
    client = FakeClient()
    common = {
        "output_root": tmp_path,
        "client": client,
        "config": qaoa_config(1, 4, 8, 32),
        "needs_sdk": False,
    }
    first = run_ptf12_braket(**common, run_id="sv1_timeout", local_wait_seconds=0.05)
    assert (
        first.result.run_result.terminal_reason == "mis_execution_time_limit_exhausted"
    )
    assert (
        load_experiment_run(first.run_directory).manifest["aws_braket"]["job_arn"]
        == JOB_ARN
    )
    client.complete = True
    completed = run_ptf12_braket(
        **common, run_id="sv1_recovered", local_wait_seconds=60, resume=True
    )
    assert client.submissions == client.recoveries == 1
    assert completed.result.run_result.run_status == "success"
    assert completed.result.run_result.postcheck_status == "passed"
    view = load_braket_ptf12(tmp_path, "sv1_recovered", device_type="SIMULATOR")
    assert view.status == "validato", view.message
    qpu = "arn:aws:braket:us-east-1::device/qpu/example/device"
    *_, identity = build_braket_ptf12_inputs("qpu", qpu, common["config"], 60)
    _check_target(qpu, common["config"], identity, completed.run_directory, None)
    with pytest.raises(ValueError, match="--qpu-budget-note"):
        _check_target(qpu, qaoa_config(1, 5, 8, 32), identity, completed.run_directory, None)


@pytest.mark.parametrize("valid_checkpoint", [True, False])
def test_poll_failure_then_recover_cancelled_checkpoint(tmp_path, valid_checkpoint):
    from hashlib import sha256

    from qreduce.solving.mwis.aws_braket_client import _json_bytes

    client = FakeClient()
    cancelled = False

    def state(arn):
        assert arn == JOB_ARN
        if cancelled:
            return "CANCELLED"
        raise ConnectionError("sensitive endpoint returned by SDK")

    def partial(arn):
        assert arn == JOB_ARN
        return {
            "scope": "partial_evaluations",
            "schema_version": 1,
            "device_arn": SV1_ARN,
            "payload_sha256": sha256(_json_bytes(client.payload)).hexdigest() if valid_checkpoint else "wrong",
            "evaluations": client.result(arn)["evaluations"],
        }

    client.state = state
    client.partial_evaluations = partial
    common = {
        "output_root": tmp_path,
        "client": client,
        "config": qaoa_config(1, 4, 8, 32),
        "needs_sdk": False,
        "local_wait_seconds": 5,
    }
    first = run_ptf12_braket(**common, run_id="sv1_poll_failed")
    saved = load_experiment_run(first.run_directory)
    assert saved.manifest["aws_braket"]["poll_error_category"] == "AWS connection failed"
    assert "sensitive endpoint" not in (first.run_directory / "round_00_result.json").read_text()
    cancelled = True
    recovered = run_ptf12_braket(**common, run_id="sv1_cancelled", resume=True)
    assert client.submissions == client.recoveries == 1
    assert recovered.result.run_result.run_status == "failed"
    run = load_braket_ptf12(tmp_path, "sv1_cancelled", device_type="SIMULATOR")
    assert run.status == "incompleto" and run.view is None
    assert run.metadata["job_state"] == "CANCELLED"
    assert "result" not in run.metadata
    if valid_checkpoint:
        assert run.metadata["partial_evaluations"] == client.result(JOB_ARN)["evaluations"]
    else:
        assert "partial_evaluations" not in run.metadata
        assert run.metadata["partial_diagnostic"] == "Invalid Braket partial checkpoint."


def test_qpu_rejected_without_sv1(tmp_path):
    client = FakeClient()
    client.options = SimpleNamespace(
        device_arn="arn:aws:braket:us-east-1::device/qpu/example/device"
    )
    with pytest.raises(ValueError, match="completed PTF12 SV1"):
        run_ptf12_braket(
            output_root=tmp_path,
            run_id="qpu",
            client=client,
            config=qaoa_config(1, 4, 8, 32),
            local_wait_seconds=60,
        )
    assert client.submissions == 0
