"""Exercise the in-memory benchmark with small local portfolios."""

import json
from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace

import pytest

from qreduce.experiments.portfolio_mv.adapter import MeanVariancePortfolioAdapter
from qreduce.experiments.portfolio_mv.certification import application, benchmark
from qreduce.experiments.portfolio_mv.certification.interact import LeanSession
from qreduce.experiments.portfolio_mv.certification.quality import (
    VerificationStatus as Status,
)
from qreduce.experiments.portfolio_mv.certification.verifier import Verification


@pytest.fixture
def workflows(monkeypatch):
    pytest.importorskip("pyscipopt")
    pytest.importorskip("dwave.samplers")
    runs = []
    workflow = benchmark.run_workflow

    def record(problem, adapter, config):
        result = workflow(problem, adapter, config)
        runs.append((problem, config, result))
        return result

    monkeypatch.setattr(benchmark, "run_workflow", record)
    return runs


@pytest.mark.parametrize("loss", ["0", "-1", "inf", "nan", "invalid"])
def test_benchmark_rejects_invalid_threshold_before_solving(monkeypatch, loss):
    def unexpected_solve(*args, **kwargs):
        pytest.fail("Invalid loss threshold must be rejected before solving")

    monkeypatch.setattr(benchmark, "run_workflow", unexpected_solve)
    with pytest.raises(ValueError, match="max_absolute_loss"):
        benchmark.measure(loss=loss)


def test_direct_reuses_one_local_round(workflows):
    report = benchmark.measure(asset_count=6, seed=17, loss="1", max_selected_assets=3)
    json.dumps(report, allow_nan=False)
    (original, baseline, _), (problem, heuristic, result) = workflows
    assert original is problem
    assert problem.max_selected_assets == 3
    assert baseline.reduction.max_reduction_rounds == 0
    assert baseline.mis_solver_id is None
    assert heuristic.reduction.max_reduction_rounds == 1
    assert heuristic.mis_solver_id == "dwave_simulated_annealing"
    assert baseline.classical_solve == heuristic.classical_solve
    assert baseline.classical_solve.classical_solver_id == "scip"
    a, b, d = report["A"], report["B"], report["D"]
    assert a["assets"] == 6 and 0 < b["assets"] < 6
    assert b["objective"] == result.postcheck_result.objective_recomputed
    assert d["direct"] and d["reinserted"] == 0
    assert d["objective"] == b["objective"]
    assert d["delta_vs_baseline"] == b["objective"] - a["objective"]
    assert d["variables"] == b["variables"]
    assert d["final_solve_seconds"] is None
    assert d["total_seconds"] >= b["total_seconds"] + d["prototype_seconds"]


