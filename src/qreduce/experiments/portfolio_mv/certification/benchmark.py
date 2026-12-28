"""Benchmark full and reduced Portfolio MV solves outside production adoption."""

import json
from dataclasses import replace
from fractions import Fraction
from math import isfinite
from time import perf_counter

from qreduce.experiments.workflow import ExperimentWorkflowResult, run_workflow
from qreduce.status import AdoptionStatus, PostcheckStatus, TerminalReason

from ..generator import default_generation_policy
from ..inputs import (
    SyntheticPortfolioInputs,
    build_synthetic_portfolio_inputs,
    default_reduction_policy,
)
from .application import apply_candidate
from .bounds import check_time
from .interact import LeanSession
from .prototype import evaluate
from .quality import QualityRequest
from .quality import VerificationStatus as Status
from .verifier import Verification


def compare_checkers(
    session: LeanSession, verification: Verification, *, deadline: float
) -> dict:
    """Time two warm replays of identical evidence, never used for adoption."""
    if verification.data is None:
        raise ValueError("Missing certificate for comparison")
    body = json.loads(verification.data)
    before = session.startup_seconds
    session.warm_up(deadline=deadline)
    result = {
        "certificate_reference": verification.certificate_reference,
        "startup_seconds": session.startup_seconds - before,
    }
    replies = []
    for mode in ("reference", "scaled"):
        start = perf_counter()
        replies.append(
            session.check(body, deadline=deadline, reference=mode == "reference")
        )
        result[f"{mode}_seconds"] = perf_counter() - start
    if replies[0] != replies[1]:
        raise ValueError("Lean checker disagreement on identical evidence")
    return {**result, **replies[0]}


_WORKFLOW_TIMEOUTS = {
    TerminalReason.MIS_EXECUTION_TIME_LIMIT_EXHAUSTED,
    TerminalReason.REDUCTION_TIME_LIMIT_EXHAUSTED,
    TerminalReason.END_TO_END_TIME_LIMIT_EXHAUSTED,
    TerminalReason.CLASSICAL_SOLVER_TIME_LIMITED,
}
_CERTIFICATION_TIMEOUTS = {
    Status.END_TO_END_TIMEOUT,
    Status.GENERATION_TIMEOUT,
    Status.VERIFICATION_TIMEOUT,
}


def _summary(result: ExperimentWorkflowResult, elapsed: float, budget: float) -> dict:
    run = result.run_result
    solve = result.classical_result
    check = result.postcheck_result
    counts = result.residual_variable_counts
    reason = (solve.terminal_reason if solve else None) or run.terminal_reason
    status = run.run_status.value
    if (
        elapsed >= budget
        or run.terminal_reason in _WORKFLOW_TIMEOUTS
        or (solve and solve.is_time_limited)
    ):
        status = "timeout"
    objective = None
    if (
        run.adoption_status == AdoptionStatus.ADOPTED
        and run.postcheck_status == PostcheckStatus.PASSED
        and check
        and check.postcheck_feasible
        and elapsed < budget
        and run.terminal_reason != TerminalReason.END_TO_END_TIME_LIMIT_EXHAUSTED
    ):
        objective = check.objective_recomputed
    return {
        "status": status,
        "reason": run.diagnostic_message or (reason.value if reason else None),
        "solver_terminal_reason": reason.value if reason else None,
        "solver_time_limited": solve.is_time_limited if solve else None,
        "solver_status": run.classical_solver_status.value,
        "solver_seconds": solve.runtime_seconds if solve else None,
        "postcheck": run.postcheck_status.value,
        "objective": objective,
        "solver_optimal": bool(solve and solve.is_optimal and status == "success"),
        "assets": len(result.final_retained_item_ids) if counts else None,
        "variables": counts.to_dict() if counts else None,
        "total_seconds": elapsed,
    }


