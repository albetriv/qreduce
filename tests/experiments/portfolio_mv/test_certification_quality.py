"""Validate opt-in configuration and exact threshold parsing."""

from fractions import Fraction

import pytest

from qreduce.experiments.portfolio_mv.certification.quality import QualityRequest


@pytest.mark.parametrize("loss", ["", "0", "-1", "inf", "NaN", "1/3"])
def test_invalid_threshold(loss):
    with pytest.raises(ValueError):
        QualityRequest(max_absolute_loss=loss)


def test_exact_threshold():
    assert QualityRequest(max_absolute_loss="1e-400").allowed_absolute_loss == Fraction(
        1, 10**400
    )
    with pytest.raises(TypeError):
        QualityRequest(max_absolute_loss=0.1)


@pytest.mark.parametrize("limit,expected", [(None, None), (0, None), (0.25, 0.25)])
def test_optional_cap(limit, expected):
    assert (
        QualityRequest(
            max_absolute_loss="1", time_limit_seconds=limit
        ).time_limit_seconds
        == expected
    )


@pytest.mark.parametrize("limit", [-1, float("nan"), float("inf"), "1", True])
def test_invalid_cap(limit):
    with pytest.raises((ValueError, TypeError)):
        QualityRequest(max_absolute_loss="1", time_limit_seconds=limit)
