"""Multi-round iterative reduction orchestration."""

from __future__ import annotations

import logging
from dataclasses import replace
from time import perf_counter

from qreduce.domains import (
    FixingManifest,
)
from qreduce.experiments.configuration import (
    ExperimentConfig,
    ExperimentReductionPolicy,
)
from qreduce.experiments.contracts import ExperimentAdapter
from qreduce.experiments.recovery import RecoveryAttempt
from qreduce.experiments.workflow import ExperimentWorkflowResult, ReductionRoundResult
from qreduce.experiments.workflow_outcome import RoundResult, RunResult
from qreduce.experiments.workflow_round import (
    RoundExecutionResult,
    _apply_proposal,
    _failed_round,
    _initial_counts,
    _request_proposal,
)
from qreduce.logging_context import logging_context
from qreduce.reduction import cumulative_fixing_manifest, expand_reduction
from qreduce.reduction.context import compute_input_hash
from qreduce.solving.mwis import MISSolverRegistry
from qreduce.solving.residual import ClassicalSolverRegistry
from qreduce.status import (
    AdoptionStatus,
    ClassicalSolverStatus,
    PipelineStage,
    PostcheckStatus,
    RunStatus,
    TerminalReason,
)

logger = logging.getLogger(__name__)

def _run_reduction_rounds(
    problem: object,
    adapter: ExperimentAdapter,
    config: ExperimentConfig,
    *,
    mis_solver_registry: MISSolverRegistry | None = None,
    classical_solver_registry: ClassicalSolverRegistry | None = None,
    _model_export_write_path: str | None = None,
    started_at: float,
) -> ExperimentWorkflowResult:
    """Run and collate the experiment's reduction rounds.

    The public unified pipeline owns the end-to-end timer and invokes this
    internal orchestrator for every positive reduction-round configuration.

    The _model_export_write_path parameter allows the experiment runner to specify a
    staging path for model export that differs from config.classical_solve.model_export_path.
    """
    # Compute input hash if adapter supports it
    input_hash = compute_input_hash(adapter, problem)

    reduction = config.reduction
    max_rounds = reduction.max_reduction_rounds

    if max_rounds > 1 or reduction.max_recovery_attempts > 0:
        try:
            original_item_ids = tuple(adapter.identify_reducible_items(problem))
        except Exception as error:  # noqa: BLE001
            logger.error("Failed to identify reducible items: %s", error)
            return _failed_pipeline_result(
                config, PipelineStage.GRAPH, TerminalReason.ADAPTER_FAILURE,
                f"identify_reducible_items: {error}", started_at, input_hash=input_hash,
            )
    else:
        original_item_ids = ()

    round_results: list[RoundExecutionResult] = []
    round_manifests: list[FixingManifest] = []
    all_recovery_attempts: list[RecoveryAttempt] = []
    current_problem = problem
    current_item_ids = original_item_ids
    original_problem = problem  # Keep reference for cumulative post-check

    for round_index in range(max_rounds):
        with logging_context(round_index=round_index, stage="reduction_round"):
            # Check time limit (only if a finite time limit is configured)
            configured_time_limit = reduction.max_end_to_end_runtime_seconds
            elapsed = perf_counter() - started_at

            # Time limit of 0 means unlimited - never exhausted
            if configured_time_limit > 0:
                remaining_time_limit = configured_time_limit - elapsed
                if remaining_time_limit <= 0:
                    logger.warning(
                        "Time limit exhausted at round %d after %.2fs",
                        round_index, elapsed,
                    )
                    return _build_pipeline_result(
                        config, round_results, round_manifests, all_recovery_attempts,
                        original_item_ids, TerminalReason.END_TO_END_TIME_LIMIT_EXHAUSTED,
                        started_at, input_hash, original_problem, adapter,
                    )
            else:
                remaining_time_limit = 0.0  # Unlimited

            logger.info(
                "Starting reduction round %d/%d %s",
                round_index + 1, max_rounds,
                f"remaining_time_limit={remaining_time_limit:.1f}s" if configured_time_limit > 0 else "time_limit=unlimited",
            )

            # The local timer includes all recovery attempts; the global timer is
            # still passed to every backend for end-to-end time limit enforcement.
            round_started_at = perf_counter()
            round_result, manifest, recovery_attempts = _run_round_with_recovery(
                current_problem, original_problem, adapter, config, round_index,
                current_item_ids, round_manifests,
                mis_solver_registry, classical_solver_registry, started_at,
                _model_export_write_path=_model_export_write_path,
            )
            round_metrics = dict(round_result.metrics)
            round_runtime = perf_counter() - round_started_at
            round_metrics["round_runtime_seconds"] = round_runtime
            if manifest is not None:
                input_size = len(manifest.retained_item_ids) + len(manifest.excluded_item_ids)
                if input_size:
                    round_metrics["round_reduction_ratio"] = len(manifest.excluded_item_ids) / input_size
            round_result = replace(round_result, metrics=round_metrics)

            round_results.append(round_result)
            all_recovery_attempts.extend(recovery_attempts)

            # Log recovery attempts
            if recovery_attempts:
                logger.info(
                    "Round %d completed with %d recovery attempts",
                    round_index, len(recovery_attempts),
                )

            # Check if round produced a valid manifest
            if manifest is None:
                # Round failed without producing a manifest - check if recoverable
                terminal = round_result.run_result.terminal_reason
                logger.warning(
                    "Round %d failed without manifest terminal_reason=%s",
                    round_index, terminal.value if terminal else "unknown",
                )
                return _build_pipeline_result(
                    config, round_results, round_manifests, all_recovery_attempts,
                    original_item_ids, terminal, started_at, input_hash,
                    original_problem, adapter,
                )

            round_manifests.append(manifest)
            if not original_item_ids:
                original_item_ids = tuple(
                    dict.fromkeys((*manifest.retained_item_ids, *manifest.excluded_item_ids))
                )

            logger.debug(
                "Round %d manifest: retained=%d excluded=%d runtime=%.2fs",
                round_index, len(manifest.retained_item_ids),
                len(manifest.excluded_item_ids), round_runtime,
            )

            # Check if we achieved success
            if round_result.run_result.run_status in (RunStatus.SUCCESS, RunStatus.PARTIAL_SUCCESS):
                logger.info(
                    "Round %d achieved %s",
                    round_index, round_result.run_result.run_status.value,
                )
                return _build_pipeline_result(
                    config, round_results, round_manifests, all_recovery_attempts,
                    original_item_ids, None, started_at, input_hash,
                    original_problem, adapter,
                )

            # Check stopping criteria for continuing
            stop_reason = _check_stopping_criteria(
                round_result, round_index, max_rounds, reduction, current_item_ids,
            )
            if stop_reason is not None:
                terminal = stop_reason if isinstance(stop_reason, TerminalReason) else None
                if terminal:
                    logger.info("Stopping at round %d: %s", round_index, terminal.value)
                return _build_pipeline_result(
                    config, round_results, round_manifests, all_recovery_attempts,
                    original_item_ids, terminal, started_at, input_hash,
                    original_problem, adapter,
                )

            # Prepare next round with restricted problem
            current_item_ids = manifest.retained_item_ids
            if not current_item_ids:
                logger.warning("Round %d: empty candidate domain", round_index)
                return _build_pipeline_result(
                    config, round_results, round_manifests, all_recovery_attempts,
                    original_item_ids, TerminalReason.CANDIDATE_DOMAIN_TOO_SMALL,
                    started_at, input_hash, original_problem, adapter,
                )

            try:
                current_problem = adapter.restrict_problem(
                    current_problem, current_item_ids, manifest
                )
            except Exception as error:  # noqa: BLE001
                logger.error("Round %d: restrict_problem failed: %s", round_index, error)
                result = _build_pipeline_result(
                    config, round_results, round_manifests, all_recovery_attempts,
                    original_item_ids, TerminalReason.ADAPTER_FAILURE, started_at,
                    input_hash, original_problem, adapter,
                )
                return replace(result, run_result=replace(
                    result.run_result, run_status=RunStatus.FAILED,
                    stage=PipelineStage.RESTRICTION,
                    terminal_reason=TerminalReason.ADAPTER_FAILURE,
                    adoption_status=AdoptionStatus.NOT_ADOPTED,
                    diagnostic_message=f"restrict_problem: {error}",
                ))

    # Reached max rounds
    logger.info("Reached maximum reduction rounds (%d)", max_rounds)
    return _build_pipeline_result(
        config, round_results, round_manifests, all_recovery_attempts,
        original_item_ids, TerminalReason.REDUCTION_ROUND_LIMIT_REACHED,
        started_at, input_hash, original_problem, adapter,
    )

