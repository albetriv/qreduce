"""Sharpe accepts only explicit local MIS or a classical baseline."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from qreduce.experiments.cli import main
from qreduce.experiments.mis_options import DWAVE
from qreduce.experiments.portfolio_sr import (
    build_sharpe_portfolio_inputs,
    execution,
    run_sharpe_portfolio_experiment,
    run_sharpe_portfolio_from_inputs,
)
from qreduce.experiments.portfolio_sr.inputs import default_reduction_policy
from qreduce.solving.solver_ids import BuiltinMISSolverId


@pytest.fixture
def prices(tmp_path):
    path = tmp_path / "prices.csv"
    rows = ["Societa;Ticker Yahoo;Settore;Data;Open;High;Low;Close;Volume;Adjusted Close;Currency"]
    for symbol, values in (("AAA", (100, 103, 104, 110)), ("BBB", (100, 101, 109, 112))):
        for day, close in enumerate(values, 1):
            rows.append(f"{symbol};{symbol};Tech;{day:02}/01/2020;{close};{close};{close};{close};1;{close};USD")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


@pytest.mark.parametrize("rounds", [0, 1])
@pytest.mark.parametrize("surface", ["cli", "api", "inputs"])
def test_local_run_modes(rounds, surface, prices, tmp_path, monkeypatch):
    seen = []

    def fake_run(_experiment_id, _problem, _adapter, config, **kwargs):
        seen.append(config)
        return SimpleNamespace(run_directory=Path(kwargs["output_root"]) / "local")

    monkeypatch.setattr(execution, "run_experiment", fake_run)
    opts = {
        "mis_solver_id": DWAVE, "mis_num_reads": 19, "mis_num_sweeps": 46,
        "mis_embedding_profile": "pegasus_p16", "mis_chain_strength": 1.5,
    } if rounds else {}
    if surface == "cli":
        flags = [part for key, value in opts.items() for part in (f"--{key.replace('_', '-')}", str(value))]
        assert main("portfolio_sr", [
            "--action", "run", "--run-id", "local", "--output-root", str(tmp_path),
            "--csv-path", str(prices), "--asset-count", "2", "--max-reduction-rounds", str(rounds), *flags,
        ]) == 0
    else:
        opts.update(output_root=tmp_path, reduction_policy=default_reduction_policy(2, max_reduction_rounds=rounds))
        if surface == "inputs":
            inputs = build_sharpe_portfolio_inputs(csv_path=prices, asset_count=2)
            run_sharpe_portfolio_from_inputs("local", inputs, **opts)
        else:
            run_sharpe_portfolio_experiment("local", csv_path=prices, asset_count=2, **opts)
    config, = seen
    assert config.reduction.max_reduction_rounds == rounds
    assert config.mis_solver_id == (DWAVE if rounds else None)
    if rounds:
        assert config.mis_execution.provider_parameters == {"num_reads": 19, "num_sweeps": 46}
        assert config.mis_execution.compilation_parameters == {"embedding_profile": "pegasus_p16", "chain_strength": 1.5}
    else:
        assert config.mis_execution is None


@pytest.mark.parametrize("solver_id", [None, *(item.value for item in BuiltinMISSolverId if item != DWAVE)])
def test_unsupported_or_missing_mis_rejected_before_inputs(solver_id, monkeypatch, prices):
    inputs = build_sharpe_portfolio_inputs(csv_path=prices, asset_count=2)

    def not_called(*args, **kwargs):
        pytest.fail("Invalid MIS configuration must not load data or run the workflow")

    monkeypatch.setattr(execution, "build_sharpe_portfolio_inputs", not_called)
    monkeypatch.setattr(execution, "run_experiment", not_called)
    diagnostic = "explicit MIS solver" if solver_id is None else "Unsupported MIS solver"
    with pytest.raises(ValueError, match=diagnostic):
        run_sharpe_portfolio_experiment("invalid", mis_solver_id=solver_id)
    with pytest.raises(ValueError, match=diagnostic):
        run_sharpe_portfolio_from_inputs("invalid", inputs, mis_solver_id=solver_id)


@pytest.mark.parametrize("flags, diagnostic", [
    (["--max-reduction-rounds", "1"], "explicit MIS solver"),
    (["--mis-solver-id", "ibm_local_simulator"], "invalid choice"),
    (["--mis-solver-id", "pasqal_cloud_emulator"], "invalid choice"),
    (["--mis-solver-id", "aws_braket_hybrid"], "invalid choice"),
    (["--max-reduction-rounds", "0", "--mis-solver-id", DWAVE], "requires active reduction"),
    (["--max-reduction-rounds", "0", "--mis-num-reads", "2"], "requires active reduction"),
    (["--mis-solver-id", DWAVE, "--pasqal-shots", "10"], "unrecognized arguments"),
    (["--mis-solver-id", DWAVE, "--ibm-shots", "10"], "unrecognized arguments"),
    (["--mis-solver-id", DWAVE, "--braket-action", "submit"], "unrecognized arguments"),
    (["--action", "preflight"], "invalid choice"),
])
def test_cli_rejects_invalid_mis_before_run(flags, diagnostic, capsys, monkeypatch):
    from qreduce.experiments.portfolio_sr import _cli

    def not_called(*args, **kwargs):
        pytest.fail("Invalid arguments must not execute a run")

    monkeypatch.setattr(_cli, "run", not_called)
    with pytest.raises(SystemExit) as exc:
        main("portfolio_sr", ["--run-id", "invalid", *flags])
    assert exc.value.code == 2
    assert diagnostic in capsys.readouterr().err
