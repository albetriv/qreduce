"""Apply a joint MV certificate to one postchecked candidate, in memory only."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from time import perf_counter

from qreduce.domains import FixingManifest
from qreduce.experiments.workflow import ExperimentWorkflowResult
from qreduce.models import ClassicalSolveOptions
from qreduce.status import AdoptionStatus, PostcheckStatus

from ..adapter import MeanVariancePortfolioAdapter
from ..models import PortfolioProblem
from .bounds import check_time
from .interact import LeanSession
from .prototype import Estimate, ReferenceUnavailable, evaluate
from .quality import (
    AdoptionDecision,
    QualityRequest,
    VerificationStatus,
    decide_adoption,
)
from .reference import Reference, check_manifest
from .verifier import Verification, verify


@dataclass(frozen=True, slots=True)
class Assessment:
    """Keep the proof tied to the exact witness and joint manifest it checked."""

    manifest: FixingManifest
    request: QualityRequest
    estimate: Estimate | None
    verification: Verification
    decision: AdoptionDecision
    generation_seconds: float

    @property
    def valid(self) -> bool:
        """Include valid weaker bounds for diagnostics, not for adoption."""
        return self.verification.status in (
            VerificationStatus.VERIFIED,
            VerificationStatus.INSUFFICIENT_BOUND,
        )


@dataclass(frozen=True, slots=True)
class Outcome:
    """Separate the heuristic input, joint proof, final solve and adoption."""

    candidate: ExperimentWorkflowResult
    initial: Assessment
    final: ExperimentWorkflowResult | None
    decision: AdoptionDecision
    final_check: Assessment | None = None

    @property
    def certified_solution(self) -> Reference | None:
        """Return only a checked rational portfolio, never the solver's floats."""
        if self.final is None or self.decision.action != "adopt_certified":
            return None
        proof = self.initial if self.final is self.candidate else self.final_check
        if proof and proof.valid and proof.estimate is not None:
            return proof.estimate.evidence.reference
        return None


class AssessmentTimeout(TimeoutError):
    """Keep stage timings for diagnostics, never the late evidence itself."""

    def __init__(
        self, initial: Assessment, final: Assessment | None = None, *, solving=False
    ):
        """Separate solve timeouts from interrupted checks, retaining prior costs."""
        checks = (initial, final) if final else (initial,)
        self.stage = "final" if final else "initial"
        self.verification_status = VerificationStatus.VERIFICATION_TIMEOUT
        if checks[-1].verification.status == VerificationStatus.GENERATION_TIMEOUT:
            self.verification_status = VerificationStatus.GENERATION_TIMEOUT
        if solving:
            self.stage = "restore_solve" if final else "expansion_solve"
            self.verification_status = checks[-1].verification.status
        self.generation_seconds = sum(c.generation_seconds for c in checks)
        self.verification_seconds = sum(c.verification.seconds for c in checks)
        super().__init__(f"Timeout during {self.stage}")


def _validate_run(problem, run, expected):
    manifest = run.cumulative_fixing_manifest
    if run.classical_result and run.classical_result.is_time_limited:
        raise TimeoutError("Portfolio solve timed out")
    if (
        manifest is None
        or run.classical_result is None
        or run.run_result.adoption_status != AdoptionStatus.ADOPTED
        or run.run_result.postcheck_status != PostcheckStatus.PASSED
        or not run.postcheck_result
        or not run.postcheck_result.postcheck_feasible
    ):
        raise ValueError("Missing postchecked portfolio")
    # A zero-round solve can rebuild provenance. Check all actual zero pairs
    # and the partition instead of relying on metadata or retained counts.
    check_manifest(problem, manifest)
    if (
        len(run.final_retained_item_ids) != len(expected.retained_item_ids)
        or set(run.final_retained_item_ids) != set(expected.retained_item_ids)
        or set(manifest.excluded_item_ids) != set(expected.excluded_item_ids)
    ):
        raise ValueError("Solver used a different residual domain")


