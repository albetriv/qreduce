"""Exercise the installed reduction contract with a dependency-free backend."""

import sys
from dataclasses import replace

import pytest

from qreduce.capabilities import RuntimeCapabilities
from qreduce.domains import DomainValidationResult, FixingEntry, FixingManifest
from qreduce.mwis import ReductionGraph
from qreduce.reduction import (
    MISExecutionOptions,
    ReductionConfig,
    ReductionPolicy,
    RunIdentity,
    build_canonical_mwis_problem,
    cumulative_fixing_manifest,
    engine,
    expand_reduction,
    run_reduction,
)
from qreduce.solving.mwis import (
    CompiledMISJob,
    MISBackendResult,
    MISCompilationResult,
    MISCompletionStatus,
    MISSolverRegistry,
    RawMISSample,
)
from qreduce.status import BackendFamily, ExecutionMode, ProblemForm, TerminalReason


class ReductionOnlyAdapter:
    def identify_reducible_items(self, problem):
        return list(problem)

    def build_conflict_graph(self, problem, state=None):
        edge = ("a", "b")
        return ReductionGraph(problem, {"a": 3.0, "b": 2.0, "c": 1.0}, (edge,), {edge: "conflict"}, "test", "1")

    def declare_protected_items(self, problem):
        return ("c",)

    def validate_candidate_domain(self, problem, retained):
        return DomainValidationResult(True, None)

    def build_fixing_manifest(self, problem, retained):
        excluded = tuple(item for item in problem if item not in retained)
        return FixingManifest(retained, excluded, tuple(
            FixingEntry(item, {f"delta_{item}": 0.0}, "excluded") for item in excluded
        ), "test")


class OfflineBackend:
    calls = None

    def __init__(self):
        self.calls = []

    def capabilities(self):
        return RuntimeCapabilities(
            "test", "offline", BackendFamily.CLASSICAL_HEURISTIC, ExecutionMode.LOCAL,
            True, frozenset({ProblemForm.MIS_GRAPH}), True, True, True, False, False,
        )

    def compile(self, problem, request):
        self.calls.append(("compile", request.run_id, request.round_index, problem))
        job = CompiledMISJob(
            "job", request.run_id, request.round_index, request.node_order,
            ProblemForm.MIS_GRAPH, problem, "test", "offline", "test", "offline",
            BackendFamily.CLASSICAL_HEURISTIC, ExecutionMode.LOCAL, None, 0.0, {}, self.capabilities(),
        )
        return MISCompilationResult(job, "test", "offline", "test", "offline", 0.0, MISCompletionStatus.COMPLETED)

    def solve(self, job, request):
        self.calls.append(("solve", request.run_id, request.round_index))
        return MISBackendResult(
            (RawMISSample("conflict", job.node_order, (1, 1, 0)),),
            "test", "offline", "test", "offline", BackendFamily.CLASSICAL_HEURISTIC,
            ExecutionMode.LOCAL, self.capabilities(), 0.0,
        )


def exercise_reduction(adapter=None, *, budget_seconds=0.0):
    """Run the same offline contract in source tests or from an isolated wheel."""
    problem = ("a", "b", "c")
    adapter = adapter or ReductionOnlyAdapter()
    backend = OfflineBackend()
    registry = MISSolverRegistry(include_builtins=False)
    registry.register("offline", lambda: backend)
    config = ReductionConfig(
        "1.0", ReductionPolicy(1, 3, 1), 4.0, None, False, "offline",
        MISExecutionOptions(0, True, 1, 0.0, 0), RunIdentity("offline-test"),
        round_index=5, max_reduction_runtime_seconds=budget_seconds,
    )
    result = run_reduction(problem, adapter, config, mis_solver_registry=registry)
    assert backend.calls == [
        ("compile", "offline-test", 5, build_canonical_mwis_problem(problem, adapter, config)),
        ("solve", "offline-test", 5),
    ]
    return problem, adapter, backend, result


def test_reduce_and_expand_without_residual_hooks():
    problem, adapter, backend, result = exercise_reduction()
    assert result.is_usable
    assert result.retained_item_ids == ("c", "a")
    assert result.excluded_item_ids == ("b",)
    assert result.fixing_manifest.entries[0].variable_values == {"delta_b": 0.0}
    assert result.fixing_manifest.round_index == 5
    assert result.candidate_records[0].repair_status == "repaired"
    assert result.to_dict()["fixing_manifest"]["policy_version"] == "1"
    expanded = expand_reduction(problem, adapter, result)
    assert expanded.is_usable and expanded.retained_item_ids == ("c", "a", "b")
    assert expanded.fixing_manifest.provenance["recovery_expanded"] is True
    assert expanded.fixing_manifest.source_candidate_ids == result.fixing_manifest.source_candidate_ids
    assert expand_reduction(problem, adapter, expanded) is expanded
    assert len(backend.calls) == 2


@pytest.mark.parametrize("budget, elapsed, usable", [(1.0, 0.5, True), (1.0, 1.0, False), (1.0, 2.0, False), (0.0, 2.0, True)])
def test_round_budget_includes_manifest_construction(monkeypatch, budget, elapsed, usable):
    now = 0.0
    monkeypatch.setattr(engine, "perf_counter", lambda: now)

    class SlowManifestAdapter(ReductionOnlyAdapter):
        def build_fixing_manifest(self, problem, retained):
            nonlocal now
            manifest = super().build_fixing_manifest(problem, retained)
            now = elapsed
            return manifest

    _, _, _, result = exercise_reduction(SlowManifestAdapter(), budget_seconds=budget)
    assert result.is_usable is usable
    assert result.metrics["reduction_runtime_seconds"] == elapsed
    if not usable:
        assert result.terminal_reason is TerminalReason.REDUCTION_TIME_LIMIT_EXHAUSTED
        assert result.fixing_manifest is None
        assert result.retained_item_ids == ("c", "a")
        assert result.mis_compilation_result and result.mis_execution_result
        assert result.selected_mis_samples and result.candidate_records


def test_invalid_manifest_is_not_usable_and_keeps_mwis_evidence():
    class InvalidAdapter(ReductionOnlyAdapter):
        def build_fixing_manifest(self, problem, retained):
            return super().build_fixing_manifest(problem, tuple(reversed(retained)))

    _, _, _, result = exercise_reduction(InvalidAdapter())
    assert result.terminal_reason is TerminalReason.ADAPTER_FAILURE
    assert not result.is_usable and result.fixing_manifest is None
    assert result.selected_mis_samples and result.candidate_records


def test_cumulative_conflicting_assignments_rejected():
    first = FixingManifest(("b", "c"), ("a",), (FixingEntry("a", {"shared": 0.0}, "excluded"),), "test")
    second = FixingManifest(("c",), ("b",), (FixingEntry("b", {"shared": 1.0}, "excluded"),), "test", round_index=1)
    with pytest.raises(ValueError, match="Conflicting cumulative fixing"):
        cumulative_fixing_manifest(("a", "b", "c"), (first, second))
    entry = replace(second.entries[0], variable_values={"shared": 0.0})
    cumulative = cumulative_fixing_manifest(("a", "b", "c"), (first, replace(second, entries=(entry,))))
    assert cumulative.excluded_item_ids == ("a", "b")


if __name__ == "__main__":
    test_reduce_and_expand_without_residual_hooks()
    assert not any(name.startswith(("qreduce.experiments", "qreduce.solving.residual")) for name in sys.modules)