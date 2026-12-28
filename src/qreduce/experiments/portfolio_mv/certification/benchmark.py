"""Compare local Portfolio MV workflows with optional LeanInteract checks."""

import json
from dataclasses import replace
from fractions import Fraction
from math import isfinite
from time import perf_counter

from qreduce.experiments.configuration import ExperimentConfig
from qreduce.experiments.workflow import ExperimentWorkflowResult, run_workflow
from qreduce.models import RunIdentity
from qreduce.status import AdoptionStatus, PostcheckStatus, TerminalReason

from ..generator import default_generation_policy
from ..inputs import (
    SyntheticPortfolioInputs,
    build_synthetic_portfolio_inputs,
    default_reduction_policy,
)
from .application import AssessmentTimeout, apply_candidate
from .interact import LeanSession
from .prototype import evaluate
from .quality import (
    AdoptionPolicy,
    QualityRequest,
    QualityTarget,
    UncertifiedExclusionPolicy,
    VerificationStatus,
)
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


_TIMEOUTS = {
    TerminalReason.MIS_EXECUTION_TIME_LIMIT_EXHAUSTED,
    TerminalReason.REDUCTION_TIME_LIMIT_EXHAUSTED,
    TerminalReason.END_TO_END_TIME_LIMIT_EXHAUSTED,
    TerminalReason.CLASSICAL_SOLVER_TIME_LIMITED,
}


def _summary(result: ExperimentWorkflowResult, elapsed: float, budget: float) -> dict:
    run = result.run_result
    solve = result.classical_result
    check = result.postcheck_result
    counts = result.residual_variable_counts
    status = run.run_status.value
    if (
        elapsed >= budget
        or run.terminal_reason in _TIMEOUTS
        or (solve and solve.is_time_limited)
    ):
        status = "timeout"
    objective = None
    if (
        run.adoption_status == AdoptionStatus.ADOPTED
        and run.postcheck_status == PostcheckStatus.PASSED
        and check
        and check.postcheck_feasible
    ):
        objective = check.objective_recomputed
    return {
        "status": status,
        "reason": run.terminal_reason.value
        if run.terminal_reason
        else run.diagnostic_message,
        "solver_status": run.classical_solver_status.value,
        "postcheck": run.postcheck_status.value,
        "objective": objective,
        "assets": len(result.final_retained_item_ids) if counts else None,
        "variables": counts.to_dict() if counts else None,
        "solve_seconds": solve.runtime_seconds if solve else None,
        "total_seconds": elapsed,
    }


def _remaining(deadline: float) -> float:
    remaining = deadline - perf_counter()
    if remaining <= 0:
        raise TimeoutError("End-to-end budget exhausted")
    return remaining


def _solve_expansion(inputs, baseline, manifest, deadline, label):
    # Always rebuild from the original: old fixings must be reversible.
    retained = manifest.retained_item_ids
    residual = inputs.adapter.restrict_problem(inputs.problem, retained, manifest)
    remaining = _remaining(deadline)
    config = replace(
        baseline,
        run_identity=RunIdentity(f"portfolio-mv-{label}"),
        reduction=replace(baseline.reduction, max_end_to_end_runtime_seconds=remaining),
        classical_solve=replace(
            inputs.config.classical_solve, time_limit_seconds=remaining
        ),
    )
    final = run_workflow(residual, inputs.adapter, config)
    if set(final.final_retained_item_ids) != set(retained):
        raise ValueError("Solver used a different residual domain")
    return final


