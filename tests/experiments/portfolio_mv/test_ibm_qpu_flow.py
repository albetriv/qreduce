"""Exercise Portfolio MV IBM QPU submission and recovery with a fake client."""

import json
from dataclasses import replace

import pytest

from qreduce.experiments import runner
from qreduce.experiments.portfolio_mv import __main__ as cli
from qreduce.experiments.portfolio_mv import execution
from qreduce.experiments.portfolio_mv.execution import run_portfolio_experiment
from qreduce.experiments.portfolio_mv.inputs import default_reduction_policy

RUN = "ibm-test"
SOLVER = "ibm_cloud_qpu"
DEVICE = "ibm_test_device"
SHOTS = 23
JOB = "mock-job-1"


@pytest.fixture
def cloud(monkeypatch, tmp_path):
    pytest.importorskip("qiskit")
    from qreduce.solving.mwis import ibm_cloud_qpu_backend as backend

    journal = tmp_path / ".ibm-qpu-jobs" / f"{RUN}.sqlite3"
    state = {"calls": [], "expire": False, "uncertain": False}

    class Client:
        def prepare(self, device, logical_circuit, shots):
            assert device == DEVICE and shots == SHOTS
            state["width"] = logical_circuit.num_clbits
            state["calls"].append("prepare")
            return logical_circuit

        def submit(self, device, qpy_bytes, shots, *, deadline, correlation_id):
            assert device == DEVICE and shots == SHOTS and qpy_bytes and correlation_id
            assert deadline is not None and journal.is_file()
            state["calls"].append("submit")
            state["correlation_id"] = correlation_id
            if state["uncertain"]:
                raise ConnectionError("response lost")
            return JOB

        def verify(self, device, job_id, timeout, *, correlation_id):
            assert device == DEVICE and 0 < timeout <= 12.5
            assert correlation_id == state["correlation_id"]
            state["calls"].append("verify")
            return job_id == JOB

        def recover(self, device, job_id, timeout, *, correlation_id):
            assert device == DEVICE and job_id == JOB
            assert correlation_id == state["correlation_id"]
            assert journal.is_file()
            state["calls"].append("recover")
            state["timeout"] = timeout
            if state["expire"]:
                raise TimeoutError
            # The six-asset default graph is edgeless. Three retained assets
            # satisfy the target domain size; asymmetric bits check ordering.
            return {"111".zfill(state["width"]): SHOTS}

    def factory():
        return Client()

    def cli_run(*args, **kwargs):
        state["run"] = run_portfolio_experiment(*args, **kwargs, ibm_client_factory=factory)
        return state["run"]

    monkeypatch.setattr(execution, "run_portfolio_experiment", cli_run)
    def inject_recovery_client():
        adapter = backend.IBMCloudQPUMISBackend
        monkeypatch.setattr(
            backend, "IBMCloudQPUMISBackend",
            lambda *, journal_path: adapter(journal_path=journal_path, client_factory=factory),
        )

    state["inject_recovery_client"] = inject_recovery_client
    return state, journal


def _recover(args):
    return cli.main(["--action", "recover", "--provider", "ibm", *args])


def _start(monkeypatch, tmp_path):
    monkeypatch.setattr("sys.argv", [
        "portfolio_mv", "--run-id", RUN, "--output-root", str(tmp_path), "--asset-count", "6",
        "--max-reduction-rounds", "1", "--mis-solver-id", SOLVER, "--ibm-device", DEVICE, "--ibm-shots", str(SHOTS),
        "--ibm-wait-timeout-seconds", "20", "--ibm-qaoa-maxiter", "2", "--confirm-remote-submit",
    ])
    return cli.main()


def test_cli_submission_and_read_only_recovery(cloud, monkeypatch, tmp_path, capsys):
    state, journal = cloud
    assert _start(monkeypatch, tmp_path) == 0
    assert state["run"].result.run_result.run_status.value == "success"
    assert state["calls"] == ["prepare", "submit", "recover"] * 3
    assert 0 < state["timeout"] <= 20
    assert capsys.readouterr().out.strip() == str(tmp_path / RUN)
    config = json.loads((tmp_path / RUN / "config_used.json").read_text())
    assert config["mis_execution"]["requested_device_id"] == DEVICE
    assert config["mis_execution"]["provider_parameters"] == {
        "shots": SHOTS, "qaoa_reps": 2, "qaoa_maxiter": 2,
    }
    assert config["mis_execution"]["random_seed"] is None

    raw_journal = journal.read_bytes()
    state["inject_recovery_client"]()
    monkeypatch.setattr("sys.argv", [
        "portfolio_mv", "--action", "recover", "--provider", "ibm", "--run-id", RUN, "--output-root", str(tmp_path),
        "--ibm-wait-timeout-seconds", "0",
    ])
    assert cli.main() == 0
    recovered = json.loads(capsys.readouterr().out)
    assert recovered["job_id"] == JOB
    assert recovered["samples"][0]["delta"] == [1, 1, 1] + [0] * (state["width"] - 3)
    assert state["calls"] == ["prepare", "submit", "recover"] * 3 + ["recover"]
    assert state["timeout"] is None
    assert journal.read_bytes() == raw_journal


