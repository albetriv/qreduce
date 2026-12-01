"""Verify target-only time limit contracts and serialization."""

from dataclasses import replace
from inspect import signature

import pytest

from qreduce.config import effective_timeout
from qreduce.experiments.facility_location.benchmark import benchmark
from qreduce.experiments.facility_location.run import run
from qreduce.solving.residual.contracts import ClassicalSolveRequest
from qreduce.status import TerminalReason


def make_request():
    return ClassicalSolveRequest(
        run_id="run", round_index=0, time_limit_seconds=0,
        remaining_end_to_end_seconds=4, configured_end_to_end_runtime_seconds=10,
        mip_gap_tolerance=None, random_seed=None, threads=None,
        model_export_enabled=False,
    )


def test_target_timeout_keywords_and_required_arguments():
    result = effective_timeout(
        0, remaining_end_to_end_seconds=4, configured_end_to_end_runtime_seconds=10,
    )
    assert result.timeout_seconds == 4
    assert effective_timeout(0, 0, 0).is_unlimited
    assert not effective_timeout(0, 0, 10).validation.is_valid
    with pytest.raises(TypeError):
        effective_timeout(0)
    with pytest.raises(TypeError):
        effective_timeout(0, residual_end_to_end_budget_seconds=4,
                          configured_end_to_end_budget_seconds=10)


def test_request_serialization_and_replace_use_target_fields():
    request = make_request()
    assert request.to_dict()["configured_end_to_end_runtime_seconds"] == 10
    assert "configured_end_to_end_budget_seconds" not in request.to_dict()
    assert not hasattr(request, "configured_end_to_end_budget_seconds")
    assert not hasattr(request, "is_budget_exhausted")
    updated = replace(request, configured_end_to_end_runtime_seconds=20)
    assert updated.configured_end_to_end_runtime_seconds == 20
    assert request.configured_end_to_end_runtime_seconds == 10
    with pytest.raises(TypeError):
        replace(request, configured_end_to_end_budget_seconds=20)


@pytest.mark.parametrize("code", [
    "end_to_end_time_budget_exhausted", "mis_execution_time_budget_exhausted",
])
def test_removed_reason_codes_are_rejected(code):
    with pytest.raises(ValueError):
        TerminalReason(code)


@pytest.mark.parametrize("reason", [
    TerminalReason.END_TO_END_TIME_LIMIT_EXHAUSTED,
    TerminalReason.MIS_EXECUTION_TIME_LIMIT_EXHAUSTED,
])
def test_target_reason_codes_roundtrip(reason):
    assert TerminalReason(reason.value) is reason
    assert "budget" not in reason.value


@pytest.mark.parametrize("function", [run, benchmark])
def test_facility_api_only_exposes_target_runtime(function):
    parameters = signature(function).parameters
    assert "max_end_to_end_runtime_seconds" in parameters
    assert "budget" not in parameters