def _checked_summary(d, outcome, request, started, budget):
    first, last = outcome.initial, outcome.final_check
    decision, final = outcome.decision, outcome.final
    result = first.estimate
    proof = last if last and request.target == "solution" else first
    verification = proof.verification
    checks = (first, last) if last else (first,)
    d.update(
        target=request.target,
        verification_status=verification.status.value,
        verification_seconds=sum(c.verification.seconds for c in checks),
        prototype_seconds=sum(c.generation_seconds for c in checks),
        verifier_version=verification.version,
        certificate_reference=verification.certificate_reference
        if proof.valid
        else None,
        initial_verification_status=first.verification.status.value,
        initial_target=first.request.target,
        initial_certificate_reference=first.verification.certificate_reference
        if first.valid
        else None,
        final_verification_status=last.verification.status.value if last else None,
        final_diagnostic=last.verification.diagnostic if last else None,
        final_certificate_reference=last.verification.certificate_reference
        if last and last.valid
        else None,
        diagnostic=verification.diagnostic,
        adoption_action=decision.action,
        threshold_met=decision.threshold_met,
        certified_reduction=False,
        certified_max_domain_loss=None,
        certified_max_reference_solution_loss=None,
        certified_max_solution_loss=None,
        certified_solution_objective=None,
        checked_exclusions=[],
        total_seconds=perf_counter() - started,
    )
    if result:
        d.update(
            direct=result.direct,
            domain_loss_bound=float(result.domain_loss_bound),
            reference_solution_loss_bound=float(result.solution_loss_bound),
            upper=float(result.upper),
            lower=float(result.lower),
        )
    if first.valid:
        d.update(
            checked_exclusions=list(first.manifest.excluded_item_ids),
            certified_max_reference_solution_loss=str(result.solution_loss_bound),
        )
    if final is None:
        if verification.status in (
            VerificationStatus.VERIFICATION_TIMEOUT,
            VerificationStatus.GENERATION_TIMEOUT,
        ):
            d["status"] = "timeout"
        d["reason"] = verification.diagnostic or "Requested quality not established"
        return d
    summary = _summary(final, perf_counter() - started, budget)
    summary.pop("solve_seconds")
    d.update(summary)
    d["reinserted"] = len(final.final_retained_item_ids) - len(
        outcome.candidate.final_retained_item_ids
    )
    if summary["status"] == "timeout":
        d.update(threshold_met=False, adoption_action="fail", objective=None)
    elif decision.action != "adopt_certified":
        d.update(status="fallback", reason=verification.diagnostic)
    elif summary["status"] == "success":
        d.update(
            certified_max_domain_loss=str(result.domain_loss_bound),
            certified_reduction=bool(first.manifest.excluded_item_ids),
        )
        if outcome.certified_solution is not None:
            witness = (last or first).estimate
            d["certified_max_reference_solution_loss"] = str(
                witness.solution_loss_bound
            )
            if request.target == "solution":
                d.update(
                    certified_max_solution_loss=str(witness.solution_loss_bound),
                    certified_solution_objective=str(witness.upper),
                    objective=float(witness.upper),
                )
    return d


