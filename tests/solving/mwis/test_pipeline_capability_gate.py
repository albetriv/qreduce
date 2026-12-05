"""Integration tests for the MIS capability gate in the single-pass pipeline."""

from dataclasses import replace

from qreduce.capabilities import RuntimeCapabilities
from qreduce.domains import LogicalVariableCounts
from qreduce.experiments.configuration import (
    ExperimentConfig,
    ExperimentReductionPolicy,
)
from qreduce.experiments.workflow import run_workflow
from qreduce.models import (
    ClassicalSolveOptions,
    LambdaEdgePolicy,
    MISExecutionOptions,
    RunIdentity,
)
from qreduce.mwis import ReductionGraph
from qreduce.solving.mwis import MISSolverRegistry
from qreduce.solving.mwis.dwave_simulated_annealing_backend import (
    DWaveSimulatedAnnealingMISBackend,
)
from qreduce.status import (
    BackendFamily,
    ExecutionMode,
    PipelineStage,
    PostcheckMode,
    ProblemForm,
    TerminalReason,
)


class GraphOnlyAdapter:
    """Adapter that supplies the graph needed before capability validation stops the run."""

    def identify_reducible_items(self, problem: object) -> tuple[str, ...]:
        del problem
        return ("a",)

    def describe_logical_variables(self, problem: object) -> LogicalVariableCounts:
        del problem
        return LogicalVariableCounts(1, 0, 0)

    def build_conflict_graph(self, problem: object, state: object | None = None) -> ReductionGraph:
        del problem, state
        return ReductionGraph(
            node_ids=("a",),
            node_weights={"a": 1.0},
            edges=(),
            edge_reasons={},
            graph_policy_id="test",
            graph_policy_version="1",
        )


class CompileMustNotRunBackend:
    """Backend whose compilation proves whether the pipeline passed the capability gate."""

    compile_called = False

    def capabilities(self) -> RuntimeCapabilities:
        return RuntimeCapabilities(
            provider_id="test",
            backend_id="compile_must_not_run",
            backend_family=BackendFamily.CLASSICAL_HEURISTIC,
            execution_mode=ExecutionMode.LOCAL,
            runtime_available=True,
            supported_problem_forms=frozenset({ProblemForm.MIS_GRAPH}),
            supports_random_seed=True,

            supports_execution_time_limit=False,
            supports_compilation_time_limit=False,
            supports_async_execution=False,
            supports_cancellation=False,
        )

    def compile(self, problem: object, request: object) -> object:
        del problem, request
        type(self).compile_called = True
        raise AssertionError("compile must not run after a capability mismatch")

    def solve(self, compiled_job: object, request: object) -> object:
        del compiled_job, request
        raise AssertionError("solve must not run after a capability mismatch")


class RecordingTimeoutBackend(DWaveSimulatedAnnealingMISBackend):
    """Use the concrete local backend while retaining phase time limits for assertions."""

    compile_remaining_time_seconds: float | None = None
    execution_remaining_time_seconds: float | None = None

    def capabilities(self):
        return replace(super().capabilities(), supports_execution_time_limit=True)

    def compile(self, problem: object, request: object) -> object:
        type(self).compile_remaining_time_seconds = request.remaining_time_seconds
        return super().compile(problem, request)

    def solve(self, compiled_job: object, request: object) -> object:
        type(self).execution_remaining_time_seconds = request.remaining_time_seconds
        return super().solve(compiled_job, request)


def test_capability_mismatch_stops_pipeline_before_backend_compilation() -> None:
    """A requested unsupported limit is rejected before an adapter compilation call."""
    CompileMustNotRunBackend.compile_called = False
    registry = MISSolverRegistry(include_builtins=False)
    registry.register("compile_must_not_run", CompileMustNotRunBackend)
    config = ExperimentConfig(
        schema_version="1.0",
        reduction=ExperimentReductionPolicy(1, 0, 1, 1, 0.0, 0, 30.0),
        lambda_edge=2.0,
        lambda_edge_policy=LambdaEdgePolicy("test", "1", 2.0),
        allow_noncertifying_penalty=False,
        mis_solver_id="compile_must_not_run",
        mis_execution=MISExecutionOptions(
            random_seed=7,
            repair_enabled=False,
            repair_max_iterations=0,
            minimum_candidate_jaccard_distance=0.0,
            exact_solver_max_variables=1,
            execution_time_limit_seconds=1.0,
        ),
        classical_solve=ClassicalSolveOptions(
            "unused",
            1.0,
            None,
            None,
            False,
            1e-6,
            1e-6,
            1e-6,
            1e-6,
            PostcheckMode.STRICT,
        ),
        run_identity=RunIdentity("capability-gate"),
    )

    result = run_workflow(object(), GraphOnlyAdapter(), config, mis_solver_registry=registry)

    assert CompileMustNotRunBackend.compile_called is False
    assert result.run_result.stage is PipelineStage.MIS
    assert result.run_result.terminal_reason is TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH
    assert result.round_results[0].mis_compilation_result is None
    assert result.round_results[0].mis_execution_result is None