def _run_round_with_recovery(
    current_problem: object, original_problem: object, adapter: ExperimentAdapter,
    config: ExperimentConfig, round_index: int, current_item_ids: tuple[str, ...],
    previous_manifests: list[FixingManifest], mis_registry: MISSolverRegistry | None,
    classical_registry: ClassicalSolverRegistry | None, started_at: float,
    *, _model_export_write_path: str | None = None,
) -> tuple[RoundExecutionResult, FixingManifest | None, list[RecoveryAttempt]]:
    """Decide whether to request a same-round expansion and solve again."""
    policy = config.reduction
    attempts: list[RecoveryAttempt] = []
    counts = _initial_counts(current_problem, adapter, config, round_index, started_at, _model_export_write_path)
    if isinstance(counts, RoundExecutionResult):
        return counts, None, attempts
    proposal = _request_proposal(current_problem, adapter, config, round_index, started_at,
                                 mis_registry, classical_registry)
    if current_item_ids and proposal.input_item_ids and set(proposal.input_item_ids) != set(current_item_ids):
        result = _failed_round(config, PipelineStage.GRAPH, TerminalReason.ADAPTER_FAILURE,
                               "Round input does not match the previous retained domain.", round_index, started_at)
        return result, None, attempts
    for attempt in range(policy.max_recovery_attempts + 1):
        result = _apply_proposal(
            current_problem, original_problem, adapter, config, proposal, counts,
            tuple(previous_manifests), classical_registry, started_at,
            _model_export_write_path=_model_export_write_path,
        )
        terminal = result.run_result.terminal_reason
        retry = (
            terminal is TerminalReason.CANDIDATE_DOMAIN_TOO_SMALL
            and policy.recovery_policy_on_domain_too_small == "retry_with_larger_domain"
        ) or (
            result.classical_result is not None
            and result.classical_result.classical_solver_status is ClassicalSolverStatus.INFEASIBLE
            and policy.recovery_policy_on_infeasible == "retry_with_larger_domain"
        )
        limit = policy.max_end_to_end_runtime_seconds
        if not retry or attempt >= policy.max_recovery_attempts or (limit and perf_counter() - started_at >= limit):
            break
        assert terminal is not None
        expanded = expand_reduction(current_problem, adapter, proposal)
        previous_size = len(proposal.retained_item_ids)
        expanded_size = len(expanded.retained_item_ids)
        attempts.append(RecoveryAttempt(
            attempt_index=attempt, trigger_reason=terminal,
            previous_domain_size=previous_size, expanded_domain_size=expanded_size,
            outcome="retry" if expanded is not proposal else "exhausted",
        ))
        if expanded is proposal:
            break
        proposal = expanded
    return result, result.fixing_manifest, attempts


