"""Check regeneration and consistency diagnostics for the Portfolio MV data view."""

from types import SimpleNamespace

import numpy as np
import pytest

from qreduce.experiments.portfolio_mv.generator import (
    default_generation_policy,
    generate_portfolio_data,
)
from qreduce.notebooks import portfolio_mv_classic, portfolio_mv_data


@pytest.fixture(params=[250, 500])
def saved_run(monkeypatch, request):
    pytest.importorskip("pandas")
    policy = default_generation_policy(request.param)
    problem = generate_portfolio_data(policy).to_problem().to_dict()
    run = SimpleNamespace(problem=problem, experiment_metadata={"generation_policy": policy.to_dict()})
    monkeypatch.setattr(portfolio_mv_data, "load_experiment_run", lambda _: run)
    return run


def test_view_recreates_returns_and_sample_statistics(saved_run, tmp_path):
    view = portfolio_mv_data.load_portfolio_returns_view(tmp_path)

    assert view.policy.to_dict() == saved_run.experiment_metadata["generation_policy"]
    generation = saved_run.experiment_metadata["generation_policy"]
    assert view.returns.shape == (generation["observation_count"], generation["asset_count"])
    assert list(view.returns.columns) == list(saved_run.problem["asset_ids"])
    np.testing.assert_allclose(view.asset_summary["rendimento medio"], view.returns.mean())
    np.testing.assert_allclose(view.asset_summary["volatilità campionaria"], view.returns.std(ddof=1))
    np.testing.assert_allclose(view.correlation, np.corrcoef(view.returns, rowvar=False))
    assert view.max_absolute_differences == {"expected_returns": 0.0, "covariance": 0.0}

    classic_view = SimpleNamespace(analysis=SimpleNamespace(
        artifacts=saved_run, asset_ids=tuple(saved_run.problem["asset_ids"]),
    ))
    np.testing.assert_array_equal(portfolio_mv_classic.reconstruct_synthetic_returns(classic_view), view.returns)


@pytest.mark.parametrize("version", ["1", "3"])
def test_view_rejects_historical_configuration(saved_run, tmp_path, version):
    saved_run.experiment_metadata["generation_policy"]["policy_version"] = version
    with pytest.raises(ValueError, match="non supportata"):
        portfolio_mv_data.load_portfolio_returns_view(tmp_path)


@pytest.mark.parametrize("field", ["expected_returns", "covariance"])
def test_view_rejects_mismatch_with_saved_problem(saved_run, tmp_path, field):
    if field == "expected_returns":
        saved_run.problem[field]["asset-000"] += 0.01
    else:
        saved_run.problem[field][0][0] += 0.01

    with pytest.raises(AssertionError, match=field):
        portfolio_mv_data.load_portfolio_returns_view(tmp_path)