def test_pipeline_clamps_each_mis_phase_to_its_configured_timeout() -> None:
    """Compilation and execution receive their phase limit, never the larger run time_limit."""
    RecordingTimeoutBackend.compile_remaining_time_seconds = None
    RecordingTimeoutBackend.execution_remaining_time_seconds = None
    registry = MISSolverRegistry(include_builtins=False)
    registry.register("recording_timeout", RecordingTimeoutBackend)
    config = ExperimentConfig(
        schema_version="1.0",
        reduction=ExperimentReductionPolicy(1, 0, 1, 1, 0.0, 0, 30.0),
        lambda_edge=2.0,
        lambda_edge_policy=LambdaEdgePolicy("test", "1", 2.0),
        allow_noncertifying_penalty=False,
        mis_solver_id="recording_timeout",
        mis_execution=MISExecutionOptions(
            random_seed=7,
            repair_enabled=False,
            repair_max_iterations=0,
            minimum_candidate_jaccard_distance=0.0,
            exact_solver_max_variables=1,
            execution_time_limit_seconds=0.25,
            compilation_time_limit_seconds=0.5,
        ),
        classical_solve=ClassicalSolveOptions(
            "unused",
            1.0,
            None,
            None,
            False,
            1e-6,
            1e-6,
            1e-6,
            1e-6,
            PostcheckMode.STRICT,
        ),
        run_identity=RunIdentity("timeout-clamping"),
    )

    run_workflow(object(), GraphOnlyAdapter(), config, mis_solver_registry=registry)

    assert RecordingTimeoutBackend.compile_remaining_time_seconds == 0.5
    assert RecordingTimeoutBackend.execution_remaining_time_seconds == 0.25


def test_capability_gate_accepts_zero_timeout_on_backend_without_timeout_support() -> None:
    """A timeout of 0 (unlimited) should NOT require timeout capability.

    Backend without timeout support should accept:
    - execution_time_limit_seconds = None (not specified)
    - execution_time_limit_seconds = 0 (explicitly unlimited)

    And should reject:
    - execution_time_limit_seconds = 1.0 (positive limit)
    """
    CompileMustNotRunBackend.compile_called = False
    registry = MISSolverRegistry(include_builtins=False)
    registry.register("no_timeout_support", CompileMustNotRunBackend)

    # Test with 0 (unlimited) - should pass capability gate
    config_zero = ExperimentConfig(
        schema_version="1.0",
        reduction=ExperimentReductionPolicy(1, 0, 1, 1, 0.0, 0, 0.0),  # time_limit=0 (unlimited)
        lambda_edge=2.0,
        lambda_edge_policy=LambdaEdgePolicy("test", "1", 2.0),
        allow_noncertifying_penalty=False,
        mis_solver_id="no_timeout_support",
        mis_execution=MISExecutionOptions(
            random_seed=7,
            repair_enabled=False,
            repair_max_iterations=0,
            minimum_candidate_jaccard_distance=0.0,
            exact_solver_max_variables=1,
            execution_time_limit_seconds=0.0,  # 0 = unlimited, no capability needed
            compilation_time_limit_seconds=0.0,  # 0 = unlimited, no capability needed
        ),
        classical_solve=ClassicalSolveOptions(
            "unused", 0.0, None, None, False, 1e-6, 1e-6, 1e-6, 1e-6, PostcheckMode.STRICT,
        ),
        run_identity=RunIdentity("zero-timeout-test"),
    )

    result_zero = run_workflow(object(), GraphOnlyAdapter(), config_zero, mis_solver_registry=registry)

    # With 0, should pass capability gate (compile is called, which raises our assertion)
    # The pipeline should proceed past capability validation
    # It will fail elsewhere (compile raises), but NOT due to capability mismatch
    assert result_zero.run_result.terminal_reason is not TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH or \
           CompileMustNotRunBackend.compile_called is True, \
           "Zero timeout should not require timeout capability support"


def test_capability_gate_rejects_positive_timeout_on_backend_without_timeout_support() -> None:
    """A positive timeout requires capability support and should be rejected."""
    CompileMustNotRunBackend.compile_called = False
    registry = MISSolverRegistry(include_builtins=False)
    registry.register("no_timeout_support", CompileMustNotRunBackend)

    config_positive = ExperimentConfig(
        schema_version="1.0",
        reduction=ExperimentReductionPolicy(1, 0, 1, 1, 0.0, 0, 30.0),
        lambda_edge=2.0,
        lambda_edge_policy=LambdaEdgePolicy("test", "1", 2.0),
        allow_noncertifying_penalty=False,
        mis_solver_id="no_timeout_support",
        mis_execution=MISExecutionOptions(
            random_seed=7,
            repair_enabled=False,
            repair_max_iterations=0,
            minimum_candidate_jaccard_distance=0.0,
            exact_solver_max_variables=1,
            execution_time_limit_seconds=1.0,  # Positive = needs capability
        ),
        classical_solve=ClassicalSolveOptions(
            "unused", 1.0, None, None, False, 1e-6, 1e-6, 1e-6, 1e-6, PostcheckMode.STRICT,
        ),
        run_identity=RunIdentity("positive-timeout-test"),
    )

    result_positive = run_workflow(object(), GraphOnlyAdapter(), config_positive, mis_solver_registry=registry)

    # Positive timeout should fail capability gate
    assert CompileMustNotRunBackend.compile_called is False
    assert result_positive.run_result.terminal_reason is TerminalReason.MIS_BACKEND_CAPABILITY_MISMATCH
