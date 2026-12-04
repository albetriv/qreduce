"""Exercise Sharpe CLI and both Python entry points without cloud access."""

import json
import sys
from dataclasses import replace

import pytest

from qreduce.experiments import runner
from qreduce.experiments.portfolio_sr import (
    SharpeBraketOptions,
    build_sharpe_portfolio_inputs,
    run_sharpe_portfolio_experiment,
    run_sharpe_portfolio_from_inputs,
)
from qreduce.experiments.portfolio_sr import __main__ as cli
from qreduce.experiments.portfolio_sr import braket as aws
from qreduce.experiments.portfolio_sr.execution import _build_mis_execution_options
from qreduce.experiments.portfolio_sr.inputs import default_reduction_policy
from qreduce.solving.mwis import builtin_mis_solver_registry
from qreduce.solving.mwis.aws_braket_backend import SV1_ARN
from qreduce.solving.solver_ids import BuiltinMISSolverId as Solver


@pytest.fixture
def prices(tmp_path):
    path = tmp_path / "prices.csv"
    rows = ["Societa;Ticker Yahoo;Settore;Data;Open;High;Low;Close;Volume;Adjusted Close;Currency"]
    for symbol, values in (("AAA", (100, 103, 104, 110)), ("BBB", (100, 101, 109, 112))):
        for day, close in enumerate(values, 1):
            rows.append(f"{symbol};{symbol};Tech;{day:02}/01/2020;{close};{close};{close};{close};1;{close};USD")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


class ReachedBackend(Exception):
    """Stop before the backend can make any network calls."""


@pytest.mark.parametrize(("option", "value"), [
    ("mis_solver_id", Solver.DWAVE_SIMULATED_ANNEALING),
    ("mis_num_reads", 10), ("mis_num_reads", -1),
    ("mis_num_sweeps", 10), ("mis_num_sweeps", -1),
    ("mis_embedding_profile", "none"), ("mis_chain_strength", 0.75),
    ("ibm_shots", 100), ("ibm_shots", -1), ("ibm_seed", 0),
    ("ibm_qaoa_reps", 1), ("ibm_qaoa_maxiter", 1),
    ("ibm_device", "ibm_test"), ("ibm_wait_timeout_seconds", 1),
    ("pasqal_shots", 100), ("pasqal_shots", -1),
    ("pasqal_emulator_service", "emu_free"),
])
def test_baseline_rejects_mis_options(option, value, capsys):
    flag = "--" + option.replace("_", "-")
    parser = cli._build_parser()
    args = parser.parse_args(["--run-id", "test", "--max-reduction-rounds", "0", flag, str(value)])
    with pytest.raises(SystemExit) as error:
        cli._validate_args(parser, args)
    assert error.value.code == 2
    assert f"{flag}: requires active reduction" in capsys.readouterr().err
    with pytest.raises(ValueError, match=f"{flag}: requires active reduction"):
        _build_mis_execution_options(rounds=0, **{option: value})


@pytest.mark.parametrize("surface", ["cli", "api", "inputs"])
@pytest.mark.parametrize(("solver", "options", "parameters"), [
    (Solver.DWAVE_SIMULATED_ANNEALING, {"mis_num_reads": 9, "mis_num_sweeps": 41},
     {"num_reads": 9, "num_sweeps": 41}),
    (Solver.IBM_LOCAL_SIMULATOR, {"ibm_shots": 13, "ibm_seed": 0, "ibm_qaoa_reps": 3, "ibm_qaoa_maxiter": 9},
     {"shots": 13, "qaoa_reps": 3, "qaoa_maxiter": 9}),
    (Solver.IBM_CLOUD_QPU, {"ibm_device": "ibm_test", "ibm_qaoa_maxiter": 7, "ibm_wait_timeout_seconds": 11},
     {"shots": 1024, "qaoa_maxiter": 7}),
    (Solver.PASQAL_LOCAL, {"pasqal_shots": 10}, {"shots": 10}),
    (Solver.PASQAL_CLOUD_EMULATOR, {"pasqal_shots": 12, "pasqal_emulator_service": "emu_free"}, {"shots": 12}),
])
def test_routes_to_catalog_solver(surface, solver, options, parameters, prices, tmp_path, monkeypatch, capsys):
    output = tmp_path / "out"
    observed = []

    def inspect_pipeline(_problem, _adapter, config, *, mis_solver_registry, **_kwargs):
        backend = (mis_solver_registry or builtin_mis_solver_registry()).create(config.mis_solver_id)
        assert config.mis_solver_id == solver
        assert backend.backend_id == {
            Solver.DWAVE_SIMULATED_ANNEALING: "simulated_annealing",
            Solver.IBM_LOCAL_SIMULATOR: "local_simulator",
            Solver.IBM_CLOUD_QPU: "cloud_qpu",
        }.get(solver, solver)
        execution = config.mis_execution
        assert dict(execution.provider_parameters) == parameters
        if solver == Solver.IBM_LOCAL_SIMULATOR:
            assert execution.random_seed == 0
        if solver == Solver.IBM_CLOUD_QPU:
            assert execution.requested_device_id == "ibm_test"
            assert execution.execution_time_limit_seconds == 11
            assert execution.random_seed is None
            assert backend.journal_path == output / ".ibm-qpu-jobs" / "test.sqlite3"
        if solver == Solver.PASQAL_CLOUD_EMULATOR:
            assert execution.compilation_parameters["_emulator_service"] == "emu_free"
            assert execution.random_seed is None
            assert backend._job_reference_directory == output / ".pasqal-cloud-jobs" / "test"
        observed.append(solver)
        raise ReachedBackend("observed backend selection")

    monkeypatch.setattr(runner, "run_pipeline", inspect_pipeline)
    if surface == "cli":
        monkeypatch.setattr(cli, "configure_logging", lambda *_: None)
        args = ["--run-id", "test", "--output-root", str(output), "--csv-path", str(prices),
                "--asset-count", "2", "--mis-solver-id", solver]
        for name, value in options.items():
            args.extend(("--" + name.replace("_", "-"), str(value)))
        if solver == Solver.PASQAL_LOCAL:
            args.extend(("--max-end-to-end-runtime-seconds", "0"))
        monkeypatch.setattr(sys, "argv", ["portfolio_sr", *args])
        assert cli.main() == 1
        assert "observed backend selection" in capsys.readouterr().err
    else:
        policy = default_reduction_policy(2)
        if solver == Solver.PASQAL_LOCAL:
            policy = replace(policy, max_end_to_end_runtime_seconds=0)
        kwargs = dict(reduction_policy=policy, mis_solver_id=solver, output_root=output, **options)
        with pytest.raises(ReachedBackend):
            if surface == "inputs":
                inputs = build_sharpe_portfolio_inputs(csv_path=prices, asset_count=2)
                run_sharpe_portfolio_from_inputs("test", inputs, **kwargs)
            else:
                run_sharpe_portfolio_experiment("test", csv_path=prices, asset_count=2, **kwargs)
    assert observed == [solver]


