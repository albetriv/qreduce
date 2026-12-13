"""Exercise the Portfolio SR notebook replay against a small local price history."""

from types import SimpleNamespace

import numpy as np
import pytest

from qreduce.artifacts.metadata import to_primitive
from qreduce.experiments.portfolio_sr.inputs import build_sharpe_portfolio_inputs
from qreduce.notebooks import portfolio_sr_data


@pytest.fixture(params=["log", "simple"])
def saved_run(request, tmp_path, monkeypatch):
    pytest.importorskip("pandas")
    csv_path = tmp_path / "prices.csv"
    rows = ["Societa;Ticker Yahoo;Settore;Data;Open;High;Low;Close;Volume;Adjusted Close;Currency"]
    for ticker, prices in {"AAA": [130, 120, 110, 100], "BBB": [100, 110, 108, 120],
                           "CCC": [100, 102, 110, 121], "DDD": [100, 105, 117, 125]}.items():
        for day, price in enumerate(prices, start=1):
            rows.append(f"{ticker};{ticker};Technology;0{day}/01/2020;99;99;99;99;1;{price};USD")
    csv_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    inputs = build_sharpe_portfolio_inputs(
        csv_path=csv_path, asset_count=2, return_convention=request.param, annualization_factor=250,
    )
    serialized = inputs.to_dict()
    serialized["preprocessing_config"]["csv_path"] = csv_path.name
    run = SimpleNamespace(problem=to_primitive(inputs.problem), experiment_metadata=serialized)
    monkeypatch.setattr(portfolio_sr_data, "load_experiment_run", lambda _: run)
    return run


def test_replay_preserves_trading_dates_ticker_selection_and_scaling(saved_run, tmp_path):
    view = portfolio_sr_data.load_sharpe_returns_view(tmp_path, repository_root=tmp_path)

    assert tuple(view.returns.columns) == ("BBB", "CCC")
    assert view.returns.index.strftime("%Y-%m-%d").tolist() == ["2020-01-02", "2020-01-03", "2020-01-04"]
    prices = np.array([100, 110, 108, 120])
    ratios = prices[1:] / prices[:-1]
    expected = np.log(ratios) if view.source_summary["convenzione rendimenti"] == "log" else ratios - 1
    np.testing.assert_allclose(view.returns["BBB"], expected)
    np.testing.assert_allclose(view.asset_summary["rendimento medio annualizzato"], view.returns.mean() * 250)
    np.testing.assert_allclose(view.covariance, view.returns.cov() * 250)
    np.testing.assert_allclose(view.correlation, view.returns.corr())
    assert view.max_absolute_differences == {"mean_returns": 0.0, "covariance": 0.0}


def test_replay_rejects_different_source(saved_run, tmp_path):
    saved_run.experiment_metadata["source_dataset"]["source_sha256"] = "different"
    with pytest.raises(ValueError, match="SHA-256"):
        portfolio_sr_data.load_sharpe_returns_view(tmp_path, repository_root=tmp_path)


def test_replay_rejects_different_ticker_order(saved_run, tmp_path):
    saved_run.problem["tickers"] = saved_run.problem["tickers"][::-1]
    with pytest.raises(ValueError, match="ticker"):
        portfolio_sr_data.load_sharpe_returns_view(tmp_path, repository_root=tmp_path)


def test_replay_rejects_mismatched_moments(saved_run, tmp_path):
    saved_run.problem["covariance"][0][0] += 0.01
    with pytest.raises(AssertionError, match="covariance"):
        portfolio_sr_data.load_sharpe_returns_view(tmp_path, repository_root=tmp_path)