@pytest.mark.parametrize("reject_final", [False, True])
def test_partial_expansion_uses_remaining_budget_and_original_postcheck(
    monkeypatch, workflows, reject_final
):
    clock = 100.0
    monkeypatch.setattr(benchmark, "perf_counter", lambda: clock)
    validate = MeanVariancePortfolioAdapter.validate_final_solution

    def postcheck(self, problem, values, manifest, *args, **kwargs):
        nonlocal clock
        clock += 1.0
        checked = validate(self, problem, values, manifest, *args, **kwargs)
        if len(workflows) == 2:
            assert problem.original_problem is workflows[0][0]
            assert len(manifest.excluded_item_ids) == 2
            if reject_final:
                return replace(
                    checked, postcheck_feasible=False, failure_reasons=("rejected",)
                )
        return checked

    def expand(problem, manifest, values, options, epsilon, *, deadline):
        nonlocal clock
        original, config, candidate = workflows[1]
        assert problem is original
        assert manifest is candidate.cumulative_fixing_manifest
        assert values is candidate.classical_result.variable_values
        assert options is config.classical_solve
        assert epsilon == Fraction(1, 10000)
        assert deadline == 111.0
        clock += 2.0
        return SimpleNamespace(
            retained=manifest.retained_item_ids + manifest.excluded_item_ids[:1],
            direct=False,
            domain_loss_bound=epsilon,
            solution_loss_bound=2 * epsilon,
            upper=epsilon,
            lower=-epsilon,
        )

    monkeypatch.setattr(
        MeanVariancePortfolioAdapter, "validate_final_solution", postcheck
    )
    monkeypatch.setattr(benchmark, "evaluate", expand)
    report = benchmark.measure(asset_count=6)
    residual, config, final = workflows[2]
    assert len(workflows) == 3
    assert residual.original_problem is workflows[0][0]
    assert config.reduction.max_reduction_rounds == 0
    assert (
        config.reduction.max_end_to_end_runtime_seconds
        == config.classical_solve.time_limit_seconds
        == 7
    )
    d = report["D"]
    assert d["total_seconds"] == 4
    assert d["reinserted"] == 1 and d["excluded"] == 2
    assert d["variables"]["binary_free"] == d["variables"]["continuous_free"] == 4
    assert d["prototype_seconds"] == 2
    assert d["final_solve_seconds"] == final.classical_result.runtime_seconds
    assert d["domain_loss_bound"] == 0.0001
    assert d["reference_solution_loss_bound"] == 0.0002
    if reject_final:
        assert d["status"] == d["postcheck"] == "failed"
        assert d["objective"] is d["delta_vs_baseline"] is None
    else:
        assert d["postcheck"] == "passed"
        assert d["objective"] == final.postcheck_result.objective_recomputed


@pytest.mark.parametrize(
    ("error", "status"), [(ValueError, "failed"), (TimeoutError, "timeout")]
)
def test_prototype_failure_is_not_a_heuristic_fallback(
    monkeypatch, workflows, error, status
):
    def fail(*args, **kwargs):
        raise error("prototype stopped")

    monkeypatch.setattr(benchmark, "evaluate", fail)
    report = benchmark.measure(asset_count=6)
    assert len(workflows) == 2
    assert report["B"]["objective"] is not None
    d = report["D"]
    assert d["status"] == status and d["reason"] == "prototype stopped"
    assert d["prototype_seconds"] >= 0
    assert d["objective"] is d["delta_vs_baseline"] is d["domain_loss_bound"] is None
    json.dumps(report, allow_nan=False)


def test_failed_candidate_skips_evaluation(monkeypatch, workflows):
    monkeypatch.setattr(
        benchmark, "evaluate", lambda *a, **kw: pytest.fail("No usable candidate")
    )
    report = benchmark.measure(asset_count=6, min_selected_assets=4)
    assert report["A"]["objective"] is not None
    assert report["B"]["status"] == report["D"]["status"] == "failed"
    assert report["D"]["prototype_seconds"] is None


def test_exhausted_budget_prevents_another_solve(monkeypatch, workflows):
    clock = 100.0
    monkeypatch.setattr(benchmark, "perf_counter", lambda: clock)

    def overrun(problem, *args, deadline):
        nonlocal clock
        clock = deadline
        return SimpleNamespace(retained=problem.asset_ids)

    monkeypatch.setattr(benchmark, "evaluate", overrun)
    d = benchmark.measure(asset_count=6)["D"]
    assert len(workflows) == 2
    assert d["status"] == "timeout"
    assert d["final_solve_seconds"] is d["objective"] is None


@pytest.mark.parametrize(
    "options", [{"seconds": 0}, {"seconds": float("inf")}, {"loss": "-0.1"}]
)
def test_invalid_budgets(options):
    with pytest.raises(ValueError):
        benchmark.measure(**options)


