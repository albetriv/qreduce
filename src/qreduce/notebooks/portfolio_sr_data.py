"""Read-only reconstruction of historical returns for a saved Portfolio SR run."""

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from qreduce.experiments.artifacts import load_experiment_run
from qreduce.experiments.portfolio_sr.datasets import compute_daily_returns
from qreduce.experiments.portfolio_sr.inputs import build_sharpe_portfolio_inputs

if TYPE_CHECKING:
    import pandas as pd


@dataclass(frozen=True, slots=True)
class SharpeReturnsView:
    """Daily returns, annualized problem statistics and replay provenance."""

    returns: "pd.DataFrame"
    asset_summary: "pd.DataFrame"
    covariance: "pd.DataFrame"
    correlation: "pd.DataFrame"
    source_summary: dict[str, object]
    max_absolute_differences: dict[str, float]


def load_sharpe_returns_view(run_directory: str | Path, *, repository_root: str | Path) -> SharpeReturnsView:
    """Replay the saved data preprocessing and verify the source and problem."""
    import pandas as pd

    run = load_experiment_run(run_directory)
    metadata = run.experiment_metadata
    preprocessing = metadata["preprocessing_config"]
    universe = metadata["universe_selection"]
    start, end = preprocessing["start_date"], preprocessing["end_date"]
    inputs = build_sharpe_portfolio_inputs(
        csv_path=Path(repository_root) / preprocessing["csv_path"],
        start_date=date.fromisoformat(start) if start else None,
        end_date=date.fromisoformat(end) if end else None,
        return_convention=preprocessing["return_convention"],
        annualization_factor=preprocessing["annualization_factor"],
        asset_count=universe["asset_count"],
        explicit_tickers=universe["explicit_tickers"] or None,
        selection_order=universe["selection_order"],
        random_seed=universe["random_seed"],
    )
    dataset, stats, problem = inputs.source_dataset, inputs.return_statistics, inputs.problem
    if dataset.source_sha256 != metadata["source_dataset"]["source_sha256"]:
        raise ValueError("Lo SHA-256 del CSV non coincide con quello salvato nel run.")
    if problem.tickers != tuple(run.problem["tickers"]):
        raise ValueError("I ticker ricostruiti non coincidono con quelli di problem.json, nello stesso ordine.")

    tickers = pd.Index(problem.tickers, name="ticker")
    means = np.array([problem.mean_returns[ticker] for ticker in tickers])
    covariance = np.asarray(problem.covariance)
    differences = {}
    for name, actual, saved in (
        ("mean_returns", means, [run.problem["mean_returns"][ticker] for ticker in tickers]),
        ("covariance", covariance, run.problem["covariance"]),
    ):
        np.testing.assert_allclose(actual, saved, rtol=0, atol=1e-12, err_msg=f"{name} non coincide con problem.json")
        differences[name] = float(np.max(np.abs(actual - np.asarray(saved))))

    columns = [dataset.tickers.index(ticker) for ticker in tickers]
    values = compute_daily_returns(dataset, return_convention=stats.return_convention)[:, columns]
    returns = pd.DataFrame(values, index=pd.DatetimeIndex(dataset.dates[1:], name="data"), columns=tickers)
    volatility = np.sqrt(np.diag(covariance))
    asset_summary = pd.DataFrame(
        {
            "rendimento medio annualizzato": means,
            "volatilità annualizzata": volatility,
            "minimo giornaliero": returns.min(),
            "mediana giornaliera": returns.median(),
            "massimo giornaliero": returns.max(),
        },
        index=tickers,
    )
    return SharpeReturnsView(
        returns=returns,
        asset_summary=asset_summary,
        covariance=pd.DataFrame(covariance, index=tickers, columns=tickers),
        correlation=pd.DataFrame(covariance / np.outer(volatility, volatility), index=tickers, columns=tickers),
        source_summary={
            "CSV": preprocessing["csv_path"],
            "SHA-256 verificato": dataset.source_sha256,
            "periodo prezzi": f"{dataset.dates[0]} — {dataset.dates[-1]}",
            "convenzione rendimenti": stats.return_convention,
            "fattore di annualizzazione": stats.annualization_factor,
            "ticker con storico allineato": dataset.ticker_count,
            "ticker con media positiva": stats.ticker_count,
            "metodo di selezione": universe["method"],
            "ordinamento di selezione": universe["selection_order"],
        },
        max_absolute_differences=differences,
    )