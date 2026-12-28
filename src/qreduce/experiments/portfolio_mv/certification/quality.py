"""Validate opt-in Portfolio MV certification and describe checker outcomes."""

import math
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from fractions import Fraction


class VerificationStatus(StrEnum):
    """Explain why adoption was or was not possible."""

    NOT_REQUESTED = "not_requested"
    CANDIDATE_UNAVAILABLE = "candidate_unavailable"
    DOMAIN_MISMATCH = "domain_mismatch"
    END_TO_END_TIMEOUT = "end_to_end_timeout"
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
    """Parse a finite positive decimal without a binary floating-point conversion."""
    if not isinstance(value, str):
        raise TypeError("max_absolute_loss must be a decimal string.")
    try:
        loss = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("max_absolute_loss must be a decimal string.") from exc
    if not loss.is_finite() or loss <= 0:
        raise ValueError("max_absolute_loss must be finite and strictly positive.")
    return Fraction(loss)


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityRequest:
    """An exact absolute loss threshold and an optional certification budget."""

    max_absolute_loss: str
    time_limit_seconds: float | None = None
    allowed_absolute_loss: Fraction = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "allowed_absolute_loss", parse_absolute_loss(self.max_absolute_loss)
        )
        limit = self.time_limit_seconds
        if limit is not None:
            if isinstance(limit, bool) or not isinstance(limit, (int, float)):
                raise TypeError("time_limit_seconds must be numeric.")
            if not math.isfinite(limit) or limit < 0:
                raise ValueError("time_limit_seconds must be finite and nonnegative.")
            if limit == 0:
                object.__setattr__(self, "time_limit_seconds", None)