@pytest.mark.parametrize(
    "options,action,status,assets",
    [
        ({}, "restore_original", "fallback", 6),
        ({"target": "solution"}, "fail", "failed", None),
        ({"exclusion_policy": "fail"}, "fail", "failed", None),
        (
            {"adoption_policy": "best_effort", "exclusion_policy": "allow_heuristic"},
            "adopt_heuristic",
            "fallback",
            3,
        ),
    ],
)
def test_missing_checker_enforces_policy(
    workflows, tmp_path, options, action, status, assets
):
    report = benchmark.measure(
        asset_count=6, loss="1", checker=LeanSession(tmp_path / "missing"), **options
    )
    e = report["E"]
    assert e["verification_status"] == "verifier_unavailable"
    assert e["adoption_action"] == action and e["status"] == status
    assert e["assets"] == assets and not e["threshold_met"]
    assert not e["certified_reduction"] and not e["checked_exclusions"]
    assert e["certified_max_domain_loss"] is e["certified_max_solution_loss"] is None
    assert (e["objective"] is None) == (action == "fail")
    assert report["B"]["assets"] == 3
    assert len(workflows) == (3 if action == "restore_original" else 2)
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize(
    "status",
    [
        Status.INVALID_CERTIFICATE,
        Status.VERIFICATION_TIMEOUT,
        Status.INSUFFICIENT_BOUND,
    ],
)
def test_refusal_never_adopts_an_estimate(workflows, monkeypatch, tmp_path, status):
    def reject(*args, **kwargs):
        return Verification(status, 0.01, data=b"evidence", diagnostic="rejected")

    monkeypatch.setattr(application, "verify", reject)
    e = benchmark.measure(
        asset_count=6, loss="1", checker=LeanSession(tmp_path), exclusion_policy="fail"
    )["E"]
    assert e["status"] == (
        "timeout" if status == Status.VERIFICATION_TIMEOUT else "failed"
    )
    assert e["verification_status"] == status and e["adoption_action"] == "fail"
    assert not e["threshold_met"] and e["objective"] is None
    assert e["certified_max_domain_loss"] is e["certified_max_solution_loss"] is None
    assert bool(e["certificate_reference"]) == (status == Status.INSUFFICIENT_BOUND)
    assert len(workflows) == 2


@pytest.mark.parametrize("target", ["domain", "solution"])
def test_expanded_solution_requires_its_own_proof(
    workflows, monkeypatch, tmp_path, target
):
    calls = []

    def verify(checker, problem, manifest, ref, estimate, request, *, deadline):
        calls.append((manifest, request.target, ref))
        if len(calls) == 3:
            return Verification(
                Status.INVALID_CERTIFICATE, 0.2, diagnostic="bad final proof"
            )
        return Verification(Status.VERIFIED, 0.1, data=b"initial")

    monkeypatch.setattr(application, "verify", verify)
    e = benchmark.measure(
        asset_count=6, loss="1e-12", checker=LeanSession(tmp_path), target=target
    )["E"]
    assert [c[1] for c in calls] == [target, "domain", "solution"]
    assert e["final_verification_status"] == "invalid_certificate"
    assert e["certified_max_solution_loss"] is e["final_certificate_reference"] is None
    assert e["certified_max_reference_solution_loss"] is not None
    assert e["verification_seconds"] == pytest.approx(0.3)
    assert e["threshold_met"] == (target == "domain")
    assert e["status"] == ("success" if target == "domain" else "failed")
    assert (e["objective"] is None) == (target == "solution")
    assert e["solve_attempts"][0]["assets"] == 6
    assert e["final_solve_seconds"] == workflows[-1][2].classical_result.runtime_seconds
    assert len(workflows[1][2].cumulative_fixing_manifest.excluded_item_ids) == 3
    assert not calls[-1][0].excluded_item_ids


def test_missing_intermediate_domain_proof_cannot_relax_strict_solution(
    workflows, tmp_path
):
    e = benchmark.measure(
        asset_count=6,
        loss="1e-12",
        target="solution",
        checker=LeanSession(tmp_path / "missing"),
    )["E"]
    assert e["initial_target"] == "domain" and e["target"] == "solution"
    assert e["adoption_action"] == "fail" and not e["threshold_met"]
    assert e["objective"] is e["final_solve_seconds"] is None