def _check_stopping_criteria(
    result: RoundExecutionResult,
    round_index: int,
    max_rounds: int,
    reduction: ExperimentReductionPolicy,
    input_item_ids: tuple[str, ...],
) -> TerminalReason | str | None:
    """Check if iteration should stop. Returns reason or None to continue."""
    run_result = result.run_result

    # Success stops iteration
    if run_result.run_status in (RunStatus.SUCCESS, RunStatus.PARTIAL_SUCCESS):
        return "success"

    # Non-recoverable failures stop iteration
    can_continue = (
        result.classical_result is not None
        and result.classical_result.classical_solver_status is ClassicalSolverStatus.INFEASIBLE
        and reduction.recovery_policy_on_infeasible == "retry_with_larger_domain"
    )
    if run_result.run_status == RunStatus.FAILED and not can_continue:
        return run_result.terminal_reason

    # Check reduction ratio (stall detection)
    manifest = result.fixing_manifest
    if manifest is not None and input_item_ids:
        retained = len(manifest.retained_item_ids)
        excluded = len(input_item_ids) - retained
        if len(input_item_ids) > 0:
            ratio = excluded / len(input_item_ids)
            if ratio < reduction.min_reduction_ratio:
                return TerminalReason.CANDIDATE_DOMAIN_NO_MEANINGFUL_REDUCTION

    # Check target binary variables
    if result.residual_variable_counts is not None:
        target = reduction.target_binary_variables
        if target > 0 and result.residual_variable_counts.binary_free <= target:
            return "target_reached"

    # Max rounds check
    if round_index >= max_rounds - 1:
        return TerminalReason.REDUCTION_ROUND_LIMIT_REACHED

    return None


