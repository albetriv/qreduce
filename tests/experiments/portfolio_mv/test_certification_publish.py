"""Exercise publication in memory without a solver or checker."""

from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace

import pytest

from qreduce.experiments.portfolio_mv.adapter import MeanVariancePortfolioAdapter
from qreduce.experiments.portfolio_mv.certification import publish as publication
from qreduce.experiments.portfolio_mv.certification.application import (
    Assessment,
    Outcome,
)
from qreduce.experiments.portfolio_mv.certification.publish import publish
from qreduce.experiments.portfolio_mv.certification.quality import (
    QualityRequest,
    VerificationStatus,
)
from qreduce.experiments.portfolio_mv.certification.reference import Reference
from qreduce.experiments.portfolio_mv.certification.verifier import Verification
from qreduce.experiments.portfolio_mv.models import (
    PortfolioGraphPolicy,
    PortfolioProblem,
)
from qreduce.experiments.portfolio_mv.postcheck import validate_portfolio_solution
from qreduce.experiments.workflow import ExperimentWorkflowResult, ReductionRoundResult
from qreduce.experiments.workflow_outcome import RoundResult, RunResult
from qreduce.models import ClassicalSolveOptions
from qreduce.solving.residual import ClassicalSolveResult
from qreduce.status import (
    AdoptionStatus,
    ClassicalSolverStatus,
    PipelineStage,
    PostcheckMode,
    PostcheckStatus,
    RunStatus,
)


@pytest.fixture
def portfolios():
    assets = ("a", "b", "c")
    ones = dict.fromkeys(assets, 1)
    problem = PortfolioProblem(
        assets,
        ones,
        ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
        dict.fromkeys(assets, 0),
        ones,
        ones,
        1,
    )
    adapter = MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.9))
    options = ClassicalSolveOptions(
        "test", 10, None, None, False, *([1e-7] * 4), PostcheckMode.STRICT
    )

    def run(name, size, weight):
        manifest = adapter.build_fixing_manifest(problem, assets[:size])
        values = {
            "x__a": weight,
            "x__b": 1 - weight,
            "x__c": 0,
            "delta__a": 1,
            "delta__b": 1,
            "delta__c": 0,
        }
        check = validate_portfolio_solution(problem, values, manifest, options)
        value = check.objective_recomputed
        solve = ClassicalSolveResult(
            ClassicalSolverStatus.OPTIMAL,
            None,
            True,
            value,
            value,
            0,
            True,
            False,
            size,
            values,
        )
        status = RunResult(
            name,
            RunStatus.SUCCESS,
            PipelineStage.POSTCHECK,
            None,
            ClassicalSolverStatus.OPTIMAL,
            PostcheckStatus.PASSED,
            AdoptionStatus.ADOPTED,
            config_hash=name,
        )
        rounds = ()
        if size == 2:
            status = replace(status, round_results=(RoundResult(0, status.stage),))
            rounds = (
                ReductionRoundResult(
                    0, status.run_status, status.stage, None, fixing_manifest=manifest
                ),
            )
        return ExperimentWorkflowResult(
            status,
            SimpleNamespace(classical_solve=options),
            rounds,
            cumulative_fixing_manifest=manifest,
            final_retained_item_ids=manifest.retained_item_ids,
            classical_result=solve,
            postcheck_result=check,
            original_primal_bound=value,
            metrics={"objective_value": value, "end_to_end_runtime_seconds": size},
        )

    return problem, run("original", 2, 0.5), run("expanded", 3, 0.6)


def assessment(run, status):
    ref = Reference(tuple(map(Fraction, ("1/3", "2/3", 0))), (1, 1, 0))
    return Assessment(
        run.cumulative_fixing_manifest,
        QualityRequest(max_absolute_loss="0.0001"),
        SimpleNamespace(evidence=SimpleNamespace(reference=ref)),
        Verification(status, 0),
        0,
    )


def test_publishes_only_the_witness_projection(portfolios):
    problem, candidate, _ = portfolios
    outcome = Outcome(candidate, assessment(candidate, VerificationStatus.VERIFIED))
    certified = publish(problem, candidate, outcome)
    assert certified.round_results == candidate.round_results
    assert certified.cumulative_fixing_manifest == candidate.cumulative_fixing_manifest
    assert certified.classical_result.variable_values["x__a"] == 1 / 3
    assert certified.postcheck_result.postcheck_feasible
    assert certified.original_primal_bound is None
    assert (
        certified.run_result.classical_solver_status == ClassicalSolverStatus.FEASIBLE
    )
    assert not certified.classical_result.is_optimal
    assert certified.metrics["solver_gap"] is certified.metrics["best_bound"] is None


def test_failure_suppresses_final_solution(portfolios):
    problem, candidate, _ = portfolios
    proof = assessment(candidate, VerificationStatus.INSUFFICIENT_BOUND)
    for outcome in (None, Outcome(candidate, proof)):
        failed = publish(problem, candidate, outcome, "rejected")
        assert failed.run_result.diagnostic_message == "rejected"
        assert failed.run_result.run_status == RunStatus.FAILED
        assert failed.run_result.stage == PipelineStage.CERTIFICATION
        assert failed.run_result.terminal_reason.value == "certification_failed"
        assert failed.run_result.postcheck_status == PostcheckStatus.PASSED
        assert (
            failed.classical_result
            is failed.postcheck_result
            is failed.original_primal_bound
            is None
        )
        assert "objective_value" not in failed.metrics


def test_failed_float_projection_does_not_discard_exact_witness(portfolios, monkeypatch):
    problem, candidate, _ = portfolios
    outcome = Outcome(candidate, assessment(candidate, VerificationStatus.VERIFIED))
    projection_failure = replace(
        candidate.postcheck_result,
        postcheck_feasible=False,
        solver_objective_compliance=False,
        failure_reasons=("objective_recomputation_mismatch",),
    )
    monkeypatch.setattr(
        publication, "validate_portfolio_solution", lambda *args: projection_failure
    )

    certified = publish(problem, candidate, outcome)

    assert outcome.certified_solution is not None
    assert certified.run_result.adoption_status == AdoptionStatus.ADOPTED
    assert certified.run_result.run_status == RunStatus.PARTIAL_SUCCESS
    assert certified.run_result.postcheck_status == PostcheckStatus.UNAVAILABLE
    assert certified.classical_result is certified.postcheck_result is None
    assert certified.round_results == candidate.round_results
    assert "objective_value" not in certified.metrics
    assert "postcheck_feasible" not in certified.metrics
    assert certified.metrics["float_projection_failure_reasons"] == (
        "objective_recomputation_mismatch",
    )