def test_timeout_and_failed_publication_leave_job_recoverable(cloud, monkeypatch, tmp_path, capsys):
    state, journal = cloud
    state["expire"] = True

    def fail_publication(*args, **kwargs):
        raise OSError("publication failed")

    monkeypatch.setattr(runner, "_write_artifacts", fail_publication)
    assert _start(monkeypatch, tmp_path) == 1
    assert "publication failed" in capsys.readouterr().err
    assert not (tmp_path / RUN).exists()
    assert journal.is_file()

    args = ["--run-id", RUN, "--ibm-round-index", "0", "--ibm-journal", str(journal), "--ibm-evaluation-index", "0"]
    state["inject_recovery_client"]()
    assert _recover(args) == 1
    assert json.loads(capsys.readouterr().err)["job_id"] == JOB
    state["expire"] = False
    assert _recover(args) == 0
    assert json.loads(capsys.readouterr().out)["job_id"] == JOB
    assert state["calls"].count("submit") == 1


def test_reconcile_uncertain_send_then_recover(cloud, monkeypatch, tmp_path, capsys):
    state, journal = cloud
    state["uncertain"] = True
    assert _start(monkeypatch, tmp_path) == 0
    capsys.readouterr()
    state["inject_recovery_client"]()
    args = ["--run-id", RUN, "--ibm-journal", str(journal), "--ibm-wait-timeout-seconds", "12.5",
            "--ibm-evaluation-index", "0"]
    assert _recover(args) == 1
    assert json.loads(capsys.readouterr().err)["correlation_id"] == state["correlation_id"]
    assert state["calls"] == ["prepare", "submit"]
    assert _recover([*args, "--ibm-reconcile-job-id", JOB]) == 0
    assert json.loads(capsys.readouterr().out)["job_id"] == JOB
    assert state["calls"] == ["prepare", "submit", "verify"]
    assert _recover(args) == 0
    assert json.loads(capsys.readouterr().out)["job_id"] == JOB
    assert state["calls"] == ["prepare", "submit", "verify", "recover"]


@pytest.mark.parametrize("options", [
    ["--mis-solver-id", SOLVER],
    ["--mis-solver-id", SOLVER, "--ibm-device", "  "],
    ["--mis-solver-id", SOLVER, "--ibm-device", DEVICE, "--max-reduction-rounds", "0"],
    ["--mis-solver-id", SOLVER, "--ibm-device", DEVICE, "--ibm-seed", "7"],
    ["--mis-solver-id", SOLVER, "--ibm-device", DEVICE, "--ibm-shots", "100001"],
    ["--mis-solver-id", SOLVER, "--ibm-device", DEVICE, "--ibm-wait-timeout-seconds", "nan"],
    ["--mis-solver-id", SOLVER, "--ibm-device", DEVICE, "--ibm-wait-timeout-seconds", "-1"],
    ["--ibm-device", DEVICE],
    ["--mis-solver-id", "ibm_local_simulator", "--ibm-wait-timeout-seconds", "1"],
])
def test_invalid_qpu_cli_arguments(monkeypatch, options):
    cloud = ["--confirm-remote-submit"] if SOLVER in options else []
    rounds = [] if "--max-reduction-rounds" in options else ["--max-reduction-rounds", "1"]
    monkeypatch.setattr("sys.argv", ["portfolio_mv", "--run-id", RUN, *rounds, *cloud, *options])
    monkeypatch.setattr(execution, "run_portfolio_experiment", lambda **kwargs: pytest.fail("unexpected execution"))
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2


def test_api_rejects_qpu_in_classical_baseline(tmp_path):
    policy = replace(default_reduction_policy(6), max_reduction_rounds=0)
    with pytest.raises(ValueError, match="requires active reduction"):
        run_portfolio_experiment(
            RUN, output_root=tmp_path, asset_count=6, reduction_policy=policy,
            mis_solver_id=SOLVER, ibm_device=DEVICE, ibm_qaoa_maxiter=2,
        )


def test_recovery_missing_run_is_read_only(tmp_path, capsys):
    root = tmp_path / "absent"
    assert _recover(["--run-id", RUN, "--output-root", str(root)]) == 1
    assert not root.exists()
    assert "journal" in capsys.readouterr().err.lower()


def test_reconcile_dispatch_does_not_wait_for_results(monkeypatch, tmp_path, capsys):
    from qreduce.solving.mwis import ibm_cloud_qpu_backend

    journal = tmp_path / "alt.sqlite3"

    class Adapter:
        def __init__(self, *, journal_path):
            assert journal_path == journal

        def reconcile(self, run_id, round_index, job_id, *, timeout):
            assert (run_id, round_index, job_id, timeout) == (RUN, 2, JOB, 12.5)
            return {"job_id": job_id}

    monkeypatch.setattr(ibm_cloud_qpu_backend, "IBMCloudQPUMISBackend", Adapter)
    assert _recover([
        "--run-id", RUN, "--ibm-round-index", "2", "--ibm-journal", str(journal),
        "--ibm-reconcile-job-id", JOB, "--ibm-wait-timeout-seconds", "12.5",
    ]) == 0
    assert json.loads(capsys.readouterr().out) == {"job_id": JOB}