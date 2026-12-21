"""Apply a reduction proposal and independently solve and check the residual."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from time import perf_counter
from types import MappingProxyType

from qreduce.artifacts.metadata import redact_metadata, to_primitive
from qreduce.domains import (
    DomainEvaluationMetric,
    FinalSolutionValidationResult,
    FixingManifest,
    LogicalVariableCounts,
    ProtectionDeclaration,
)
from qreduce.experiments.classical_execution import (
    evaluate_domain_metrics,
    execute_classical_solver,
    validate_logical_counts,
)
from qreduce.experiments.configuration import ExperimentConfig
from qreduce.experiments.contracts import ExperimentAdapter
from qreduce.experiments.workflow_outcome import RunResult
from qreduce.logging_context import logging_context
from qreduce.reduction import (
    CandidateDomainItemRecord,
    CandidateRecord,
    ReductionResult,
    ReductionStage,
    cumulative_fixing_manifest,
    run_reduction,
)
from qreduce.reduction.context import GraphBuildContext
from qreduce.solving.mwis import (
    MISBackendResult,
    MISCompilationResult,
    MISSolverRegistry,
    RawMISSample,
)
from qreduce.solving.residual import ClassicalSolveResult, ClassicalSolverRegistry
from qreduce.status import (
    AdoptionStatus,
    ClassicalSolverStatus,
    PipelineStage,
    PostcheckStatus,
    RunStatus,
    TerminalReason,
)


@dataclass(frozen=True, slots=True)
class RoundExecutionResult:
    """Internal serializable output produced while executing one reduction round."""

    run_result: RunResult
    resolved_config: ExperimentConfig
    original_variable_counts: LogicalVariableCounts | None = None
    residual_variable_counts: LogicalVariableCounts | None = None
    retained_item_ids: tuple[str, ...] = ()
    fixing_manifest: FixingManifest | None = None
    selected_mis_samples: tuple[RawMISSample, ...] = ()
    candidate_records: tuple[CandidateRecord, ...] = ()
    candidate_domain_item_records: tuple[CandidateDomainItemRecord, ...] = ()
    protection_declaration: ProtectionDeclaration | None = None
    mis_compilation_result: MISCompilationResult | None = None
    mis_execution_result: MISBackendResult | None = None
    classical_result: ClassicalSolveResult | None = None
    postcheck_result: FinalSolutionValidationResult | None = None
    domain_evaluation_metrics: tuple[DomainEvaluationMetric, ...] | None = None
    objective_sense: str = "minimize"
    original_primal_bound: float | None = None
    original_dual_bound: float | None = None
    original_bound_provenance: str = "none"
    original_problem_optimality_claim: str = "none"
    residual_problem_optimality_claim: str = "unavailable"
    metrics: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "retained_item_ids", tuple(self.retained_item_ids))
        object.__setattr__(
            self, "selected_mis_samples", tuple(self.selected_mis_samples)
        )
        object.__setattr__(self, "candidate_records", tuple(self.candidate_records))
        object.__setattr__(
            self, "candidate_domain_item_records", tuple(self.candidate_domain_item_records)
        )
        object.__setattr__(self, "metrics", MappingProxyType(dict(self.metrics)))

    def to_dict(self) -> dict[str, object]:
        """Return the complete in-memory result for repository runner persistence or transport."""
        return redact_metadata(to_primitive(self))  # type: ignore[return-value]


def _evaluate_round_domain_metrics(
    problem: object, adapter: ExperimentAdapter, result: RoundExecutionResult,
) -> RoundExecutionResult:
    """Evaluate and validate domain metrics after any completed post-check."""
    if result.postcheck_result is None:
        return result
    try:
        metrics = evaluate_domain_metrics(problem, adapter, result.classical_result, result.postcheck_result)
        return replace(result, domain_evaluation_metrics=metrics)
    except Exception as error:  # noqa: BLE001 - Adapter failures are normalized.
        return replace(result, run_result=replace(
            result.run_result, run_status=RunStatus.FAILED,
            terminal_reason=TerminalReason.ADAPTER_FAILURE,
            adoption_status=AdoptionStatus.NOT_ADOPTED,
            diagnostic_message=f"evaluate_domain_metrics: {error}",
        ))


def _initial_counts(
    problem: object, adapter: ExperimentAdapter, config: ExperimentConfig,
    round_index: int, started_at: float, write_path: str | None,
) -> LogicalVariableCounts | RoundExecutionResult:
    if config.classical_solve.model_export_enabled and write_path is None and Path(config.classical_solve.model_export_path).exists():
        return _failed_round(config, PipelineStage.VALIDATION, TerminalReason.INVALID_CONFIGURATION,
                             "Model export path already exists; refusing to overwrite it.", round_index, started_at)
    try:
        describe = getattr(adapter, "describe_logical_variables", None)
        if not callable(describe):
            raise TypeError("Adapter must implement describe_logical_variables.")
        return validate_logical_counts(describe(problem))
    except Exception as error:  # noqa: BLE001 - Adapter contract failures are normalized.
        return _failed_round(config, PipelineStage.VALIDATION, TerminalReason.ADAPTER_FAILURE,
                             str(error), round_index, started_at)


def _request_proposal(
    problem: object, adapter: ExperimentAdapter, config: ExperimentConfig,
    round_index: int, started_at: float, registry: MISSolverRegistry | None,
    classical_registry: ClassicalSolverRegistry | None,
) -> ReductionResult:
    limit = config.reduction.max_end_to_end_runtime_seconds
    remaining = limit - (perf_counter() - started_at) if limit else 0.0
    if limit and remaining <= 0.0:
        return ReductionResult(config.for_round(round_index), ReductionStage.MIS,
                               TerminalReason.END_TO_END_TIME_LIMIT_EXHAUSTED,
                               "Time limit exhausted before MWIS reduction.")
    return run_reduction(
        problem, adapter, config.for_round(round_index, budget_seconds=remaining),
        mis_solver_registry=registry, graph_context=GraphBuildContext(
            config.classical_solve, config.run_identity.run_id, round_index,
            deadline=started_at + limit if limit else None, registry=classical_registry,
        ),
    )


def _apply_proposal(
    problem: object, original: object, adapter: ExperimentAdapter, config: ExperimentConfig,
    proposal: ReductionResult, counts: LogicalVariableCounts, previous_manifests: tuple[FixingManifest, ...],
    registry: ClassicalSolverRegistry | None, started_at: float, *, _model_export_write_path: str | None,
) -> RoundExecutionResult:
    round_index = proposal.config.round_index
    retained = proposal.retained_item_ids
    manifest = proposal.fixing_manifest
    residual_counts = None
    if not proposal.is_usable:
        stage = PipelineStage.RESTRICTION if proposal.stage is ReductionStage.FIXINGS else PipelineStage(proposal.stage.value)
        reason = proposal.terminal_reason
        if reason is TerminalReason.REDUCTION_TIME_LIMIT_EXHAUSTED:
            reason = TerminalReason.END_TO_END_TIME_LIMIT_EXHAUSTED
        result = _failed_round(config, stage, reason, proposal.diagnostic_message, round_index, started_at,
                               retained_item_ids=retained)
    else:
        assert manifest is not None
        try:
            if previous_manifests:
                # Reject contradictions before materializing or solving the residual.
                cumulative = cumulative_fixing_manifest(
                    tuple(adapter.identify_reducible_items(original)), (*previous_manifests, manifest),
                )
            else:
                cumulative = manifest
            reduced = adapter.restrict_problem(problem, retained, manifest)
            residual_counts = validate_logical_counts(adapter.describe_logical_variables(reduced))
        except Exception as error:  # noqa: BLE001 - Restriction is not solver infeasibility.
            result = _failed_round(config, PipelineStage.RESTRICTION, TerminalReason.ADAPTER_FAILURE,
                                   str(error), round_index, started_at, retained_item_ids=retained,
                                   fixing_manifest=manifest)
        else:
            result = _run_classical_and_postcheck(
                original, reduced, adapter, config, round_index, retained, manifest, cumulative,
                registry, started_at, _model_export_write_path=_model_export_write_path,
            )
    metrics = {key: value for key, value in proposal.metrics.items() if key != "reduction_runtime_seconds"}
    metrics.update(result.metrics)
    if result.classical_result is not None:
        classical = result.classical_result
        metrics.update(classical_runtime_seconds=classical.runtime_seconds,
                       classical_solver_claimed_feasible=classical.solver_claimed_feasible,
                       objective_value=classical.objective_value, best_bound=classical.best_bound, solver_gap=classical.gap)
    if result.postcheck_result is not None:
        postcheck = result.postcheck_result
        metrics.update(postcheck_feasible=postcheck.postcheck_feasible, postcheck_failure_reasons=postcheck.failure_reasons)
        if postcheck.objective_recomputed is not None:
            metrics["objective_recomputed"] = postcheck.objective_recomputed
    result = replace(
        result, selected_mis_samples=proposal.selected_mis_samples, candidate_records=proposal.candidate_records,
        candidate_domain_item_records=proposal.candidate_domain_item_records,
        protection_declaration=proposal.protection_declaration, mis_compilation_result=proposal.mis_compilation_result,
        mis_execution_result=proposal.mis_execution_result, original_variable_counts=counts,
        residual_variable_counts=residual_counts, metrics=metrics,
    )
    return _evaluate_round_domain_metrics(original, adapter, result)


def _run_classical_and_postcheck(
    original_problem: object,
    reduced_problem: object,
    adapter: ExperimentAdapter,
    config: ExperimentConfig,
    round_index: int,
    retained_item_ids: tuple[str, ...],
    fixing_manifest: FixingManifest,
    cumulative_manifest: FixingManifest,
    classical_registry: ClassicalSolverRegistry | None,
    started_at: float,
    *,
    _model_export_write_path: str | None = None,
) -> RoundExecutionResult:
    """Execute classical solve and post-check with cumulative fixing validation."""
    from qreduce.config import effective_timeout
    from qreduce.solving.residual import (
        ClassicalSolveRequest,
        UnknownClassicalSolverError,
        builtin_classical_solver_registry,
    )

    reduction = config.reduction

    # Get classical solver
    registry = classical_registry or builtin_classical_solver_registry()
    try:
        classical_solver = registry.create(config.classical_solve.classical_solver_id)
    except UnknownClassicalSolverError as error:
        return _failed_round(
            config, PipelineStage.CLASSICAL,
            TerminalReason.INVALID_CONFIGURATION,
            str(error),
            round_index, started_at,
            retained_item_ids=retained_item_ids,
            fixing_manifest=fixing_manifest,
        )

    # Check time limit
    configured_time_limit = reduction.max_end_to_end_runtime_seconds
    remaining = configured_time_limit - (perf_counter() - started_at) if configured_time_limit > 0 else 0.0
    timeout = effective_timeout(
        config.classical_solve.time_limit_seconds,
        remaining,
        configured_time_limit,
    )
    if not timeout.validation.is_valid:
        return _failed_round(
            config, PipelineStage.CLASSICAL,
            TerminalReason.END_TO_END_TIME_LIMIT_EXHAUSTED,
            "Time limit exhausted before classical solve",
            round_index, started_at,
            retained_item_ids=retained_item_ids,
            fixing_manifest=fixing_manifest,
        )

    # Execute classical solve - pass reduced_problem directly (it implements ClassicalModelProvider)
    # The backend calls reduced_problem.build_classical_model() internally
    try:
        with logging_context(stage="classical_solve", solver_id=config.classical_solve.classical_solver_id):
            classical_result = execute_classical_solver(
            classical_solver,
            reduced_problem,
            ClassicalSolveRequest(
                run_id=config.run_identity.run_id,
                round_index=round_index,
                time_limit_seconds=config.classical_solve.time_limit_seconds,
                remaining_end_to_end_seconds=remaining,
                mip_gap_tolerance=config.classical_solve.mip_gap_tolerance,
                primal_feasibility_tolerance=config.classical_solve.primal_feasibility_tolerance,
                threads=config.classical_solve.threads,
                random_seed=config.classical_solve.random_seed,
                model_export_enabled=config.classical_solve.model_export_enabled,
                model_export_path=(
                    _model_export_write_path or config.classical_solve.model_export_path
                ),
                requested_solver_id=config.classical_solve.classical_solver_id,
                configured_end_to_end_runtime_seconds=configured_time_limit,
            ),
            staging_path=_model_export_write_path,
            logical_path=config.classical_solve.model_export_path,
        )
    except Exception as error:  # noqa: BLE001
        return _failed_round(
            config, PipelineStage.CLASSICAL,
            TerminalReason.CLASSICAL_SOLVER_FAILED,
            str(error),
            round_index, started_at,
            retained_item_ids=retained_item_ids,
            fixing_manifest=fixing_manifest,
        )

    # Check classical result
    if not classical_result.has_usable_solution:
        return _make_round_result(
            config, PipelineStage.CLASSICAL,
            RunStatus.FAILED,
            classical_result.terminal_reason or (
                TerminalReason.CLASSICAL_SOLVER_TIME_LIMITED if classical_result.is_time_limited
                else TerminalReason.CLASSICAL_SOLVER_FAILED
            ),
            round_index, started_at,
            retained_item_ids=retained_item_ids,
            fixing_manifest=fixing_manifest,
            classical_result=classical_result, diagnostic=classical_result.diagnostic_message,
        )

    # Post-check against ORIGINAL problem with CUMULATIVE manifest
    try:
        with logging_context(stage="postcheck"):
            postcheck_result = adapter.validate_final_solution(
            original_problem,  # Use ORIGINAL problem
            dict(classical_result.variable_values),
            cumulative_manifest,  # Use CUMULATIVE manifest
            config.classical_solve,  # Pass the full options object, not a dict
            solver_objective_value=classical_result.objective_value,
        )
        if not isinstance(postcheck_result, FinalSolutionValidationResult):
            raise TypeError("validate_final_solution must return FinalSolutionValidationResult.")
    except Exception as error:  # noqa: BLE001
        return _make_round_result(
            config, PipelineStage.POSTCHECK,
            RunStatus.FAILED,
            TerminalReason.ADAPTER_FAILURE,
            round_index, started_at,
            diagnostic=f"Post-check failed: {error}",
            retained_item_ids=retained_item_ids,
            fixing_manifest=fixing_manifest,
            classical_result=classical_result,
        )

    # Determine final status
    if postcheck_result.postcheck_feasible:
        run_status = RunStatus.PARTIAL_SUCCESS if classical_result.is_time_limited else RunStatus.SUCCESS
        terminal_reason = classical_result.terminal_reason
        adoption = AdoptionStatus.ADOPTED
        postcheck_status = PostcheckStatus.PASSED
    else:
        run_status = RunStatus.FAILED
        terminal_reason = TerminalReason.POSTCHECK_FAILED
        adoption = AdoptionStatus.NOT_ADOPTED
        postcheck_status = PostcheckStatus.FAILED

    return _make_round_result(
        config, PipelineStage.POSTCHECK,
        run_status, terminal_reason,
        round_index, started_at,
        retained_item_ids=retained_item_ids,
        fixing_manifest=fixing_manifest,
        classical_result=classical_result,
        postcheck_result=postcheck_result,
        diagnostic="; ".join(postcheck_result.failure_reasons) if not postcheck_result.postcheck_feasible else None,
        adoption_status=adoption,
        postcheck_status=postcheck_status,
    )


def _failed_round(
    config: ExperimentConfig,
    stage: PipelineStage,
    terminal_reason: TerminalReason,
    message: str,
    round_index: int,
    started_at: float,
    *,
    retained_item_ids: tuple[str, ...] = (),
    fixing_manifest: FixingManifest | None = None,
    classical_result: ClassicalSolveResult | None = None,
) -> RoundExecutionResult:
    """Create a failed RoundExecutionResult for recovery attempts."""
    elapsed = perf_counter() - started_at
    run_result = RunResult(
        run_id=config.run_identity.run_id,
        run_status=RunStatus.FAILED,
        stage=stage,
        terminal_reason=terminal_reason,
        classical_solver_status=(
            classical_result.classical_solver_status if classical_result
            else ClassicalSolverStatus.NOT_RUN
        ),
        postcheck_status=PostcheckStatus.NOT_RUN,
        adoption_status=AdoptionStatus.NOT_ADOPTED,
        diagnostic_message=message,
        config_hash=config.config_hash(),
    )
    return RoundExecutionResult(
        run_result=run_result,
        resolved_config=config,
        retained_item_ids=retained_item_ids,
        fixing_manifest=fixing_manifest,
        classical_result=classical_result,
        metrics={"end_to_end_runtime_seconds": elapsed, "round_index": round_index},
    )


def _make_round_result(
    config: ExperimentConfig,
    stage: PipelineStage,
    run_status: RunStatus,
    terminal_reason: TerminalReason | None,
    round_index: int,
    started_at: float,
    *,
    diagnostic: str | None = None,
    retained_item_ids: tuple[str, ...] = (),
    fixing_manifest: FixingManifest | None = None,
    classical_result: ClassicalSolveResult | None = None,
    postcheck_result: FinalSolutionValidationResult | None = None,
    adoption_status: AdoptionStatus = AdoptionStatus.NOT_ADOPTED,
    postcheck_status: PostcheckStatus = PostcheckStatus.NOT_RUN,
) -> RoundExecutionResult:
    """Create a RoundExecutionResult with specified parameters."""
    elapsed = perf_counter() - started_at
    run_result = RunResult(
        run_id=config.run_identity.run_id,
        run_status=run_status,
        stage=stage,
        terminal_reason=terminal_reason,
        classical_solver_status=(
            classical_result.classical_solver_status if classical_result
            else ClassicalSolverStatus.NOT_RUN
        ),
        postcheck_status=postcheck_status,
        adoption_status=adoption_status,
        diagnostic_message=diagnostic,
        config_hash=config.config_hash(),
    )
    return RoundExecutionResult(
        run_result=run_result,
        resolved_config=config,
        retained_item_ids=retained_item_ids,
        fixing_manifest=fixing_manifest,
        classical_result=classical_result,
        postcheck_result=postcheck_result,
        metrics={"end_to_end_runtime_seconds": elapsed, "round_index": round_index},
    )