def test_both_checks_share_certification_cap(workflows, monkeypatch, tmp_path):
    deadlines = []

    def check(*args, deadline):
        nonlocal now
        deadlines.append(deadline)
        now += 0.6
        return Verification(Status.VERIFIED, 0.6, data=b"test")

    # Leave numerical generation on its real monotonic clock.
    now = application.perf_counter() + 100.0
    monkeypatch.setattr(application, "perf_counter", lambda: now)
    monkeypatch.setattr(benchmark, "perf_counter", lambda: now)
    monkeypatch.setattr(application, "verify", check)
    e = benchmark.measure(
        asset_count=6, loss="1e-12", checker=LeanSession(tmp_path), certification_seconds=1
    )["E"]
    assert len(deadlines) == 3 and deadlines[1] == pytest.approx(deadlines[2], abs=1e-6)
    assert e["verification_status"] == "verified"
    assert e["final_verification_status"] == "verification_timeout"
    assert e["certified_max_solution_loss"] is None
    assert e["certified_max_domain_loss"] == "0"


@pytest.mark.parametrize("stage", ["initial", "final"])
def test_end_to_end_timeout_retains_times_not_proof(
    workflows, monkeypatch, tmp_path, stage
):
    now = application.perf_counter() + 100.0
    calls = 0

    def late(*args, deadline):
        nonlocal now, calls
        calls += 1
        if calls == (2 if stage == "initial" else 3):
            now = deadline
        return Verification(Status.VERIFIED, 0.1, data=b"late")

    monkeypatch.setattr(application, "perf_counter", lambda: now)
    monkeypatch.setattr(benchmark, "perf_counter", lambda: now)
    monkeypatch.setattr(application, "verify", late)
    e = benchmark.measure(asset_count=6, loss="1e-12", checker=LeanSession(tmp_path))["E"]
    assert e["status"] == "timeout" and e["timeout_stage"] == stage
    assert e["verification_status"] == "verification_timeout"
    assert e["verification_seconds"] == pytest.approx(
        0.1 if stage == "initial" else 0.2
    )
    assert e["prototype_seconds"] >= 0
    assert e["adoption_action"] == "fail" and not e["threshold_met"]
    assert not e["certified_reduction"] and not e["checked_exclusions"]
    assert e["certified_max_domain_loss"] is e["certified_max_solution_loss"] is None
    assert e["certificate_reference"] is e["objective"] is None
    assert len(e["solve_attempts"]) == (0 if stage == "initial" else 1)


def test_solve_timeout_is_not_a_verification_timeout(workflows, monkeypatch, tmp_path):
    def expire(*args, **kwargs):
        raise TimeoutError("Expansion timed out")

    monkeypatch.setattr(benchmark, "_solve_expansion", expire)
    monkeypatch.setattr(
        application,
        "verify",
        lambda *a, **k: Verification(Status.VERIFIED, 0.1, data=b"initial"),
    )
    e = benchmark.measure(asset_count=6, loss="1e-12", checker=LeanSession(tmp_path))["E"]
    assert e["status"] == "timeout" and e["timeout_stage"] == "expansion_solve"
    assert e["verification_status"] == "verified" and e["verification_seconds"] == 0.1
    assert e["adoption_action"] == "fail" and not e["threshold_met"]
    assert not e["certified_reduction"] and not e["checked_exclusions"]
    assert e["certified_max_domain_loss"] is e["certified_max_solution_loss"] is None
    assert e["certificate_reference"] is e["objective"] is None


def test_swapped_final_manifest_is_rejected(workflows, monkeypatch, tmp_path):
    run = benchmark.run_workflow

    def swap(problem, adapter, config):
        final = run(problem, adapter, config)
        if len(workflows) == 4:
            return replace(
                final,
                cumulative_fixing_manifest=workflows[1][2].cumulative_fixing_manifest,
            )
        return final

    monkeypatch.setattr(benchmark, "run_workflow", swap)
    monkeypatch.setattr(
        application,
        "verify",
        lambda *a, **k: Verification(Status.VERIFIED, 0.1, data=b"initial"),
    )
    e = benchmark.measure(asset_count=6, loss="1e-12", checker=LeanSession(tmp_path))["E"]
    assert e["status"] == "failed" and e["objective"] is None
    assert "different residual domain" in e["reason"]
