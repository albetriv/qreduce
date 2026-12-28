"""Keep the solve audit trail and expose a float projection for interoperability."""

from dataclasses import replace

from qreduce.status import (
    AdoptionStatus,
    ClassicalSolverStatus,
    PipelineStage,
    PostcheckStatus,
    RunStatus,
    TerminalReason,
)

from ..models import PortfolioVariableMapping
from ..postcheck import validate_portfolio_solution
from .bounds import objective


def _clear_numerical_metrics(metrics):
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


def publish(problem, candidate, outcome, diagnostic=None):
    """Publish no official portfolio unless the exact witness passed Lean."""
    ref = outcome.certified_solution if outcome is not None else None
    metrics = dict(candidate.metrics)
    if ref is None:
        _clear_numerical_metrics(metrics)
        return replace(
            candidate,
            run_result=replace(
                candidate.run_result,
                run_status=RunStatus.FAILED,
                stage=PipelineStage.CERTIFICATION,
                terminal_reason=TerminalReason.CERTIFICATION_FAILED,
                adoption_status=AdoptionStatus.NOT_ADOPTED,
                diagnostic_message=diagnostic
                or "Certification did not select a portfolio",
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

    mapping = PortfolioVariableMapping.for_problem(problem)
    values = {}
    for asset, x, delta in zip(problem.asset_ids, ref.x, ref.delta, strict=True):
        values[mapping.x_variable_by_asset[asset]] = float(x)
        values[mapping.delta_variable_by_asset[asset]] = float(delta)
    solve = candidate.classical_result
    value = float(objective(problem, ref.x))
    check = validate_portfolio_solution(
        problem,
        values,
        candidate.cumulative_fixing_manifest,
        candidate.resolved_config.classical_solve,
        value,
    )
    status = (
        solve.classical_solver_status
        if solve.is_time_limited
        else ClassicalSolverStatus.FEASIBLE
    )
    run_result = replace(
        candidate.run_result,
        classical_solver_status=status,
        terminal_reason=solve.terminal_reason,
    )
    # These claims belonged to the numerical candidate, not the exact witness.
    result = replace(
        candidate,
        run_result=run_result,
        domain_evaluation_metrics=(),
        original_primal_bound=None,
        original_dual_bound=None,
        original_bound_provenance="none",
        original_problem_optimality_claim="none",
        residual_problem_optimality_claim="unavailable",
    )
    if not check.postcheck_feasible:
        # The exact witness is still adopted. Do not expose its failed float
        # projection as a usable classical result or reuse the incumbent check.
        _clear_numerical_metrics(metrics)
        metrics["float_projection_failure_reasons"] = check.failure_reasons
        return replace(
            result,
            run_result=replace(
                run_result,
                run_status=RunStatus.PARTIAL_SUCCESS,
                stage=PipelineStage.CERTIFICATION,
                postcheck_status=PostcheckStatus.UNAVAILABLE,
                diagnostic_message="Certified rational witness adopted; float projection omitted",
            ),
            classical_result=None,
            postcheck_result=None,
            metrics=metrics,
        )
    projection = replace(
        solve,
        classical_solver_status=status,
        variable_values=values,
        objective_value=value,
        is_optimal=False,
        best_bound=None,
        gap=None,
        diagnostic_message="Float projection of the certified rational witness",
    )
    metrics.update(
        objective_value=value,
        objective_recomputed=check.objective_recomputed,
        best_bound=None,
        solver_gap=None,
        postcheck_feasible=check.postcheck_feasible,
        postcheck_failure_reasons=check.failure_reasons,
    )
    return replace(
        result,
        classical_result=projection,
        postcheck_result=check,
        residual_problem_optimality_claim="feasible_incumbent",
        metrics=metrics,
    )
