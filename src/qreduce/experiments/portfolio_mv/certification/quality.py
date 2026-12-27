"""Define Portfolio MV quality requests and adoption rules independently of verification."""

import math
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from fractions import Fraction
from typing import Literal, get_args

QualityMode = Literal["heuristic", "certified_bounded", "certified_exact"]
QualityTarget = Literal["domain", "solution"]
AdoptionPolicy = Literal["strict", "best_effort"]
UncertifiedExclusionPolicy = Literal["restore_uncertified", "fail", "allow_heuristic"]
AdoptionAction = Literal[
    "adopt_certified",
    "adopt_heuristic",
    "restore_uncertified",
    "restore_original",
    "fail",
]


class VerificationStatus(StrEnum):
    """Technical outcome, independent of compliance with the requested budget."""

    NOT_REQUESTED = "not_requested"
    NOT_RUN = "not_run"
    REFERENCE_UNAVAILABLE = "reference_unavailable"
    GENERATION_FAILED = "generation_failed"
    GENERATION_TIMEOUT = "generation_timeout"
    VERIFIED = "verified"
    INSUFFICIENT_BOUND = "insufficient_bound"
    INVALID_CERTIFICATE = "invalid_certificate"
    VERIFICATION_TIMEOUT = "verification_timeout"
    VERIFIER_UNAVAILABLE = "verifier_unavailable"
    UNSUPPORTED_MODEL = "unsupported_model"


def parse_absolute_loss(value: str) -> Fraction:
    """Parse a finite nonnegative decimal without a binary floating-point conversion."""
    if not isinstance(value, str):
        raise TypeError("max_absolute_loss must be a decimal string.")
    try:
        loss = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("max_absolute_loss must be a decimal string.") from exc
    if not loss.is_finite() or loss < 0:
        raise ValueError("max_absolute_loss must be finite and nonnegative.")
    return Fraction(loss)


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityRequest:
    """Validated quality settings for a Portfolio MV run."""

    mode: QualityMode = "heuristic"
    target: QualityTarget = "domain"
    policy: AdoptionPolicy = "strict"
    uncertified_exclusion_policy: UncertifiedExclusionPolicy = "restore_uncertified"
    max_absolute_loss: str | None = None
    time_limit_seconds: float | None = None
    max_reduction_rounds: int = 1
    allowed_absolute_loss: Fraction | None = field(init=False)

    def __post_init__(self) -> None:
        if self.mode not in get_args(QualityMode):
            raise ValueError(f"Invalid mode: {self.mode!r}.")
        if self.target not in get_args(QualityTarget):
            raise ValueError(f"Invalid target: {self.target!r}.")
        if self.policy not in get_args(AdoptionPolicy):
            raise ValueError(f"Invalid policy: {self.policy!r}.")
        if self.uncertified_exclusion_policy not in get_args(
            UncertifiedExclusionPolicy
        ):
            raise ValueError("Invalid uncertified_exclusion_policy.")
        if (
            self.uncertified_exclusion_policy == "allow_heuristic"
            and self.policy != "best_effort"
        ):
            raise ValueError("allow_heuristic requires best_effort.")

        rounds = self.max_reduction_rounds
        if type(rounds) is not int or rounds < 0:
            raise ValueError("max_reduction_rounds must be a nonnegative integer.")
        if self.mode != "heuristic" and rounds != 1:
            raise ValueError("Certification requires max_reduction_rounds = 1.")

        limit = self.time_limit_seconds
        if limit is not None:
            if isinstance(limit, bool) or not isinstance(limit, (int, float)):
                raise TypeError("time_limit_seconds must be numeric.")
            if not math.isfinite(limit) or limit < 0:
                raise ValueError("time_limit_seconds must be finite and nonnegative.")
            if limit == 0:
                object.__setattr__(self, "time_limit_seconds", None)

        loss = None
        if self.max_absolute_loss is not None:
            loss = parse_absolute_loss(self.max_absolute_loss)
        if self.mode == "certified_bounded":
            if loss is None or loss == 0:
                raise ValueError(
                    "certified_bounded requires a positive max_absolute_loss."
                )
        elif self.mode == "certified_exact":
            if loss is not None and loss != 0:
                raise ValueError("certified_exact requires zero max_absolute_loss.")
            loss = Fraction(0)
        elif loss is not None:
            raise ValueError("max_absolute_loss requires certification.")
        object.__setattr__(self, "allowed_absolute_loss", loss)


@dataclass(frozen=True, slots=True)
class AdoptionDecision:
    """Outcome for the current candidate; restoration requires a new assessment."""

    verification_status: VerificationStatus
    threshold_met: bool | None
    action: AdoptionAction


def decide_fallback(
    request: QualityRequest, *, can_restore_partially: bool = False
) -> AdoptionAction:
    """Choose the next action when the requested guarantee has not been established."""
    if request.mode == "heuristic":
        return "adopt_heuristic"
    policy = request.uncertified_exclusion_policy
    if policy == "fail" or (
        request.target == "solution" and request.policy == "strict"
    ):
        return "fail"
    if policy == "allow_heuristic":
        return "adopt_heuristic"
    return "restore_uncertified" if can_restore_partially else "restore_original"


def decide_adoption(
    request: QualityRequest,
    verification_status: VerificationStatus,
    *,
    certified_max_domain_loss: Fraction | None = None,
    certified_max_solution_loss: Fraction | None = None,
    can_restore_partially: bool = False,
) -> AdoptionDecision:
    """Assess only the verified aggregate bound for the requested target."""
    status = VerificationStatus(verification_status)
    budget = request.allowed_absolute_loss
    if budget is None:
        if status != VerificationStatus.NOT_REQUESTED:
            raise ValueError("Heuristic mode requires not_requested status.")
        return AdoptionDecision(status, None, "adopt_heuristic")

    if status == VerificationStatus.VERIFIED:
        loss = (
            certified_max_domain_loss
            if request.target == "domain"
            else certified_max_solution_loss
        )
        if loss is not None:
            if not isinstance(loss, Fraction):
                raise TypeError("Certified loss must be a Fraction.")
            if loss < 0:
                raise ValueError("Certified loss must be nonnegative.")
            if loss <= budget:
                return AdoptionDecision(status, True, "adopt_certified")

    partial = can_restore_partially and status in (
        VerificationStatus.VERIFIED,
        VerificationStatus.INSUFFICIENT_BOUND,
    )
    action = decide_fallback(request, can_restore_partially=partial)
    return AdoptionDecision(status, False, action)
