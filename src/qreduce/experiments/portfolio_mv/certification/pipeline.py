"""Single-pass Portfolio MV certification before atomic artifact publication."""

import os
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from threading import TIMEOUT_MAX
from time import perf_counter

from qreduce.experiments.artifacts import CERTIFICATE_FILES
from qreduce.experiments.workflow import run_workflow
from qreduce.status import AdoptionStatus

from ..adapter import MeanVariancePortfolioAdapter
from .application import AssessmentTimeout, apply_candidate
from .bounds import check_time
from .interact import LeanSession
from .publish import publish
from .quality import VerificationStatus


class TimedAdapter(MeanVariancePortfolioAdapter):
    """Measure graph construction without changing the similarity policy."""

    graph_seconds = 0.0

    def build_conflict_graph(self, problem, state=None):
        """Time the same graph call used by the heuristic workflow."""
        start = perf_counter()
        try:
            return super().build_conflict_graph(problem, state)
        finally:
            self.graph_seconds += perf_counter() - start


def _record_proof(report, outcome, request):
    first, last = outcome.initial, outcome.final_check
    checks = [first, last] if last else [first]
    proof = last if last and request.target == "solution" else first
    decision = outcome.decision
    evidence = {}
    for filename, check in zip(CERTIFICATE_FILES, checks, strict=False):
        if check.verification.data is not None:
            evidence[filename] = check.verification.data
    report.update(
        verification_status=proof.verification.status.value,
        adoption_action=decision.action,
        threshold_met=decision.threshold_met,
        diagnostic=proof.verification.diagnostic,
        generation_seconds=sum(c.generation_seconds for c in checks),
        verification_seconds=sum(c.verification.seconds for c in checks),
        certificate_bytes=sum(map(len, evidence.values())),
        verifier_version=proof.verification.version,
        certificate_reference=proof.verification.certificate_reference
        if proof.valid
        else None,
        checks=[
            {
                "target": c.request.target,
                "status": c.verification.status.value,
                "reference": c.verification.certificate_reference,
                "diagnostic": c.verification.diagnostic,
                "certificate_bytes": len(c.verification.data or b""),
            }
            for c in checks
        ],
    )
    if first.estimate:
        report.update(
            method="global" if first.estimate.direct else "joint_conditional",
            conditional_generated=len(first.estimate.conditional),
            conditional_verified=(
                len(first.manifest.excluded_item_ids)
                if first.valid
                and first.decision.threshold_met
                and not first.estimate.direct
                else 0
            ),
        )
    if first.valid:
        domain = first.manifest.retained_item_ids
        bound = first.estimate.domain_loss_bound
        report.update(
            certified_max_domain_loss=str(bound),
            domain_certificate_reference=first.verification.certificate_reference,
        )
        if bound <= request.allowed_absolute_loss:
            report.update(
                certified_domain=domain,
                certified_assets=len(domain),
                confirmed_exclusions=len(first.manifest.excluded_item_ids),
                domain_guarantee="safe" if not bound else "bounded",
                domain_origin="certified_rule",
            )
        else:
            report["confirmed_exclusions"] = 0
    if proof.valid:
        report.update(
            primal_bound=str(proof.estimate.upper),
            global_bound=str(proof.estimate.lower),
        )
    # Even on the same domain the numerical incumbent can differ from the witness.
    witness = last or first
    if witness.valid:
        estimate = witness.estimate
        report.update(
            certified_max_reference_solution_loss=str(estimate.solution_loss_bound),
            reference_certificate_reference=witness.verification.certificate_reference,
            solution_witness={
                "x": tuple(map(str, estimate.evidence.reference.x)),
                "delta": estimate.evidence.reference.delta,
            },
        )
    if proof.valid and proof.request.target == request.target:
        loss = (
            proof.estimate.domain_loss_bound
            if request.target == "domain"
            else proof.estimate.solution_loss_bound
        )
        budget = request.allowed_absolute_loss
        report["margin"] = str(budget - loss)
        if budget:
            ratio = 100 * loss / budget
            report["budget_percent"] = str(
                Decimal(ratio.numerator) / Decimal(ratio.denominator)
            )
    return evidence


