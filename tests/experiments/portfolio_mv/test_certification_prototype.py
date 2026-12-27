"""Exercise exact primal reconstruction and joint screening on known optima."""

from dataclasses import replace
from fractions import Fraction as F

import pytest

from qreduce.experiments.portfolio_mv.certification.prototype import evaluate, replay
from qreduce.experiments.portfolio_mv.certification.reference import reconstruct
from qreduce.experiments.portfolio_mv.inputs import build_synthetic_portfolio_inputs
from qreduce.experiments.portfolio_mv.models import PortfolioProblem


@pytest.fixture
def sample():
    inputs = build_synthetic_portfolio_inputs(
        "check", asset_count=6, mis_solver_id="dwave_simulated_annealing"
    )
    ids = ("a", "b", "c", "d")
    # Exactly one selected, so all feasible portfolios are unit vectors.
    # The objective values in order are 0, -3, -1, 2.
    p = PortfolioProblem(
        ids,
        dict(zip(ids, (1, 4, 2, -1))),
        tuple(tuple(int(a == b) for b in ids) for a in ids),
        dict.fromkeys(ids, 1),
        dict.fromkeys(ids, 1),
        dict.fromkeys(ids, 1),
        1,
        1,
        1,
    )
    manifest = inputs.adapter.build_fixing_manifest(p, ("a",))
    values = {
        f"{name}__{asset}": float(asset == "a")
        for name in ("x", "delta")
        for asset in ids
    }
    return p, manifest, values, inputs.config.classical_solve


@pytest.mark.parametrize("budget", [0, 1, 2, 3, 4])
def test_known_optima_and_joint_bound(sample, budget):
    p, m, _, _ = sample
    result = evaluate(*sample, F(budget))
    costs = dict(zip(p.asset_ids, (0, -3, -1, 2)))
    assert result.upper == 0
    assert result.lower <= -3
    assert (
        min(costs[a] for a in result.retained) + 3 <= result.domain_loss_bound <= budget
    )
    assert result.solution_loss_bound >= 3
    if budget == 0:
        assert "b" in result.retained
        assert result.domain_loss_bound == 0
        assert not result.direct
    if budget == 4:
        assert result.direct and result.retained == ("a",) and not result.conditional
    for asset, lb in result.conditional:
        assert lb <= costs[asset]
    replay(p, m, result.evidence.reference, F(budget), result)


def test_joint_equality_and_partial_reinsertion(sample):
    p, m, values, options = sample
    # Separate b and c in the tangent; they tie at the original return of 2.
    p = replace(p, expected_returns={**p.expected_returns, "c": 1.5})
    sample = p, m, values, options
    result = evaluate(*sample, F(0))
    epsilon = result.upper - dict(result.conditional)["c"]
    assert 0 < epsilon < result.solution_loss_bound
    joint = evaluate(*sample, epsilon)
    assert joint.retained == ("a", "b")
    assert joint.domain_loss_bound == epsilon
    assert joint.solution_loss_bound > epsilon
    strict = evaluate(*sample, epsilon, allow_reinsertion=False)
    assert strict.retained == m.retained_item_ids
    assert strict.domain_loss_bound > epsilon
    replay(p, m, strict.evidence.reference, epsilon, strict)
    assert m.retained_item_ids == ("a",)


def test_mismatched_inputs_bounds_and_claims(sample):
    p, m, values, options = sample
    r = evaluate(*sample, F(0))
    ref = r.evidence.reference
    for wrong in [
        replace(r, lower=F(0)),
        replace(r, retained=("a",)),
        replace(r, conditional=()),
        replace(r, upper=F(7)),
    ]:
        with pytest.raises(ValueError):
            replay(p, m, ref, F(0), wrong)
    with pytest.raises(ValueError):
        replay(replace(p, risk_aversion=2), m, ref, F(0), r)
    with pytest.raises(ValueError):
        replay(p, m, ref, F(1), r)
    with pytest.raises(ValueError):
        replay(p, m, replace(ref, delta=(0, 1, 0, 0)), F(0), r)
    bad = replace(
        m, entries=(replace(m.entries[0], variable_values={"x__b": 0}), *m.entries[1:])
    )
    with pytest.raises(ValueError, match="fixings"):
        evaluate(p, bad, values, options, F(0))
    with pytest.raises(ValueError):
        replay(p, bad, ref, F(0), r)


def test_reconstruction_and_unusable_reference(sample):
    p, m, values, options = sample
    values["x__a"] -= 1e-10
    assert reconstruct(*sample).x == (1, 0, 0, 0)
    with pytest.raises(ValueError, match="post-check"):
        reconstruct(p, m, {}, options)
    with pytest.raises(ValueError, match="post-check"):
        reconstruct(p, m, {**values, "delta__b": 1}, options)
    with pytest.raises(TimeoutError):
        evaluate(*sample, F(1), deadline=0)
    with pytest.raises(ValueError):
        evaluate(*sample, F(-1))


def test_fixed_domain_replay_never_rescreens_the_final_solution(sample):
    p, m, _, _ = sample
    estimate = evaluate(*sample, F(0), fixed_domain=True)
    assert estimate.retained == m.retained_item_ids
    assert not estimate.conditional and not estimate.direct
    assert estimate.domain_loss_bound == estimate.solution_loss_bound > 0
    replay(p, m, estimate.evidence.reference, F(0), estimate)
