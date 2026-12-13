"""Regenerate and inspect the synthetic returns behind a saved Portfolio MV run."""

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from qreduce.experiments.artifacts import load_experiment_run
from qreduce.experiments.portfolio_mv.generator import generate_synthetic_returns
from qreduce.experiments.portfolio_mv.models import (
    SyntheticPortfolioGenerationPolicy,
    load_generation_policy,
)

if TYPE_CHECKING:
    import pandas as pd


@dataclass(frozen=True, slots=True)
class PortfolioReturnsView:
    """Returns, per-asset statistics and checks against a saved problem."""

    policy: SyntheticPortfolioGenerationPolicy
    returns: "pd.DataFrame"
    asset_summary: "pd.DataFrame"
    covariance: "pd.DataFrame"
    correlation: "pd.DataFrame"
    max_absolute_differences: dict[str, float]


def load_portfolio_returns_view(run_directory: str | Path) -> PortfolioReturnsView:
    """Regenerate raw returns and require their first two moments to match the run."""
    import pandas as pd

    run = load_experiment_run(run_directory)
    policy = load_generation_policy(run.experiment_metadata.get("generation_policy"))
    values = generate_synthetic_returns(policy)
    asset_ids = pd.Index(run.problem["asset_ids"], name="asset")
    if len(asset_ids) != values.shape[1]:
        raise ValueError("La policy di generazione e problem.json indicano numeri di asset diversi.")
    if tuple(asset_ids) != tuple(f"asset-{i:03d}" for i in range(policy.asset_count)):
        raise ValueError("L'ordine degli asset generati non coincide con quello salvato.")

    means = values.mean(axis=0)
    covariance = np.cov(values, rowvar=False, ddof=1)
    differences = {}
    for name, actual, saved in (
        ("expected_returns", means, [run.problem["expected_returns"][asset] for asset in asset_ids]),
        ("covariance", covariance, run.problem["covariance"]),
    ):
        np.testing.assert_allclose(actual, saved, rtol=0, atol=1e-12, err_msg=f"{name} non coincide con problem.json")
        differences[name] = float(np.max(np.abs(actual - np.asarray(saved))))

    returns = pd.DataFrame(values, columns=asset_ids).rename_axis("seduta")
    summary = pd.DataFrame(
        {
            "rendimento medio": means,
            "volatilità campionaria": np.sqrt(np.diag(covariance)),
            "minimo": values.min(axis=0),
            "mediana": np.median(values, axis=0),
            "massimo": values.max(axis=0),
        },
        index=asset_ids,
    )
    return PortfolioReturnsView(
        policy=policy,
        returns=returns,
        asset_summary=summary,
        covariance=pd.DataFrame(covariance, index=asset_ids, columns=asset_ids),
        correlation=returns.corr(),
        max_absolute_differences=differences,
    )