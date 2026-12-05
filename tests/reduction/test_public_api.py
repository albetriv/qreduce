"""Tests for the reduction-only public surface."""

from qreduce import reduction


def test_reduction_exports_proposal_execution_without_workflow() -> None:
    """Reduction exposes the proposal result but not experiment orchestration."""
    assert callable(reduction.run_reduction)
    assert "run_reduction" in reduction.__all__
    assert "ReductionResult" in reduction.__all__
    assert hasattr(reduction.ReductionResult, "fixing_manifest")
    assert hasattr(reduction.ReductionResult, "is_usable")

    for name in ("run_pipeline", "run_workflow", "run_single_pass", "run_multi_round"):
        assert name not in reduction.__all__
        assert not hasattr(reduction, name)