def _numerical_summary(inputs, candidate, summary, request, started, deadline):
    report = dict(
        summary,
        status="failed",
        objective=None,
        generation_seconds=0.0,
        upper_bound=None,
        lower_bound=None,
        gap=None,
    )
    before = perf_counter()
    if before >= deadline or summary["solver_terminal_reason"] == (
        TerminalReason.END_TO_END_TIME_LIMIT_EXHAUSTED.value
    ):
        return dict(report, status="timeout", reason="End-to-end deadline reached")
    manifest, solve = candidate.cumulative_fixing_manifest, candidate.classical_result
    if manifest is None or solve is None or summary["objective"] is None:
        return dict(report, reason="No usable postchecked portfolio")
    limit = (
        min(deadline, before + request.time_limit_seconds)
        if request.time_limit_seconds
        else deadline
    )
    try:
        estimate = evaluate(
            inputs.problem,
            manifest,
            solve.variable_values,
            candidate.resolved_config.classical_solve,
            request.allowed_absolute_loss,
            deadline=limit,
        )
        check_time(limit)
        report.update(
            status="success",
            reason=None,
            objective=float(estimate.upper),
            upper_bound=str(estimate.upper),
            lower_bound=str(estimate.lower),
            gap=str(estimate.upper - estimate.lower),
        )
    except (TimeoutError, ValueError, ArithmeticError) as error:
        report.update(
            status="timeout" if isinstance(error, TimeoutError) else "failed",
            reason=str(error),
        )
    finished = perf_counter()
    return dict(
        report, generation_seconds=finished - before, total_seconds=finished - started
    )


def _checked_summary(inputs, candidate, summary, request, checker, started, deadline):
    startup = checker.startup_seconds
    launch = checker.launch_seconds
    handshake = checker.handshake_seconds
    outcome = apply_candidate(
        inputs.problem,
        inputs.adapter,
        candidate,
        candidate.resolved_config.classical_solve,
        request,
        checker,
        deadline=deadline,
    )
    proof = outcome.assessment
    verification = proof.verification
    status, diagnostic = verification.status, verification.diagnostic
    finished = perf_counter()
    if finished >= deadline:
        status, diagnostic = Status.END_TO_END_TIMEOUT, "End-to-end deadline reached"
    adopted = status == Status.VERIFIED and outcome.certified_solution is not None
    valid = status in (Status.VERIFIED, Status.INSUFFICIENT_BOUND)

    def exact(value):
        return str(value) if valid and value is not None else None

    return dict(
        summary,
        status="success"
        if adopted
        else "timeout"
        if status in _CERTIFICATION_TIMEOUTS
        else "failed",
        reason=diagnostic,
        adopted=adopted,
        diagnostic=diagnostic,
        objective=float(verification.upper_bound)
        if adopted and verification.upper_bound is not None
        else None,
        verification_status=status.value,
        upper_bound=exact(verification.upper_bound),
        lower_bound=exact(verification.lower_bound),
        gap=exact(verification.gap),
        certificate_reference=verification.certificate_reference if valid else None,
        verifier_version=verification.version,
        generation_seconds=proof.generation_seconds,
        verification_seconds=verification.seconds,
        total_seconds=finished - started,
        backend="lean_interact",
        startup_seconds=checker.startup_seconds - startup,
        launch_seconds=checker.launch_seconds - launch,
        handshake_seconds=checker.handshake_seconds - handshake,
    )


def _add_comparisons(cases, asset_count):
    """Use SCIP objectives as numerical references, never as proof inputs."""
    a, b = cases["A"], cases["B"]
    full_objective = a["objective"]
    full_reference = full_objective if a["solver_optimal"] else None
    reduced_reference = b["objective"] if b["solver_optimal"] else None
    for label, case in cases.items():
        if label == "A":
            continue
        assets = case["assets"]
        value = case["objective"]
        case["excluded"] = asset_count - assets if assets is not None else None
        case["delta_vs_baseline"] = (
            value - full_objective
            if value is not None and full_objective is not None
            else None
        )
        # C uses the full domain. B, D, and E share the same reduced domain.
        residual_reference = full_reference if label == "C" else reduced_reference
        case["estimated_domain_loss"] = (
            residual_reference - full_reference
            if residual_reference is not None and full_reference is not None
            else None
        )
        if label != "B":
            # Even an insufficient checked bound describes the checked witness.
            # Report it as a benchmark observation, not as an adopted objective.
            upper, lower = case["upper_bound"], case["lower_bound"]
            case["estimated_solution_loss"] = (
                float(Fraction(upper)) - full_reference
                if upper is not None and full_reference is not None
                else None
            )
            case["estimated_bound_conservatism"] = (
                full_reference - float(Fraction(lower))
                if lower is not None and full_reference is not None
                else None
            )


