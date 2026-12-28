"""Verify that numerical references never change the certification decision."""

import json
import os
from fractions import Fraction
from pathlib import Path

import pytest

from qreduce.experiments.portfolio_mv.certification import benchmark
from qreduce.experiments.portfolio_mv.certification.interact import LeanSession


@pytest.fixture
def workflows(monkeypatch):
    pytest.importorskip("pyscipopt")
    pytest.importorskip("dwave.samplers")
    runs = []
    original = benchmark.run_workflow

    def record(problem, adapter, config):
        result = original(problem, adapter, config)
        runs.append((problem, config, result))
        return result

    monkeypatch.setattr(benchmark, "run_workflow", record)
    return runs


@pytest.mark.parametrize("loss", ["0", "-1", "inf", "nan", "invalid"])
def test_invalid_threshold_is_rejected_before_solving(monkeypatch, loss):
    def unexpected_solve(*args, **kwargs):
        pytest.fail("Invalid loss threshold must be rejected before solving")

    monkeypatch.setattr(benchmark, "run_workflow", unexpected_solve)
    with pytest.raises(ValueError, match="max_absolute_loss"):
        benchmark.measure(loss=loss)


def test_numerical_benchmark_uses_only_two_solves(workflows):
    report = benchmark.measure(asset_count=6, seed=17, loss="1", max_selected_assets=3)
    json.dumps(report, allow_nan=False)
    (original, baseline, _), (problem, heuristic, result) = workflows
    assert original is problem and problem.max_selected_assets == 3
    assert baseline.reduction.max_reduction_rounds == 0
    assert heuristic.reduction.max_reduction_rounds == 1
    assert baseline.classical_solve == heuristic.classical_solve
    assert "C" not in report and "E" not in report
    a, b, d = (report[key] for key in "ABD")
    assert a["assets"] == 6 and 0 < b["assets"] < 6
    assert b["objective"] == result.postcheck_result.objective_recomputed
    assert d["variables"] == b["variables"]
    assert d["estimated_domain_loss"] == b["objective"] - a["objective"]
    assert (
        d["estimated_solution_loss"]
        == float(Fraction(d["upper_bound"])) - a["objective"]
    )
    assert d["estimated_bound_conservatism"] == a["objective"] - float(
        Fraction(d["lower_bound"])
    )
    assert "adopted" not in d


@pytest.mark.skipif(
    not os.getenv("QREDUCE_TEST_LEAN_INTERACT"), reason="Prebuilt REPL required"
)
@pytest.mark.parametrize("threshold,adopt", [("1", True), ("1e-50", False)])
def test_benchmark_reuses_the_candidates_with_no_fallback(
    workflows, monkeypatch, threshold, adopt
):
    project = Path(os.environ["QREDUCE_TEST_LEAN_INTERACT"])
    verifications = []
    check = LeanSession.check

    def counted(self, body, **kwargs):
        verifications.append(body)
        return check(self, body, **kwargs)

    monkeypatch.setattr(LeanSession, "check", counted)
    with LeanSession(project) as session:
        report = benchmark.measure(
            asset_count=6, seed=17, loss=threshold, checker=session
        )
    assert len(workflows) == len(verifications) == 2
    assert not verifications[0]["excluded"] and verifications[1]["excluded"]
    a, b, c, e = (report[key] for key in "ABCE")
    assert e["adopted"] is adopt
    assert e["verification_status"] == ("verified" if adopt else "insufficient_bound")
    assert Fraction(e["gap"]) == Fraction(e["upper_bound"]) - Fraction(e["lower_bound"])
    assert e["estimated_domain_loss"] == b["objective"] - a["objective"]
    assert e["estimated_solution_loss"] + e[
        "estimated_bound_conservatism"
    ] == pytest.approx(float(Fraction(e["gap"])))
    assert (e["objective"] is not None) is adopt
    assert c["estimated_domain_loss"] == 0