def _build_pipeline_result(
    config: ExperimentConfig,
    round_results: list[RoundExecutionResult],
    round_manifests: list[FixingManifest],
    recovery_attempts: list[RecoveryAttempt],
    original_item_ids: tuple[str, ...],
    terminal_reason: TerminalReason | None,
    started_at: float,
    input_hash: str | None,
    original_problem: object,
    adapter: ExperimentAdapter,
) -> ExperimentWorkflowResult:
    """Build final ExperimentWorkflowResult from accumulated round data.

    This is the unified result builder that constructs ExperimentWorkflowResult directly,
    converting RoundExecutionResult to ReductionRoundResult inline.
    """
    elapsed = perf_counter() - started_at

    # Determine final status from last round
    if round_results:
        last = round_results[-1]
        run_status = last.run_result.run_status
        stage = last.run_result.stage
        classical_status = last.run_result.classical_solver_status
        postcheck_status = last.run_result.postcheck_status
        adoption_status = last.run_result.adoption_status
        classical_result = last.classical_result
        original_counts = round_results[0].original_variable_counts
        residual_counts = last.residual_variable_counts
        objective_sense = last.objective_sense
        primal = last.original_primal_bound
        dual = last.original_dual_bound
        bound_provenance = last.original_bound_provenance
        original_claim = last.original_problem_optimality_claim
        residual_claim = last.residual_problem_optimality_claim
        postcheck = last.postcheck_result
        domain_metrics = last.domain_evaluation_metrics
    else:
        run_status = RunStatus.FAILED
        stage = PipelineStage.VALIDATION
        classical_status = ClassicalSolverStatus.NOT_RUN
        postcheck_status = PostcheckStatus.NOT_RUN
        adoption_status = AdoptionStatus.NOT_ADOPTED
        classical_result = None
        original_counts = None
        residual_counts = None
        objective_sense = "minimize"
        primal = None
        dual = None
        bound_provenance = "none"
        original_claim = "none"
        residual_claim = "unavailable"
        postcheck = None
        domain_metrics = None

    # Build cumulative manifest - MUST NOT silently fail
    cumulative_manifest: FixingManifest | None = None
    final_retained: tuple[str, ...] = ()
    cumulative_error: str | None = None

    if round_manifests:
        try:
            cumulative_manifest = cumulative_fixing_manifest(
                original_item_ids, tuple(round_manifests)
            )
            final_retained = cumulative_manifest.retained_item_ids
        except ValueError as error:
            cumulative_error = str(error)
            if run_status in (RunStatus.SUCCESS, RunStatus.PARTIAL_SUCCESS):
                run_status = RunStatus.FAILED
                terminal_reason = TerminalReason.ADAPTER_FAILURE
                adoption_status = AdoptionStatus.NOT_ADOPTED

    # Build round result summaries for RunResult
    round_result_models = tuple(
        RoundResult(
            round_index=i,
            stage=r.run_result.stage,
            terminal_reason=r.run_result.terminal_reason,
            runtime_seconds=r.metrics.get("round_runtime_seconds"),  # type: ignore[arg-type]
            metadata={
                "retained_count": len(r.retained_item_ids),
                "excluded_count": len(r.fixing_manifest.excluded_item_ids) if r.fixing_manifest else 0,
            },
        )
        for i, r in enumerate(round_results)
    )

    # Convert RoundExecutionResult to ReductionRoundResult
    converted_rounds = tuple(
        ReductionRoundResult(
            round_index=i,
            run_status=r.run_result.run_status,
            stage=r.run_result.stage,
            terminal_reason=r.run_result.terminal_reason,
            selected_mis_samples=r.selected_mis_samples,
            candidate_records=r.candidate_records,
            candidate_domain_item_records=r.candidate_domain_item_records,
            protection_declaration=r.protection_declaration,
            mis_compilation_result=r.mis_compilation_result,
            mis_execution_result=r.mis_execution_result,
            fixing_manifest=r.fixing_manifest,
            retained_item_ids=r.retained_item_ids,
            classical_result=r.classical_result,
            postcheck_result=r.postcheck_result,
            metrics=r.metrics,
            runtime_seconds=(
                r.metrics.get("round_runtime_seconds")
                if isinstance(r.metrics.get("round_runtime_seconds"), int | float)
                else None
            ),
            round_reduction_ratio=(
                r.metrics.get("round_reduction_ratio")
                if isinstance(r.metrics.get("round_reduction_ratio"), int | float)
                else None
            ),
        )
        for i, r in enumerate(round_results)
    )

    diagnostic = cumulative_error or (
        last.run_result.diagnostic_message if round_results else None
    )
    run_result = RunResult(
        run_id=config.run_identity.run_id,
        run_status=run_status,
        stage=stage,
        terminal_reason=terminal_reason,
        classical_solver_status=classical_status,
        postcheck_status=postcheck_status,
        adoption_status=adoption_status,
        round_results=round_result_models,
        diagnostic_message=diagnostic,
        config_hash=config.config_hash(),
        input_hash=input_hash,
        policy_hash=config.policy_provenance.policy_hash,
    )

    metrics: dict[str, object] = dict(last.metrics) if round_results else {}
    metrics.update({
        "end_to_end_runtime_seconds": elapsed,
        "round_count": len(round_results),
        "recovery_attempt_count": len(recovery_attempts),
    })
    if round_results and last.candidate_records:
        metrics.setdefault(
            "repaired_candidate_count",
            sum(record.repair_status == "repaired" for record in last.candidate_records),
        )
    if round_manifests:
        total_excluded = sum(len(m.excluded_item_ids) for m in round_manifests)
        if original_item_ids:
            metrics["cumulative_reduction_ratio"] = total_excluded / len(original_item_ids)
            if len(round_results) == 1:
                metrics["round_reduction_ratio"] = (
                    len(original_item_ids) - len(final_retained)
                ) / len(original_item_ids)

    # Calculate residual_problem_optimality_claim if not set
    if residual_claim == "unavailable" and classical_result and classical_result.has_usable_solution:
        residual_claim = "certified_optimal" if classical_result.is_optimal else (
            "gap_bounded" if classical_result.gap is not None else "feasible_incumbent"
        )

    # Calculate original_primal_bound from postcheck if adopted
    if primal is None and adoption_status == AdoptionStatus.ADOPTED and postcheck:
        primal = postcheck.objective_recomputed

    return ExperimentWorkflowResult(
        run_result=run_result,
        resolved_config=config,
        round_results=converted_rounds,
        recovery_attempts=tuple(recovery_attempts),
        cumulative_fixing_manifest=cumulative_manifest,
        final_retained_item_ids=final_retained,
        original_variable_counts=original_counts,
        residual_variable_counts=residual_counts,
        classical_result=classical_result,
        postcheck_result=postcheck,
        domain_evaluation_metrics=domain_metrics,
        objective_sense=objective_sense,
        original_primal_bound=primal,
        original_dual_bound=dual,
        original_bound_provenance=bound_provenance,
        original_problem_optimality_claim=original_claim,
        residual_problem_optimality_claim=residual_claim,
        metrics=metrics,
    )


def _failed_pipeline_result(
    config: ExperimentConfig,
    stage: PipelineStage,
    terminal_reason: TerminalReason | None,
    message: str,
    started_at: float,
    *,
    input_hash: str | None = None,
) -> ExperimentWorkflowResult:
    """Create a failed result before any reduction round has executed."""
    elapsed = perf_counter() - started_at

    run_result = RunResult(
        run_id=config.run_identity.run_id,
        run_status=RunStatus.FAILED,
        stage=stage,
        terminal_reason=terminal_reason,
        classical_solver_status=ClassicalSolverStatus.NOT_RUN,
        postcheck_status=PostcheckStatus.NOT_RUN,
        adoption_status=AdoptionStatus.NOT_ADOPTED,
        diagnostic_message=message,
        config_hash=config.config_hash(),
        input_hash=input_hash,
        policy_hash=config.policy_provenance.policy_hash,
    )
    return ExperimentWorkflowResult(
        run_result=run_result,
        resolved_config=config,
        metrics={"end_to_end_runtime_seconds": elapsed, "round_count": 0,
                 "recovery_attempt_count": 0},
    )
