"""Read-only data disclosure for classical Portfolio MV notebooks."""

import math
from pathlib import Path
from typing import TYPE_CHECKING

from qreduce.notebooks.portfolio_mv import PortfolioRunView, load_run_view

if TYPE_CHECKING:
    import numpy as np


def load_classic_view(output_root: str | Path, run_id: str) -> PortfolioRunView:
    """Load a saved Portfolio MV baseline and reject a run with reduction."""
    view = load_run_view(output_root, run_id)
    if not view.analysis.is_classical_only:
        raise ValueError(f"{run_id}: expected a classical-only baseline.")
    return view


def input_asset_rows(view: PortfolioRunView) -> list[dict[str, object]]:
    """Summarize saved problem inputs per asset, in canonical order."""
    problem = view.analysis.artifacts.problem
    covariance = problem["covariance"]
    return [
        {
            "asset": asset,
            "rendimento atteso": problem["expected_returns"][asset],
            "varianza": covariance[i][i],
            "volatilità": math.sqrt(covariance[i][i]),
            "peso min. se selezionato": problem["lower_bounds"][asset],
            "peso max. se selezionato": problem["upper_bounds"][asset],
            "score di retention": problem["retention_scores"][asset],
        }
        for i, asset in enumerate(view.analysis.asset_ids)
    ]


def reconstruct_synthetic_returns(view: PortfolioRunView) -> "np.ndarray":
    """Replay the saved policy and verify asset order, means and sample covariance."""
    import numpy as np

    from qreduce.experiments.portfolio_mv.generator import generate_synthetic_returns
    from qreduce.experiments.portfolio_mv.models import (
        SyntheticPortfolioGenerationPolicy,
    )

    artifacts = view.analysis.artifacts
    metadata = artifacts.experiment_metadata.get("generation_policy")
    if not isinstance(metadata, dict) or (metadata.get("policy_id"), metadata.get("policy_version")) != (
        "synthetic_factor_model", "1",
    ):
        raise ValueError("Politica di generazione assente o non supportata.")
    policy = SyntheticPortfolioGenerationPolicy(**metadata)
    asset_ids = view.analysis.asset_ids
    if asset_ids != tuple(f"asset-{i:03d}" for i in range(policy.asset_count)):
        raise ValueError("L'ordine degli asset generati non coincide con quello salvato.")

    returns = generate_synthetic_returns(policy)
    problem = artifacts.problem
    means = [problem["expected_returns"][asset] for asset in asset_ids]
    if not np.allclose(returns.mean(axis=0), means, rtol=0, atol=1e-12):
        raise ValueError("Le medie ricostruite non coincidono con quelle salvate.")
    if not np.allclose(np.cov(returns, rowvar=False, ddof=1), problem["covariance"], rtol=0, atol=1e-12):
        raise ValueError("La covarianza ricostruita non coincide con quella salvata.")
    return returns