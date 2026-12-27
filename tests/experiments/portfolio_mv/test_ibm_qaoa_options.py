"""Portfolio MV IBM variational configuration and recovery options."""

import pytest

from qreduce.experiments.cli import parse_args
from qreduce.experiments.portfolio_mv.__main__ import main
from qreduce.experiments.portfolio_mv.inputs import build_synthetic_portfolio_inputs


def test_local_defaults_and_overrides():
    default = build_synthetic_portfolio_inputs("default", mis_solver_id="ibm_local_simulator")
    assert default.config.mis_execution.provider_parameters == {
        "shots": 100, "qaoa_reps": 2, "qaoa_maxiter": 100,
    }
    custom = build_synthetic_portfolio_inputs(
        "custom", mis_solver_id="ibm_local_simulator", ibm_shots=23, ibm_seed=5,
        ibm_qaoa_reps=3, ibm_qaoa_maxiter=40,
    )
    assert custom.config.mis_execution.provider_parameters == {
        "shots": 23, "qaoa_reps": 3, "qaoa_maxiter": 40,
    }
    assert custom.config.mis_execution.random_seed == 5


@pytest.mark.parametrize("name,value", [("ibm_qaoa_reps", 0), ("ibm_qaoa_maxiter", -1), ("ibm_qaoa_reps", True)])
def test_invalid_api_values(name, value):
    with pytest.raises(ValueError, match=name):
        build_synthetic_portfolio_inputs("invalid", mis_solver_id="ibm_local_simulator", **{name: value})


def test_cloud_defaults_and_overrides():
    cloud = build_synthetic_portfolio_inputs(
        "cloud", mis_solver_id="ibm_cloud_qpu", ibm_device="device", ibm_qaoa_maxiter=10,
    )
    assert cloud.config.mis_execution.provider_parameters == {
        "shots": 1024, "qaoa_reps": 2, "qaoa_maxiter": 10,
    }
    custom = build_synthetic_portfolio_inputs(
        "custom", mis_solver_id="ibm_cloud_qpu", ibm_device="device",
        ibm_shots=50, ibm_qaoa_reps=3, ibm_qaoa_maxiter=1,
    )
    assert custom.config.mis_execution.provider_parameters == {
        "shots": 50, "qaoa_reps": 3, "qaoa_maxiter": 1,
    }


@pytest.mark.parametrize("maxiter", [None, 0, -1, True, 1.5, "2"])
def test_cloud_requires_positive_explicit_maxiter(maxiter):
    with pytest.raises(ValueError, match="ibm_qaoa_maxiter"):
        build_synthetic_portfolio_inputs(
            "cloud", mis_solver_id="ibm_cloud_qpu", ibm_device="device",
            ibm_qaoa_maxiter=maxiter,
        )


@pytest.mark.parametrize("reps", [0, -1, True, 1.5, "2"])
def test_cloud_rejects_invalid_depth(reps):
    with pytest.raises(ValueError, match="ibm_qaoa_reps"):
        build_synthetic_portfolio_inputs(
            "cloud", mis_solver_id="ibm_cloud_qpu", ibm_device="device",
            ibm_qaoa_maxiter=1, ibm_qaoa_reps=reps,
        )


@pytest.mark.parametrize("options", [[], ["--ibm-qaoa-maxiter", "0"], ["--ibm-qaoa-maxiter", "-1"]])
def test_cloud_cli_requires_positive_maxiter(options):
    with pytest.raises(SystemExit):
        parse_args("portfolio_mv", [
            "--run-id", "cloud", "--max-reduction-rounds", "1", "--mis-solver-id", "ibm_cloud_qpu", "--ibm-device", "device",
            "--confirm-remote-submit", *options,
        ])


def test_cloud_cli_accepts_variational_options():
    args = parse_args("portfolio_mv", [
        "--run-id", "cloud", "--max-reduction-rounds", "1", "--mis-solver-id", "ibm_cloud_qpu", "--ibm-device", "device",
        "--ibm-qaoa-maxiter", "1", "--ibm-qaoa-reps", "3", "--confirm-remote-submit",
    ])
    assert (args.ibm_qaoa_reps, args.ibm_qaoa_maxiter) == (3, 1)


