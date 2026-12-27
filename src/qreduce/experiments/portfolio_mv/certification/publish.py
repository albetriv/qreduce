"""Publish the selected MV portfolio without rewriting the reduction audit trail."""

from dataclasses import replace
from math import isfinite

from qreduce.domains import LogicalVariableCounts
from qreduce.experiments.workflow import ExperimentWorkflowResult
from qreduce.status import (
    AdoptionStatus,
    ClassicalSolverStatus,
    PipelineStage,
    RunStatus,
    TerminalReason,
)

from ..models import PortfolioProblem, PortfolioVariableMapping
from ..postcheck import validate_portfolio_solution
from .application import Outcome
from .bounds import objective
from .reference import Reference, check_reference


def _failed(run: ExperimentWorkflowResult, message: str) -> ExperimentWorkflowResult:
    metrics = dict(run.metrics)
    for key in (
        "objective_value",
        "objective_recomputed",
        "best_bound",
        "solver_gap",
        "classical_solver_claimed_feasible",
        "postcheck_feasible",
        "postcheck_failure_reasons",
    ):
        metrics.pop(key, None)
    return replace(
        run,
        run_result=replace(
            run.run_result,
            run_status=RunStatus.FAILED,
            stage=PipelineStage.CERTIFICATION,
            terminal_reason=TerminalReason.CERTIFICATION_FAILED,
            adoption_status=AdoptionStatus.NOT_ADOPTED,
            diagnostic_message=message,
        ),
        classical_result=None,
        postcheck_result=None,
        domain_evaluation_metrics=None,
        original_primal_bound=None,
        original_dual_bound=None,
        original_bound_provenance="none",
        original_problem_optimality_claim="none",
        residual_problem_optimality_claim="unavailable",
        metrics=metrics,
    )


def _project(
    problem: PortfolioProblem, run: ExperimentWorkflowResult, ref: Reference
) -> ExperimentWorkflowResult:
    manifest = run.cumulative_fixing_manifest
    solve = run.classical_result
    if manifest is None or solve is None:
        raise ValueError("Missing final portfolio or manifest")
    check_reference(problem, manifest, ref)
    mapping = PortfolioVariableMapping.for_problem(problem)
    values = {}
    for asset, x, delta in zip(problem.asset_ids, ref.x, ref.delta, strict=True):
        values[mapping.x_variable_by_asset[asset]] = float(x)
        values[mapping.delta_variable_by_asset[asset]] = float(delta)
    value = float(objective(problem, ref.x))
    check = validate_portfolio_solution(
        problem, values, manifest, run.resolved_config.classical_solve, value
    )
    if (
        not check.postcheck_feasible
        or check.objective_recomputed is None
        or not isfinite(check.objective_recomputed)
    ):
        raise ValueError(f"Projected witness failed postcheck: {check.failure_reasons}")
    if values != solve.variable_values:
        # A feasible reconstruction is not an optimum reported by the backend.
        solve = replace(
            solve,
            classical_solver_status=ClassicalSolverStatus.FEASIBLE,
            terminal_reason=None,
            is_optimal=False,
            is_time_limited=False,
            best_bound=None,
            gap=None,
            variable_values=values,
            diagnostic_message="Float projection of the certified rational witness",
        )
        run = replace(
            run,
            run_result=replace(
                run.run_result,
                run_status=RunStatus.PARTIAL_SUCCESS,
                classical_solver_status=ClassicalSolverStatus.FEASIBLE,
                terminal_reason=None,
            ),
            original_dual_bound=None,
            original_bound_provenance="none",
            original_problem_optimality_claim="none",
            residual_problem_optimality_claim="feasible_incumbent",
        )
    return replace(
        run,
        classical_result=replace(solve, objective_value=value),
        postcheck_result=check,
        original_primal_bound=check.objective_recomputed,
        domain_evaluation_metrics=(),
    )


def publish(
    problem: PortfolioProblem,
    candidate: ExperimentWorkflowResult,
    outcome: Outcome | None,
    diagnostic: str | None = None,
) -> ExperimentWorkflowResult:
    """Keep the original run identity and rounds, publishing only the adopted final."""
    if candidate.run_result.run_status == RunStatus.FAILED:
        return candidate
    if outcome is None or outcome.final is None or outcome.decision.action == "fail":
        return _failed(
            candidate, diagnostic or "Certification did not select a portfolio"
        )

    # Expansion temporarily changes the initial target to domain. Both checks can
    # yield equal decisions; apply_candidate returns the deciding object itself.
    proof = outcome.initial
    if outcome.final_check and outcome.decision is outcome.final_check.decision:
        proof = outcome.final_check
    project = (
        outcome.decision.action == "adopt_certified"
        and proof.request.target == "solution"
    )
    final = outcome.final
    if final is candidate and not project:
        return candidate

    run = candidate
    if final is not candidate:
        manifest = final.cumulative_fixing_manifest
        if manifest is None:
            return _failed(candidate, "Missing final manifest")
        size = len(manifest.retained_item_ids)
        total = len(problem.asset_ids)
        ratio = len(manifest.excluded_item_ids) / total
        metrics = dict(candidate.metrics)
        metrics.update(
            candidate_domain_size=size,
            cumulative_reduction_ratio=ratio,
            round_reduction_ratio=ratio,
            round_count=len(candidate.round_results),
            recovery_attempt_count=len(candidate.recovery_attempts),
            end_to_end_runtime_seconds=sum(
                t
                for result in (candidate, final)
                if isinstance(
                    t := result.metrics.get("end_to_end_runtime_seconds"), (int, float)
                )
            ),
        )
        identity = candidate.run_result
        run = replace(
            final,
            run_result=replace(
                final.run_result,
                run_id=identity.run_id,
                config_hash=identity.config_hash,
                input_hash=identity.input_hash,
                policy_hash=identity.policy_hash,
                round_results=identity.round_results,
            ),
            resolved_config=candidate.resolved_config,
            round_results=candidate.round_results,
            recovery_attempts=candidate.recovery_attempts,
            original_variable_counts=candidate.original_variable_counts
            or LogicalVariableCounts(total, 0, total),
            residual_variable_counts=LogicalVariableCounts(size, 0, size),
            final_retained_item_ids=manifest.retained_item_ids,
            metrics=metrics,
        )
        if manifest.excluded_item_ids:
            # The zero-round solve saw the expanded residual as its entire
            # problem. Its dual bound cannot be promoted to the original MV.
            run = replace(
                run,
                original_dual_bound=None,
                original_bound_provenance="none",
                original_problem_optimality_claim="none",
            )

    if project:
        ref = outcome.certified_solution
        if ref is None:
            return _failed(run, "Missing certified solution witness")
        try:
            run = _project(problem, run, ref)
        except (ValueError, ArithmeticError) as error:
            return _failed(run, str(error))

    solve, check = run.classical_result, run.postcheck_result
    if solve is None or check is None or not check.postcheck_feasible:
        return _failed(run, "Missing postchecked final portfolio")
    metrics = dict(run.metrics)
    metrics.update(
        classical_runtime_seconds=solve.runtime_seconds,
        classical_solver_claimed_feasible=solve.solver_claimed_feasible,
        objective_value=solve.objective_value,
        best_bound=solve.best_bound,
        solver_gap=solve.gap,
        postcheck_feasible=check.postcheck_feasible,
        postcheck_failure_reasons=check.failure_reasons,
        objective_recomputed=check.objective_recomputed,
    )
    return replace(
        run, metrics=metrics, original_primal_bound=check.objective_recomputed
    )