def measure(
    asset_count: int = 12,
    seed: int = 42,
    lower_bound: float = 0.0,
    loss: str = "0.0001",
    seconds: float = 10.0,
    *,
    upper_bound: float = 0.7,
    min_selected_assets: int | None = None,
    max_selected_assets: int | None = None,
    risk_aversion: float = 1.0,
    checker: LeanSession | None = None,
    certification_seconds: float | None = None,
) -> dict:
    """Compare A (full solve), B (reduced solve), and D (B + unverified evidence).

    With a checker, C and E add one production assessment to A and B,
    respectively. No assessment can alter the solved domain or start another
    solve. The baseline is diagnostic only. The numerical estimates of domain
    loss, witness loss, and bound conservatism use SCIP-optimal reference
    objectives when available. They are signed; tiny negative values can result
    from numerical solver tolerances. D's evidence is never formally checked.
    Each case has a wall-clock budget excluding input generation, with the
    cost of its reused solve charged once. The sessions can be cold or warm.
    """
    if isinstance(seconds, bool) or not isfinite(seconds) or seconds <= 0:
        raise ValueError("seconds must be finite and positive")
    request = QualityRequest(
        max_absolute_loss=loss, time_limit_seconds=certification_seconds
    )
    policy = replace(
        default_reduction_policy(asset_count),
        max_end_to_end_runtime_seconds=seconds,
        max_recovery_attempts=0,
    )
    generation = default_generation_policy(asset_count, random_seed=seed)

    def build(label: str, rounds: int, **kwargs) -> SyntheticPortfolioInputs:
        return build_synthetic_portfolio_inputs(
            f"portfolio-mv-{label}",
            asset_count=asset_count,
            generation_policy=generation,
            lower_bound=lower_bound,
            upper_bound=upper_bound,
            risk_aversion=risk_aversion,
            min_selected_assets=min_selected_assets,
            max_selected_assets=max_selected_assets,
            reduction_policy=replace(policy, max_reduction_rounds=rounds),
            classical_solver_id="scip",
            classical_time_limit_seconds=seconds,
            **kwargs,
        )

    baseline = build("A", 0).config
    inputs = build("B", 1, mis_solver_id="dwave_simulated_annealing")
    started = perf_counter()
    full = run_workflow(inputs.problem, inputs.adapter, baseline)
    a = _summary(full, perf_counter() - started, seconds)

    started = perf_counter()
    candidate = run_workflow(inputs.problem, inputs.adapter, inputs.config)
    b = _summary(candidate, perf_counter() - started, seconds)
    b["mis_seconds"] = candidate.metrics.get("mis_runtime_seconds")
    d = _numerical_summary(inputs, candidate, b, request, started, started + seconds)
    cases = {"A": a, "B": b, "D": d}
    if checker is not None:
        for label, initial, summary in (("C", full, a), ("E", candidate, b)):
            # Charge only the reused solve and this variant's own assessment.
            started = perf_counter() - summary["total_seconds"]
            cases[label] = _checked_summary(
                inputs, initial, summary, request, checker, started, started + seconds
            )
    _add_comparisons(cases, asset_count)
    return {
        "asset_count": asset_count,
        "seed": seed,
        "lower_bound": lower_bound,
        "upper_bound": upper_bound,
        "risk_aversion": risk_aversion,
        "min_selected_assets": min_selected_assets,
        "max_selected_assets": max_selected_assets,
        "loss": str(loss),
        "seconds": seconds,
        **cases,
    }
