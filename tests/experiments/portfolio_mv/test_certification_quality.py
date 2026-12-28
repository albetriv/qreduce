"""Exercise Portfolio MV quality policy without a solver or verifier."""

from decimal import Decimal
from fractions import Fraction

import pytest

from qreduce.experiments.portfolio_mv.certification.quality import (
    AdoptionDecision,
    QualityRequest,
    decide_adoption,
    decide_fallback,
    parse_absolute_loss,
)
from qreduce.experiments.portfolio_mv.certification.quality import (
    VerificationStatus as Status,
)


@pytest.mark.parametrize("rounds", [0, 1, 3])
def test_heuristic_requires_no_certification(rounds):
    request = QualityRequest(max_reduction_rounds=rounds)
    assert request.mode == "heuristic"
    assert request.allowed_absolute_loss is None
    assert decide_adoption(request, Status.NOT_REQUESTED) == AdoptionDecision(
        Status.NOT_REQUESTED, None, "adopt_heuristic"
    )


@pytest.mark.parametrize(
    "field", ["mode", "target", "policy", "uncertified_exclusion_policy"]
)
def test_unknown_options_are_rejected(field):
    with pytest.raises(ValueError, match=field):
        QualityRequest(**{field: "unknown"})


@pytest.mark.parametrize("rounds", [0, 2, True, 1.0, None])
def test_certification_is_single_round_only(rounds):
    with pytest.raises(ValueError, match="max_reduction_rounds"):
        QualityRequest(mode="certified_bounded", max_absolute_loss="0.01", max_reduction_rounds=rounds)


def test_removed_request_mode_is_rejected():
    with pytest.raises(ValueError, match="Invalid mode"):
        QualityRequest(mode="certified_exact", max_absolute_loss="0.01")


def test_incompatible_budget_is_not_silently_discarded():
    with pytest.raises(ValueError, match="max_absolute_loss"):
        QualityRequest(mode="heuristic", max_absolute_loss="0.01")


@pytest.mark.parametrize(
    "text", [None, "", "bad", "1/2", "0", "-0.00", "-1", "NaN", "sNaN", "Infinity", "-Inf"]
)
def test_bounded_requires_explicit_positive_finite_decimal(text):
    with pytest.raises(ValueError, match="max_absolute_loss"):
        QualityRequest(mode="certified_bounded", max_absolute_loss=text)


@pytest.mark.parametrize("value", [True, 1, 0.1, Decimal("0.1"), Fraction(1, 10)])
def test_budget_must_be_text(value):
    with pytest.raises(TypeError, match="max_absolute_loss"):
        QualityRequest(mode="certified_bounded", max_absolute_loss=value)


def test_budget_does_not_round_or_underflow():
    assert parse_absolute_loss("1e-400") == Fraction(1, 10**400)
    request = QualityRequest(
        mode="certified_bounded", max_absolute_loss="0.100000000000000000000000000001"
    )
    assert request.allowed_absolute_loss == Fraction(1, 10) + Fraction(1, 10**30)


@pytest.mark.parametrize(
    "limit,expected", [(None, None), (0, None), (0.0, None), (2.5, 2.5)]
)
def test_optional_time_cap(limit, expected):
    request = QualityRequest(mode="certified_bounded", max_absolute_loss="0.01", time_limit_seconds=limit)
    assert request.time_limit_seconds == expected


@pytest.mark.parametrize("limit", [-1, float("nan"), float("inf"), -float("inf")])
def test_invalid_time_cap(limit):
    with pytest.raises(ValueError, match="time_limit_seconds"):
        QualityRequest(mode="certified_bounded", max_absolute_loss="0.01", time_limit_seconds=limit)


@pytest.mark.parametrize("limit", [False, "0"])
def test_time_cap_must_be_numeric(limit):
    with pytest.raises(TypeError, match="time_limit_seconds"):
        QualityRequest(mode="certified_bounded", max_absolute_loss="0.01", time_limit_seconds=limit)


