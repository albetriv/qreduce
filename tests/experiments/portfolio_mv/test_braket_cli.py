"""Exercise the shared Portfolio MV CLI without submitting or retrieving AWS jobs."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from qreduce.experiments.portfolio_mv import braket, execution
from qreduce.experiments.portfolio_mv.__main__ import main
from qreduce.solving.mwis.aws_braket_backend import SV1_ARN
from qreduce.status import RunStatus

SOLVER = "aws_braket_hybrid"
JOB = "arn:aws:braket:us-east-1:123456789012:job/mv"
LOCATOR = [
    "--braket-device-arn",
    SV1_ARN,
    "--braket-region",
    "us-east-1",
    "--braket-remote-runtime-seconds",
    "600",
]
WORKLOAD = [
    "--asset-count",
    "12",
    "--braket-local-wait-seconds",
    "30",
    "--braket-reps",
    "1",
    "--braket-max-evaluations",
    "4",
    "--braket-evaluation-shots",
    "8",
    "--braket-final-shots",
    "32",
]


@pytest.mark.parametrize(
    "solver,options",
    [
        (SOLVER, [*LOCATOR, *WORKLOAD]),
        ("ibm_cloud_qpu", ["--ibm-device", "test", "--ibm-qaoa-maxiter", "1"]),
        ("pasqal_cloud_emulator", ["--pasqal-emulator-service", "emu_free"]),
    ],
)
def test_remote_solvers_require_consent(solver, options, monkeypatch, capsys):
    def unexpected_execution(*args, **kwargs):
        pytest.fail("Remote execution reached without consent")

    monkeypatch.setattr(braket, "execute_braket", unexpected_execution)
    monkeypatch.setattr(execution, "run_portfolio_experiment", unexpected_execution)
    with pytest.raises(SystemExit) as exc:
        main(["--run-id", "remote", "--max-reduction-rounds", "1", "--mis-solver-id", solver, *options])
    assert exc.value.code == 2
    assert "--confirm-remote-submit" in capsys.readouterr().err


@pytest.mark.parametrize(
    "device,kind",
    [
        (SV1_ARN, "SIMULATOR"),
        ("arn:aws:braket:us-east-1::device/qpu/ionq/Forte-Enterprise-1", "QPU"),
    ],
)
def test_braket_preflight_is_read_only_without_run_id(
    device, kind, monkeypatch, tmp_path, capsys
):
    def preflight(client, *, qubit_count, shots):
        assert client.options.device_arn == device
        assert client.options.role_arn is None and client.options.bucket is None
        assert qubit_count == 12 and shots == (8, 32)
        return {"device_type": kind}

    def no_submit(*args, **kwargs):
        pytest.fail("Preflight must not submit or invoke the experiment runner")

    monkeypatch.setattr(braket.BraketJobClient, "preflight", preflight)
    monkeypatch.setattr(braket.BraketJobClient, "submit", no_submit)
    monkeypatch.setattr(braket, "run_experiment", no_submit)
    monkeypatch.chdir(tmp_path)
    assert (
        main(
            [
                "--action",
                "preflight",
                "--max-reduction-rounds", "1",
                "--mis-solver-id",
                SOLVER,
                "--braket-device-arn",
                device,
                *LOCATOR[2:],
                *WORKLOAD,
            ]
        )
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert report["first_round_qubit_count"] == report["asset_count"] == 12
    assert report["aws"]["device_type"] == kind
    assert not list(tmp_path.iterdir())


def test_braket_confirmed_run_and_recovery_use_same_config(monkeypatch, tmp_path):
    backends = []

    def simulate_run(*args, output_root, mis_solver_registry, **kwargs):
        identity = args[3].run_identity.run_id
        backends.append(mis_solver_registry.create(SOLVER))
        (output_root / identity).mkdir()
        return SimpleNamespace(
            result=SimpleNamespace(
                run_result=SimpleNamespace(run_status=RunStatus.SUCCESS)
            ),
            run_directory=output_root / identity,
        )

    def no_submit(*args, **kwargs):
        pytest.fail("Only simulated experiment execution is permitted")

    monkeypatch.setattr(braket, "run_experiment", simulate_run)
    monkeypatch.setattr(braket.BraketJobClient, "submit", no_submit)
    common = [
        "--run-id",
        "bound",
        "--output-root",
        str(tmp_path),
        *LOCATOR,
        *WORKLOAD,
        "--max-reduction-rounds",
        "2",
        "--classical-time-limit-seconds",
        "8",
        "--model-export",
    ]
    assert (
        main(
            [
                "--action",
                "run",
                "--mis-solver-id",
                SOLVER,
                "--confirm-remote-submit",
                *common,
            ]
        )
        == 0
    )
    assert main(["--action", "recover", "--provider", "braket", *common]) == 0
    assert [backend.resume for backend in backends] == [False, True]
    assert (tmp_path / "bound_recovered").exists()
    assert (
        main(
            [
                "--action",
                "recover",
                "--provider",
                "braket",
                "--braket-publish-run-id",
                "mismatch",
                "--correlation-threshold",
                "0.5",
                *common,
            ]
        )
        == 1
    )
    assert len(backends) == 2
    assert not (tmp_path / "mismatch").exists()


def test_braket_cancel_cancels_only_correlated_job(monkeypatch, tmp_path):
    called = []

    def recover(client):
        assert (
            client.options.journal_path
            == Path(tmp_path) / ".braket-jobs/run/round-2.sqlite3"
        )
        called.append("recover")
        return JOB

    def cancel(client, arn):
        assert called == ["recover"]
        assert arn == JOB
        called.append("cancel")
        return "CANCELLING"

    monkeypatch.setattr(braket.BraketJobClient, "recover", recover)
    monkeypatch.setattr(braket.BraketJobClient, "cancel", cancel)
    prefix = [
        "--action",
        "cancel",
        "--provider",
        "braket",
        "--run-id",
        "run",
        "--output-root",
        str(tmp_path),
        *LOCATOR,
    ]
    with pytest.raises(SystemExit) as exc:
        main(prefix)
    assert exc.value.code == 2
    assert called == []
    assert main([*prefix, "--braket-round-index", "2"]) == 0
    assert called == ["recover", "cancel"]
    assert not list(tmp_path.iterdir())
