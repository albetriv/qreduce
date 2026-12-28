"""Check the exact witness reconstructed from one postchecked MV incumbent."""

from dataclasses import dataclass
from time import perf_counter

from qreduce.domains import FixingManifest
from qreduce.experiments.workflow import ExperimentWorkflowResult
from qreduce.models import ClassicalSolveOptions
from qreduce.status import AdoptionStatus, PostcheckStatus, TerminalReason

from ..adapter import MeanVariancePortfolioAdapter
from ..models import PortfolioProblem
from .bounds import check_time
from .interact import LeanSession
from .prototype import Estimate, ReferenceUnavailable, evaluate
from .quality import QualityRequest
from .quality import VerificationStatus as Status
from .reference import Reference, check_manifest
from .verifier import Verification, verify


@dataclass(frozen=True, slots=True)
class Assessment:
    """Tie the verifier result to the evidence and domain it checked."""

    manifest: FixingManifest | None
    request: QualityRequest
    estimate: Estimate | None
    verification: Verification
    generation_seconds: float


@dataclass(frozen=True, slots=True)
class Outcome:
    """A single assessment; no alternate solve or adoption decision."""

    candidate: ExperimentWorkflowResult
    assessment: Assessment

    @property
    def certified_solution(self) -> Reference | None:
        """Only a timely, accepted check can authorize this witness."""
        proof = self.assessment
        if proof.verification.status == Status.VERIFIED and proof.estimate is not None:
            return proof.estimate.evidence.reference
        return None


def apply_candidate(
    problem: PortfolioProblem,
    adapter: MeanVariancePortfolioAdapter,
    candidate: ExperimentWorkflowResult,
    options: ClassicalSolveOptions,
    request: QualityRequest,
    checker: LeanSession,
    *,
    deadline: float,
) -> Outcome:
    """Verify once, using the overall deadline and the optional tighter cap."""
    started = perf_counter()
    limit = (
        min(deadline, started + request.time_limit_seconds)
        if request.time_limit_seconds
        else deadline
    )
    manifest = candidate.cumulative_fixing_manifest
    solve = candidate.classical_result
    generation = 0.0
    estimate = None

    def result(verification):
        return Outcome(
            candidate, Assessment(manifest, request, estimate, verification, generation)
        )

    def reject(status, diagnostic, seconds=0.0):
        return result(Verification(status, seconds, diagnostic=diagnostic))

    if (
        started >= deadline
        or candidate.run_result.terminal_reason
        == TerminalReason.END_TO_END_TIME_LIMIT_EXHAUSTED
    ):
        return reject(Status.END_TO_END_TIMEOUT, "End-to-end deadline reached")
    if (
        solve is None
        or not solve.has_usable_solution
        or candidate.run_result.adoption_status != AdoptionStatus.ADOPTED
        or candidate.run_result.postcheck_status != PostcheckStatus.PASSED
        or not candidate.postcheck_result
        or not candidate.postcheck_result.postcheck_feasible
    ):
        diagnostic = candidate.run_result.diagnostic_message
        return reject(
            Status.CANDIDATE_UNAVAILABLE,
            f"No usable postchecked portfolio: {diagnostic}"
            if diagnostic
            else "No usable postchecked portfolio",
        )
    try:
        if (
            manifest is None
            or tuple(candidate.final_retained_item_ids) != manifest.retained_item_ids
        ):
            raise ValueError("Solver used a different residual domain")
        check_manifest(problem, manifest)
        solved = adapter.build_fixing_manifest(
            problem, candidate.final_retained_item_ids
        )
        if solved.excluded_item_ids != manifest.excluded_item_ids:
            raise ValueError("Solve and certificate have different exclusions")
        if candidate.round_results:
            last = candidate.round_results[-1]
            if last.fixing_manifest is None:
                raise ValueError("Missing manifest from the solver round")
            check_manifest(problem, last.fixing_manifest)
            if set(last.fixing_manifest.excluded_item_ids) != set(
                manifest.excluded_item_ids
            ):
                raise ValueError("Certificate exclusions differ from the solver round")
    except ValueError as error:
        return reject(Status.DOMAIN_MISMATCH, str(error))

    try:
        estimate = evaluate(
            problem,
            manifest,
            solve.variable_values,
            options,
            request.allowed_absolute_loss,
            deadline=limit,
        )
        check_time(limit)
    except (ValueError, ArithmeticError, TimeoutError) as error:
        generation = perf_counter() - started
        if started + generation >= deadline:
            return reject(Status.END_TO_END_TIMEOUT, "End-to-end deadline reached")
        if started + generation >= limit or isinstance(error, TimeoutError):
            return reject(
                Status.GENERATION_TIMEOUT,
                "Certification deadline reached during generation",
            )
        status = (
            Status.REFERENCE_UNAVAILABLE
            if isinstance(error, ReferenceUnavailable)
            else Status.GENERATION_FAILED
        )
        return reject(status, str(error))

    generation = perf_counter() - started
    verification = verify(
        checker,
        problem,
        manifest,
        estimate.evidence.reference,
        estimate,
        request,
        deadline=limit,
    )
    finished = perf_counter()
    if finished >= deadline:
        return reject(
            Status.END_TO_END_TIMEOUT,
            "End-to-end deadline reached",
            verification.seconds,
        )
    if finished >= limit:
        return reject(
            Status.VERIFICATION_TIMEOUT,
            "Certification deadline reached during verification",
            verification.seconds,
        )
    return result(verification)