@pytest.mark.parametrize("surface", ["cli", "api", "inputs"])
def test_braket_preflight_and_budget_gate(surface, prices, tmp_path, monkeypatch, capsys):
    output = tmp_path / "out"
    calls = []

    class Client:
        def __init__(self, options):
            self.options = options
            calls.append("client")

        def preflight(self, *, qubit_count, shots):
            assert qubit_count == 2 and shots == (8, 32)
            calls.append("preflight")
            return {"device_type": "SIMULATOR"}

        def submit(self, _payload):
            pytest.fail("No test should submit a real job")

    def inspect_pipeline(_problem, _adapter, config, *, mis_solver_registry, **_kwargs):
        backend = mis_solver_registry.create(config.mis_solver_id)
        assert backend.backend_id == Solver.AWS_BRAKET_HYBRID
        assert backend.round_client_factory(1).options.journal_path == output / ".braket-jobs-sr/test/round-1.sqlite3"
        assert config.mis_execution.requested_device_id == SV1_ARN
        assert config.mis_execution.provider_parameters["qaoa"]["final_shots"] == 32
        calls.append("pipeline")
        raise ReachedBackend("observed backend selection")

    monkeypatch.setattr(aws, "BraketJobClient", Client)
    monkeypatch.setattr(runner, "run_pipeline", inspect_pipeline)
    options = {"device_arn": SV1_ARN, "region": "us-east-1", "remote_runtime_seconds": 200,
               "local_wait_seconds": 15, "reps": 1, "max_evaluations": 4, "evaluation_shots": 8, "final_shots": 32}
    if surface == "cli":
        monkeypatch.setattr(cli, "configure_logging", lambda *_: None)
        args = ["--run-id", "test", "--output-root", str(output), "--csv-path", str(prices),
                "--asset-count", "2", "--mis-solver-id", Solver.AWS_BRAKET_HYBRID]
        for name, value in options.items():
            args.extend(("--" + name.replace("_", "-"), str(value)))

        def invoke(*action):
            monkeypatch.setattr(sys, "argv", ["portfolio_sr", *args, "--braket-action", *action])
            return cli.main()

        with pytest.raises(SystemExit, match="2"):
            invoke("submit")
        assert "--confirm-budget" in capsys.readouterr().err
        assert calls == []
        assert invoke("preflight") == 0
        report = json.loads(capsys.readouterr().out)
    else:
        def invoke(action, confirmed=False):
            kwargs = {"mis_solver_id": Solver.AWS_BRAKET_HYBRID, "output_root": output,
                      "braket": SharpeBraketOptions(action=action, confirm_budget=confirmed, **options)}
            if surface == "inputs":
                inputs = build_sharpe_portfolio_inputs(csv_path=prices, asset_count=2)
                return run_sharpe_portfolio_from_inputs("test", inputs, **kwargs)
            return run_sharpe_portfolio_experiment("test", csv_path=prices, asset_count=2, **kwargs)

        with pytest.raises(ValueError, match="confirm the budget"):
            invoke("submit")
        assert calls == []
        report = invoke("preflight")
    assert calls == ["client", "preflight"]
    assert report["first_round_qubit_count"] == 2
    assert report["max_jobs"] == 1
    assert not output.exists()
    if surface == "cli":
        assert invoke("submit", "--confirm-budget") == 1
        assert "observed backend selection" in capsys.readouterr().err
    else:
        with pytest.raises(ReachedBackend):
            invoke("submit", True)
    assert calls == ["client", "preflight", "client", "client", "pipeline"]
    assert (output / ".braket-jobs-sr/test/run.sqlite3").is_file()