def process_candidate(problem, adapter, request, candidate, started):
    """Use the original clock and per-solve cap, including for restoration."""
    config = candidate.resolved_config
    budget = config.reduction.max_end_to_end_runtime_seconds
    deadline = started + min(budget or TIMEOUT_MAX, TIMEOUT_MAX)
    manifest = candidate.cumulative_fixing_manifest
    temporary = candidate.classical_result
    report = {
        "mode": request.mode,
        "target": request.target,
        "policy": request.policy,
        "uncertified_exclusion_policy": request.uncertified_exclusion_policy,
        "allowed_absolute_loss": str(request.allowed_absolute_loss),
        "max_absolute_loss": request.max_absolute_loss,
        "time_limit_seconds": request.time_limit_seconds,
        "original_domain": problem.asset_ids,
        "original_assets": len(problem.asset_ids),
        "heuristic_candidate_domain": manifest.retained_item_ids if manifest else None,
        "candidate_assets": len(manifest.retained_item_ids) if manifest else None,
        "proposed_exclusions": len(manifest.excluded_item_ids) if manifest else None,
        "certified_domain": None,
        "final_residual_domain": None,
        "certified_max_domain_loss": None,
        "certified_max_solution_loss": None,
        "certified_max_reference_solution_loss": None,
        "solution_witness_adopted": False,
        "threshold_met": None,
        "adoption_action": "fail",
        "graph_seconds": adapter.graph_seconds,
        "mwis_seconds": candidate.metrics.get("mis_runtime_seconds"),
        "temporary_solve_seconds": temporary.runtime_seconds if temporary else None,
        "final_solve_seconds": None,
    }

    stage = "candidate"

    def solve(selected):
        nonlocal stage
        stage = "residual_solve"
        residual = adapter.restrict_problem(
            problem, selected.retained_item_ids, selected
        )
        check_time(deadline)
        reduction = replace(
            config.reduction,
            max_reduction_rounds=0,
            max_end_to_end_runtime_seconds=deadline - perf_counter() if budget else 0,
        )
        classical = replace(
            config, reduction=reduction, mis_solver_id=None, mis_execution=None
        )
        result = run_workflow(residual, adapter, classical)
        if result.classical_result:
            report["final_solve_seconds"] = (
                report["final_solve_seconds"] or 0
            ) + result.classical_result.runtime_seconds
        return result

    project = Path(
        os.environ.get("QREDUCE_LEAN_PROJECT")
        or Path(__file__).resolve().parents[5] / "lean"
    )
    evidence = {}
    outcome = None
    session = LeanSession(project)
    try:
        with session:
            outcome = apply_candidate(
                problem,
                adapter,
                candidate,
                config.classical_solve,
                request,
                session,
                deadline=deadline,
                solve=solve,
            )
    except (TimeoutError, ValueError) as error:
        report.update(
            diagnostic=str(error),
            verification_status=VerificationStatus.NOT_RUN.value,
            failure_stage=stage,
            failure_reason="timeout"
            if isinstance(error, TimeoutError)
            else "invalid_run",
        )
        if isinstance(error, AssessmentTimeout):
            report.update(
                timeout_stage=error.stage,
                failure_stage=error.stage,
                verification_status=error.verification_status.value,
                generation_seconds=error.generation_seconds,
                verification_seconds=error.verification_seconds,
            )
    else:
        evidence = _record_proof(report, outcome, request)
        if not report["threshold_met"]:
            report.update(
                failure_stage="final" if outcome.final_check else "initial",
                failure_reason=report["verification_status"],
            )
    report.update(
        verifier_sha256=session.binary_sha256, startup_seconds=session.startup_seconds
    )
    result = publish(problem, candidate, outcome, report.get("diagnostic"))
    if (
        perf_counter() >= deadline
        and result.run_result.adoption_status == AdoptionStatus.ADOPTED
    ):
        result = publish(problem, candidate, None, "End-to-end budget exhausted")
        report.update(
            failure_stage="publication",
            failure_reason="end_to_end_timeout",
            diagnostic="End-to-end budget exhausted",
        )
    if result.run_result.adoption_status != AdoptionStatus.ADOPTED:
        report.update(adoption_action="fail", threshold_met=False)
        if not report.get("failure_stage"):
            report.update(
                failure_stage="publication",
                failure_reason="publication_failed",
                diagnostic=result.run_result.diagnostic_message,
            )
    else:
        if (
            request.target == "solution"
            and report["adoption_action"] == "adopt_certified"
        ):
            report.update(
                solution_witness_adopted=True,
                certified_max_solution_loss=report[
                    "certified_max_reference_solution_loss"
                ],
                solution_certificate_reference=report[
                    "reference_certificate_reference"
                ],
            )
        retained = result.final_retained_item_ids
        restored = sorted(set(retained) - set(manifest.retained_item_ids))
        report.update(
            final_residual_domain=retained,
            final_assets=len(retained),
            reinsertions=len(restored),
            reinserted_assets=restored,
        )
    elapsed = perf_counter() - started
    report["total_seconds"] = elapsed
    metrics = dict(
        result.metrics, certification=report, end_to_end_runtime_seconds=elapsed
    )
    return replace(result, metrics=metrics), evidence