def test_cli_parsing_and_validation():
    options = ["--run-id", "test", "--ibm-qaoa-reps", "3", "--ibm-qaoa-maxiter", "42"]
    args = parse_args("portfolio_mv", [*options, "--max-reduction-rounds", "1", "--mis-solver-id", "ibm_local_simulator"])
    assert (args.ibm_qaoa_reps, args.ibm_qaoa_maxiter) == (3, 42)
    with pytest.raises(SystemExit):
        parse_args("portfolio_mv", [*options, "--max-reduction-rounds", "1", "--mis-solver-id", "dwave_simulated_annealing"])


@pytest.mark.parametrize("solver,extra,shots", [
    ("ibm_local_simulator", {}, 100),
    ("ibm_cloud_qpu", {"ibm_device": "device"}, 1024),
])
def test_execution_propagates_to_runner(monkeypatch, solver, extra, shots):
    from qreduce.experiments.portfolio_mv import execution

    monkeypatch.setattr(execution, "run_experiment", lambda *args, **kwargs: args[3])
    config = execution.run_portfolio_experiment(
        "test", mis_solver_id=solver, ibm_qaoa_reps=4, ibm_qaoa_maxiter=25, **extra,
    )
    assert config.mis_execution.provider_parameters == {
        "shots": shots, "qaoa_reps": 4, "qaoa_maxiter": 25,
    }


@pytest.mark.parametrize("selection,expected", [
    ([], {}),
    (["--ibm-evaluation-index", "0"], {"submission_id": "eval:0"}),
    (["--ibm-evaluation-index", "12"], {"submission_id": "eval:12"}),
    (["--ibm-final"], {"submission_id": "final"}),
])
@pytest.mark.parametrize("reconcile", [False, True])
def test_recovery_selection(monkeypatch, tmp_path, capsys, selection, expected, reconcile):
    from qreduce.solving.mwis import ibm_cloud_qpu_backend

    calls = []

    class Backend:
        def __init__(self, *, journal_path):
            assert journal_path == tmp_path / "journal.sqlite3"

        def recover(self, *args, **kwargs):
            calls.append(("recover", args, kwargs))
            return {"status": "recovered"}

        def reconcile(self, *args, **kwargs):
            calls.append(("reconcile", args, kwargs))
            return {"status": "reconciled"}

    monkeypatch.setattr(ibm_cloud_qpu_backend, "IBMCloudQPUMISBackend", Backend)
    argv = [
        "--run-id", "test", "--ibm-round-index", "2", "--ibm-journal", str(tmp_path / "journal.sqlite3"),
        "--ibm-wait-timeout-seconds", "0", *selection,
    ]
    if reconcile:
        argv += ["--ibm-reconcile-job-id", "job-123"]
    assert main(["--action", "recover", "--provider", "ibm", *argv]) == 0
    assert calls == [(
        "reconcile" if reconcile else "recover",
        ("test", 2, "job-123") if reconcile else ("test", 2),
        {"timeout": None, **expected},
    )]
    assert '"status"' in capsys.readouterr().out


@pytest.mark.parametrize("selection", [
    ["--ibm-evaluation-index", "-1"],
    ["--ibm-evaluation-index", "1.5"],
    ["--ibm-evaluation-index", "abc"],
    ["--ibm-evaluation-index", "0", "--ibm-final"],
])
def test_recovery_rejects_invalid_selection(monkeypatch, selection):
    from qreduce.solving.mwis import ibm_cloud_qpu_backend

    def unexpected_backend(**kwargs):
        pytest.fail("invalid selection must be rejected before constructing the backend")

    monkeypatch.setattr(ibm_cloud_qpu_backend, "IBMCloudQPUMISBackend", unexpected_backend)
    with pytest.raises(SystemExit) as exc:
        main(["--action", "recover", "--provider", "ibm", "--run-id", "test", *selection])
    assert exc.value.code == 2