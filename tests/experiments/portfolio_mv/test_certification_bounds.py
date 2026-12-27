"""Exercise rational lower bounds independently of any optimizer or Lean."""

from dataclasses import replace
from fractions import Fraction as F
from itertools import combinations, product

import pytest

from qreduce.experiments.portfolio_mv.certification.bounds import (
    AffineBound,
    GramWitness,
    factor,
    linear_bounds,
    minorant,
    objective,
)
from qreduce.experiments.portfolio_mv.models import PortfolioProblem


def model(**kwargs):
    assets = ("a", "b", "c")
    return PortfolioProblem(
        assets,
        dict(zip(assets, (1, 0, -1))),
        ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
        dict.fromkeys(assets, 0),
        dict.fromkeys(assets, 1),
        dict.fromkeys(assets, 1),
        1,
        **kwargs,
    )


@pytest.mark.parametrize(
    "minimum,maximum", [(None, None), (1, 1), (2, 2), (2, 3), (1, 2), (3, 3)]
)
@pytest.mark.parametrize("floor", [0, 0.125])
def test_conditional_bounds_for_all_grid_portfolios(minimum, maximum, floor):
    p = model(min_selected_assets=minimum, max_selected_assets=maximum)
    ids = p.asset_ids
    p = replace(
        p,
        lower_bounds=dict.fromkeys(ids, floor),
        upper_bounds=dict(zip(ids, (1, 0.75, 0.5))),
    )
    portfolios = []
    for size in range(minimum or 1, (maximum or 3) + 1):
        for selected in combinations(ids, size):
            for i, j in product(range(9), repeat=2):
                weights = (F(i, 8), F(j, 8), F(8 - i - j, 8))
                if all(
                    (floor <= x <= p.upper_bounds[a] if a in selected else x == 0)
                    for a, x in zip(ids, weights)
                ):
                    portfolios.append((weights, selected))
    assert portfolios
    for grad in product([F(-3), F(0), F(2)], repeat=3):
        affine = AffineBound(F(-1), grad)
        global_lb, branches = linear_bounds(p, affine, ids)
        for x, selected in portfolios:
            value = affine.intercept + sum(w * g for w, g in zip(x, grad))
            assert global_lb <= value
            assert all(global_lb <= branches[a] <= value for a in selected)


@pytest.mark.parametrize("correlation", [1.0, 1.000000001, 0.3])
def test_minorant_does_not_assume_unshifted_psd(correlation):
    p = replace(
        model(), covariance=((1, correlation, 0), (correlation, 1, 0), (0, 0, 1))
    )
    anchor = (F(1, 3),) * 3
    for gram in (factor(p), GramWitness(((2, 0, 1), (0, 2, 0), (1, 0, 2)), 1)):
        affine = minorant(p, gram, anchor)
        for i in range(11):
            for j in range(11 - i):
                x = (F(i, 10), F(j, 10), F(10 - i - j, 10))
                assert affine.intercept + sum(
                    w * g for w, g in zip(x, affine.gradient)
                ) <= objective(p, x)


def test_overflow_and_asymmetry_rejected():
    p = model()
    anchor = (F(1), F(0), F(0))
    with pytest.raises(ValueError, match="unsafe"):
        minorant(p, GramWitness(((2**40,) * 3,) * 3, 1), anchor)
    asymmetric = replace(p, covariance=((1, 1e-14, 0), (0, 1, 0), (0, 0, 1)))
    with pytest.raises(ValueError, match="Asymmetric"):
        minorant(asymmetric, factor(p), anchor)


def test_shared_price_conserves_selected_zero_weight():
    p = model()
    affine = AffineBound(F(0), (F(-1), F(0), F(20)))
    lb, branches = linear_bounds(p, affine, p.asset_ids)
    assert lb == branches["c"] == -1
    p = replace(p, max_selected_assets=1)
    assert linear_bounds(p, affine, p.asset_ids)[1]["c"] <= 20