def test_technical_verification_is_distinct_from_threshold_compliance():
    request = QualityRequest(mode="certified_bounded", max_absolute_loss="0.1")
    for loss, met, action in [
        (Fraction(0), True, "adopt_certified"),
        (Fraction(1, 10), True, "adopt_certified"),
        (Fraction(1, 10) + Fraction(1, 10**40), False, "restore_original"),
        (None, False, "restore_original"),
    ]:
        decision = decide_adoption(
            request, Status.VERIFIED, certified_max_domain_loss=loss
        )
        assert decision == AdoptionDecision(Status.VERIFIED, met, action)


@pytest.mark.parametrize("solution_loss", [None, Fraction(1, 10)])
def test_strict_solution_fails_with_no_sufficient_solution_bound(solution_loss):
    request = QualityRequest(mode="certified_bounded", max_absolute_loss="0.01", target="solution")
    decision = decide_adoption(
        request,
        Status.VERIFIED,
        certified_max_domain_loss=Fraction(0),
        certified_max_solution_loss=solution_loss,
        can_restore_partially=True,
    )
    assert decision == AdoptionDecision(Status.VERIFIED, False, "fail")


def test_verified_solution_can_be_adopted_directly():
    request = QualityRequest(mode="certified_bounded", max_absolute_loss="0.01", target="solution")
    decision = decide_adoption(
        request, Status.VERIFIED, certified_max_solution_loss=Fraction(0)
    )
    assert decision == AdoptionDecision(Status.VERIFIED, True, "adopt_certified")


def test_partial_restoration_is_not_adoption():
    request = QualityRequest(mode="certified_bounded", max_absolute_loss="0.01")
    decision = decide_adoption(
        request, Status.INSUFFICIENT_BOUND, can_restore_partially=True
    )
    assert decision == AdoptionDecision(
        Status.INSUFFICIENT_BOUND, False, "restore_uncertified"
    )
    assert decide_fallback(request) == "restore_original"


@pytest.mark.parametrize(
    "status",
    [
        Status.INVALID_CERTIFICATE,
        Status.VERIFICATION_TIMEOUT,
        Status.VERIFIER_UNAVAILABLE,
        Status.UNSUPPORTED_MODEL,
    ],
)
@pytest.mark.parametrize(
    "target,policy,exclusions,action",
    [
        ("domain", "strict", "restore_uncertified", "restore_original"),
        ("solution", "strict", "restore_uncertified", "fail"),
        ("domain", "best_effort", "restore_uncertified", "restore_original"),
        ("domain", "best_effort", "fail", "fail"),
        ("solution", "best_effort", "allow_heuristic", "adopt_heuristic"),
    ],
)
def test_verification_failure_never_adopts_stale_bounds(
    status, target, policy, exclusions, action
):
    request = QualityRequest(
        mode="certified_bounded",
        max_absolute_loss="0.01",
        target=target,
        policy=policy,
        uncertified_exclusion_policy=exclusions,
    )
    decision = decide_adoption(
        request,
        status,
        certified_max_domain_loss=Fraction(0),
        certified_max_solution_loss=Fraction(0),
        can_restore_partially=True,
    )
    assert decision == AdoptionDecision(status, False, action)


def test_heuristic_fallback_requires_explicit_best_effort():
    with pytest.raises(ValueError, match="best_effort"):
        QualityRequest(
            mode="certified_bounded", max_absolute_loss="0.01", uncertified_exclusion_policy="allow_heuristic"
        )


@pytest.mark.parametrize("loss,error", [(0.0, TypeError), (Fraction(-1), ValueError)])
def test_invalid_aggregate_loss_cannot_certify(loss, error):
    with pytest.raises(error):
        decide_adoption(
            QualityRequest(mode="certified_bounded", max_absolute_loss="0.01"),
            Status.VERIFIED,
            certified_max_domain_loss=loss,
        )