def _assess_run(
    inputs: SyntheticPortfolioInputs,
    baseline: ExperimentConfig,
    candidate: ExperimentWorkflowResult,
    b: dict,
    epsilon: Fraction,
    started: float,
    *,
    checker: LeanSession | None = None,
    request: QualityRequest | None = None,
    label: str = "D",
) -> dict:
    problem, adapter, config = inputs.problem, inputs.adapter, inputs.config
    budget = config.reduction.max_end_to_end_runtime_seconds
    deadline = started + budget
    manifest = candidate.cumulative_fixing_manifest
    solve = candidate.classical_result
    d: dict = {
        "status": "failed",
        "objective": None,
        "assets": None,
        "variables": None,
        "postcheck": "not_run",
        "solver_status": "not_run",
        "direct": None,
        "domain_loss_bound": None,
        "reference_solution_loss_bound": None,
        "upper": None,
        "lower": None,
        "reinserted": None,
        "prototype_seconds": None,
        "final_solve_seconds": None,
        "initial_seconds": b["total_seconds"],
        "total_seconds": b["total_seconds"],
    }
    if b["status"] == "timeout":
        return {**d, "status": "timeout", "reason": "Initial solve timed out"}
    if b["objective"] is None or manifest is None or solve is None:
        return {**d, "reason": "No postchecked candidate"}

    try:
        _remaining(deadline)
        if checker is not None and request is not None:
            d["solve_attempts"] = []

            def solve_selected(selected):
                # Keep costs even if the subsequent proof prevents adoption.
                run = _solve_expansion(inputs, baseline, selected, deadline, label)
                runtime = (
                    run.classical_result.runtime_seconds
                    if run.classical_result
                    else None
                )
                d["solve_attempts"].append(
                    {
                        "assets": len(run.final_retained_item_ids),
                        "reinserted": len(run.final_retained_item_ids)
                        - len(manifest.retained_item_ids),
                        "solve_seconds": runtime,
                        "postcheck": run.run_result.postcheck_status.value,
                    }
                )
                d["final_solve_seconds"] = runtime
                return run

            outcome = apply_candidate(
                problem,
                adapter,
                candidate,
                config.classical_solve,
                request,
                checker,
                deadline=deadline,
                solve=solve_selected,
            )
            return _checked_summary(d, outcome, request, started, budget)
        before = perf_counter()
        stage_deadline = deadline
        if request and request.time_limit_seconds:
            stage_deadline = min(deadline, before + request.time_limit_seconds)
        try:
            result = evaluate(
                problem,
                manifest,
                solve.variable_values,
                config.classical_solve,
                epsilon,
                deadline=stage_deadline,
            )
        finally:
            d["prototype_seconds"] = perf_counter() - before
        _remaining(stage_deadline)
        retained = result.retained
        previous = set(manifest.retained_item_ids)
        if not previous.issubset(retained) or len(set(retained)) != len(retained):
            raise ValueError("Prototype must preserve the candidate domain")
        d.update(
            direct=result.direct,
            reinserted=len(retained) - len(previous),
            domain_loss_bound=float(result.domain_loss_bound),
            reference_solution_loss_bound=float(result.solution_loss_bound),
            upper=float(result.upper),
            lower=float(result.lower),
        )
        final = candidate
        if d["reinserted"]:
            expanded = adapter.build_fixing_manifest(problem, retained)
            final = _solve_expansion(inputs, baseline, expanded, deadline, label)
        summary = _summary(final, perf_counter() - started, budget)
        solve_seconds = summary.pop("solve_seconds")
        if d["reinserted"]:
            d["final_solve_seconds"] = solve_seconds
        d.update(summary)
    except (TimeoutError, ValueError) as error:
        if isinstance(error, AssessmentTimeout):
            d.update(
                timeout_stage=error.stage,
                verification_status=error.verification_status.value,
                verification_seconds=error.verification_seconds,
                prototype_seconds=error.generation_seconds,
                adoption_action="fail",
                threshold_met=False,
                certified_reduction=False,
                certified_max_domain_loss=None,
                certified_max_solution_loss=None,
                certificate_reference=None,
                checked_exclusions=[],
            )
        d.update(
            status="timeout" if isinstance(error, TimeoutError) else "failed",
            reason=str(error),
        )
        d["total_seconds"] = perf_counter() - started
    return d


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
    target: QualityTarget = "domain",
    adoption_policy: AdoptionPolicy = "strict",
    exclusion_policy: UncertifiedExclusionPolicy = "restore_uncertified",
) -> dict:
    """Measure A (full), B (one round) and D (B plus numerical evaluation).

    With a checker, C and E add Lean to the full and reduced runs. These
    comparisons use a finite positive loss threshold and default to the domain
    target. Solution proofs cover only the exact reconstructed witness, not the
    solver's floating-point objective.
    Each case has a positive wall-clock budget excluding input generation. D
    includes B once. Deltas are signed differences of postchecked objectives,
    not optimality gaps. The prototype's solution bound refers to its reference,
    not to a subsequent SCIP solution on an expanded domain.
    """
    if isinstance(seconds, bool) or not isfinite(seconds) or seconds <= 0:
        raise ValueError("seconds must be finite and positive")
    request = QualityRequest(
        mode="certified_bounded",
        max_absolute_loss=loss,
        time_limit_seconds=certification_seconds,
        target=target,
        policy=adoption_policy,
        uncertified_exclusion_policy=exclusion_policy,
    )
    epsilon = request.allowed_absolute_loss
    assert epsilon is not None
    policy = replace(
        default_reduction_policy(asset_count), max_end_to_end_runtime_seconds=seconds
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
    d = _assess_run(inputs, baseline, candidate, b, epsilon, started, request=request)
    additional = {}
    if checker is not None:
        for label, initial, summary in (("C", full, a), ("E", candidate, b)):
            # Reuse the same initial solve; neither the other variants nor
            # their verification times consume this variant's budget.
            startup = checker.startup_seconds
            launch = checker.launch_seconds
            handshake = checker.handshake_seconds
            additional[label] = _assess_run(
                inputs,
                baseline,
                initial,
                summary,
                epsilon,
                perf_counter() - summary["total_seconds"],
                checker=checker,
                request=request,
                label=label,
            )
            additional[label].update(
                backend="lean_interact",
                startup_seconds=checker.startup_seconds - startup,
                launch_seconds=checker.launch_seconds - launch,
                handshake_seconds=checker.handshake_seconds - handshake,
            )
    for case in (b, d, *additional.values()):
        case["delta_vs_baseline"] = (
            case["objective"] - a["objective"]
            if case["objective"] is not None and a["objective"] is not None
            else None
        )
        case["excluded"] = (
            asset_count - case["assets"] if case["assets"] is not None else None
        )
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
        "A": a,
        "B": b,
        "D": d,
        **additional,
    }
