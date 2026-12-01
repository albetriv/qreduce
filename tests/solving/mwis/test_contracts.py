"""Tests for provider-neutral MIS contracts and their state invariants."""

import pytest

from qreduce.capabilities import RuntimeCapabilities
from qreduce.solving.mwis.contracts import (
    BackendReportedScoreKind,
    MISBackendRequest,
    MISBackendResult,
    MISCompletionStatus,
    RawMISSample,
)
from qreduce.status import BackendFamily, ExecutionMode, ProblemForm, TerminalReason


def make_capabilities() -> RuntimeCapabilities:
    """Build a minimal available local capability for serializable contracts."""
    return RuntimeCapabilities(
        provider_id="local",
        backend_id="greedy_mis",
        backend_family=BackendFamily.CLASSICAL_HEURISTIC,
        execution_mode=ExecutionMode.LOCAL,
        runtime_available=True,
        supported_problem_forms=frozenset({ProblemForm.MIS_GRAPH}),
        supports_random_seed=True,
        supports_solution_count=True,
        supports_execution_time_limit=True,
        supports_compilation_time_limit=True,
        supports_async_execution=False,
        supports_cancellation=False,
    )


def test_raw_sample_is_binary_redacted_and_never_certified_by_its_contract() -> None:
    """Raw samples preserve backend data but expose no optimality claim."""
    sample = RawMISSample(
        raw_sample_id="sample-001",
        node_order=("a", "b"),
        delta=(1, 0),
        backend_reported_score=0.75,
        backend_reported_score_kind=BackendReportedScoreKind.PROBABILITY,
        raw_backend_metadata={"api_token": "secret", "endpoint": "https://example.test?token=abc&id=7"},
    )

    assert sample.to_dict()["raw_backend_metadata"]["api_token"] == "[REDACTED]"
    assert "secret" not in sample.to_dict()["raw_backend_metadata"]["endpoint"]
    assert "is_certified_mwis_optimum" not in sample.to_dict()
    with pytest.raises(TypeError):
        sample.raw_backend_metadata["another"] = "value"


def test_failed_execution_requires_a_normalized_terminal_reason() -> None:
    """Failure state cannot silently omit the reason needed by pipeline artifacts."""
    with pytest.raises(ValueError, match="requires a terminal reason"):
        MISBackendResult(
            samples=(),
            requested_provider_id="local",
            requested_backend_id="greedy_mis",
            effective_provider_id="local",
            effective_backend_id="greedy_mis",
            backend_family=BackendFamily.CLASSICAL_HEURISTIC,
            execution_mode=ExecutionMode.LOCAL,
            capabilities_snapshot=make_capabilities(),
            runtime_seconds=0.0,
            completion_status=MISCompletionStatus.FAILED,
        )

    result = MISBackendResult(
        samples=(),
        requested_provider_id="local",
        requested_backend_id="greedy_mis",
        effective_provider_id="local",
        effective_backend_id="greedy_mis",
        backend_family=BackendFamily.CLASSICAL_HEURISTIC,
        execution_mode=ExecutionMode.LOCAL,
        capabilities_snapshot=make_capabilities(),
        runtime_seconds=0.0,
        completion_status=MISCompletionStatus.FAILED,
        terminal_reason=TerminalReason.MIS_EXECUTION_FAILED,
    )

    assert result.to_dict()["terminal_reason"] == "mis_execution_failed"


def test_execution_request_serialization_redacts_sensitive_provider_parameters() -> None:
    """Execution artifacts cannot expose secret-bearing provider parameters."""
    request = MISBackendRequest(
        run_id="run-001",
        round_index=0,
        compiled_job_id="job-001",
        node_order=("a",),
        random_seed=7,
        requested_solution_count=1,
        remaining_time_seconds=1.0,
        execution_parameters={"api_token": "secret"},
    )

    assert request.to_dict()["execution_parameters"]["api_token"] == "[REDACTED]"


def test_capability_serialization_retains_the_required_credentials_flag() -> None:
    """A credential requirement is capability metadata, not a credential to redact."""
    capabilities = RuntimeCapabilities(
        provider_id="remote-provider",
        backend_id="remote-backend",
        backend_family=BackendFamily.HYBRID,
        execution_mode=ExecutionMode.REMOTE,
        runtime_available=False,
        supported_problem_forms=frozenset({ProblemForm.QUBO}),
        supports_random_seed=False,
        supports_solution_count=False,
        supports_execution_time_limit=False,
        supports_compilation_time_limit=False,
        supports_async_execution=False,
        supports_cancellation=False,
        required_credentials=True,
    )

    assert capabilities.to_dict()["required_credentials"] is True


# Tests for unlimited time_limit support (time_limit=0 semantics)

def test_mis_backend_request_accepts_zero_time_limit() -> None:
    """MISBackendRequest accepts 0 as unlimited time_limit."""
    request = MISBackendRequest(
        run_id="run-001",
        round_index=0,
        compiled_job_id="job-001",
        node_order=("a",),
        random_seed=7,
        requested_solution_count=1,
        remaining_time_seconds=0.0,  # 0 = unlimited
    )

    assert request.remaining_time_seconds == 0.0


def test_mis_backend_request_rejects_negative_time_limit() -> None:
    """MISBackendRequest rejects negative time_limit values."""
    from qreduce.mwis.validation import MWISValidationError

    with pytest.raises(MWISValidationError, match="Timeout must be"):
        MISBackendRequest(
            run_id="run-001",
            round_index=0,
            compiled_job_id="job-001",
            node_order=("a",),
            random_seed=7,
            requested_solution_count=1,
            remaining_time_seconds=-1.0,
        )


def test_mis_backend_request_rejects_nan_time_limit() -> None:
    """MISBackendRequest rejects NaN time_limit values."""
    from qreduce.mwis.validation import MWISValidationError

    with pytest.raises(MWISValidationError, match="Timeout must be"):
        MISBackendRequest(
            run_id="run-001",
            round_index=0,
            compiled_job_id="job-001",
            node_order=("a",),
            random_seed=7,
            requested_solution_count=1,
            remaining_time_seconds=float("nan"),
        )


def test_mis_backend_request_rejects_infinity_time_limit() -> None:
    """MISBackendRequest rejects infinite time_limit values."""
    from qreduce.mwis.validation import MWISValidationError

    with pytest.raises(MWISValidationError, match="Timeout must be"):
        MISBackendRequest(
            run_id="run-001",
            round_index=0,
            compiled_job_id="job-001",
            node_order=("a",),
            random_seed=7,
            requested_solution_count=1,
            remaining_time_seconds=float("inf"),
        )