def _assess(problem, adapter, run, options, request, checker, deadline, *, fixed=False):
    start = perf_counter()
    manifest = run.cumulative_fixing_manifest
    estimate = None
    try:
        estimate = evaluate(
            problem,
            manifest,
            run.classical_result.variable_values,
            options,
            request.allowed_absolute_loss,
            deadline=deadline,
            fixed_domain=fixed,
            allow_reinsertion=request.uncertified_exclusion_policy != "fail",
        )
        if set(estimate.retained) != set(manifest.retained_item_ids):
            if (
                fixed
                or request.uncertified_exclusion_policy == "fail"
                or not set(manifest.retained_item_ids).issubset(estimate.retained)
            ):
                raise ValueError("Unexpected change to the solved domain")
            manifest = adapter.build_fixing_manifest(problem, estimate.retained)
            # The first proof only authorizes solving this expansion. A solution
            # request must be decided on the *next* witness, not this one.
            request = replace(request, target="domain")
        check_time(deadline)
    except (TimeoutError, ValueError, ArithmeticError) as error:
        status = VerificationStatus.GENERATION_FAILED
        if isinstance(error, TimeoutError):
            status = VerificationStatus.GENERATION_TIMEOUT
        elif isinstance(error, ReferenceUnavailable):
            status = VerificationStatus.REFERENCE_UNAVAILABLE
        verification = Verification(status, 0, diagnostic=str(error))
        generation = perf_counter() - start
    else:
        generation = perf_counter() - start
        verification = verify(
            checker,
            problem,
            manifest,
            estimate.evidence.reference,
            estimate,
            request,
            deadline=deadline,
        )
        if perf_counter() >= deadline:
            verification = replace(
                verification,
                status=VerificationStatus.VERIFICATION_TIMEOUT,
                diagnostic="Certification budget exhausted",
            )
    decision = decide_adoption(
        request,
        verification.status,
        certified_max_domain_loss=estimate.domain_loss_bound if estimate else None,
        certified_max_solution_loss=estimate.solution_loss_bound if estimate else None,
    )
    return Assessment(manifest, request, estimate, verification, decision, generation)


def apply_candidate(
    problem: PortfolioProblem,
    adapter: MeanVariancePortfolioAdapter,
    candidate: ExperimentWorkflowResult,
    options: ClassicalSolveOptions,
    request: QualityRequest,
    checker: LeanSession,
    *,
    deadline: float,
    solve: Callable[[FixingManifest], ExperimentWorkflowResult],
) -> Outcome:
    """Assess one reduction or classical control, rebuilding any expanded domain.

    The callback must rebuild from the original using the same overall deadline.
    The optional certification cap covers both checks, not the intervening solve.
    """
    if (
        request.mode == "heuristic"
        or candidate.resolved_config.reduction.max_reduction_rounds not in (0, 1)
    ):
        raise ValueError("Expected a certification request and at most one round")
    check_time(deadline)
    original = candidate.cumulative_fixing_manifest
    _validate_run(problem, candidate, original)
    start = perf_counter()
    cap = request.time_limit_seconds
    limit = min(deadline, start + cap) if cap else deadline
    initial = _assess(problem, adapter, candidate, options, request, checker, limit)
    spent = perf_counter() - start
    if perf_counter() >= deadline:
        raise AssessmentTimeout(initial)
    decision = initial.decision
    if initial.request.target != request.target and not decision.threshold_met:
        # A failed intermediate domain check cannot relax a strict solution request.
        decision = decide_adoption(request, initial.verification.status)
    if decision.action == "fail":
        return Outcome(candidate, initial, None, decision)
    if decision.action == "adopt_heuristic":
        return Outcome(candidate, initial, candidate, decision)
    selected = initial.manifest
    if decision.action == "restore_original":
        selected = adapter.build_fixing_manifest(problem, problem.asset_ids)
    if set(selected.retained_item_ids) == set(original.retained_item_ids):
        return Outcome(candidate, initial, candidate, decision)

    def solve_checked(manifest, previous=None):
        try:
            check_time(deadline)
            run = solve(manifest)
            check_time(deadline)
            _validate_run(problem, run, manifest)
            return run
        except TimeoutError as error:
            raise AssessmentTimeout(initial, previous, solving=True) from error

    final = solve_checked(selected)
    if decision.action == "restore_original":
        return Outcome(candidate, initial, final, decision)

    limit = min(deadline, perf_counter() + cap - spent) if cap else deadline
    final_check = _assess(
        problem,
        adapter,
        final,
        options,
        replace(request, target="solution"),
        checker,
        limit,
        fixed=True,
    )
    if perf_counter() >= deadline:
        raise AssessmentTimeout(initial, final_check)
    if request.target == "solution":
        decision = final_check.decision
        if decision.action == "restore_original" and selected.excluded_item_ids:
            full = adapter.build_fixing_manifest(problem, problem.asset_ids)
            final = solve_checked(full, final_check)
        elif decision.action == "fail":
            final = None
    return Outcome(candidate, initial, final, decision, final_check)
