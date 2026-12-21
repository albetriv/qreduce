"""One-round MWIS reduction and deterministic proposal expansion."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from time import perf_counter
from types import MappingProxyType

from qreduce.artifacts.metadata import redact_metadata, to_primitive
from qreduce.capabilities import validate_backend_compatibility
from qreduce.config import (
    effective_timeout,
    resolve_mis_sampling,
    validate_reduction_config,
)
from qreduce.domains import (
    DomainValidationResult,
    FixingManifest,
    ProtectionDeclaration,
    ReductionAdapter,
)
from qreduce.logging_context import logging_context
from qreduce.models import ReductionConfig
from qreduce.mwis import CanonicalMWISProblem, build_mwis_qubo, qubo_to_ising
from qreduce.mwis.energy import ising_energy, qubo_energy
from qreduce.mwis.ising import delta_to_spin
from qreduce.mwis.validation import validate_binary_selection
from qreduce.reduction.context import GraphBuildContext, compute_input_hash
from qreduce.reduction.recovery import expand_ranked_domain, rank_recovery_items
from qreduce.reduction.rounds import validate_round_manifest
from qreduce.solving.mwis import (
    MISBackendRequest,
    MISBackendResult,
    MISCompilationRequest,
    MISCompilationResult,
    MISCompletionStatus,
    MISSolverRegistry,
    RawMISSample,
    UnknownMISSolverError,
    builtin_mis_solver_registry,
    deduplicate_raw_mis_samples,
    normalize_backend_result,
)
from qreduce.solving.mwis.completion import (
    CompletionPolicy,
    CompletionPolicyId,
    complete_candidate,
)
from qreduce.status import ProblemForm, TerminalReason

logger = logging.getLogger(__name__)


class ReductionStage(StrEnum):
    """Phase in which reduction stopped, independent of the residual workflow."""

    VALIDATION = "validation"
    GRAPH = "graph"
    MIS = "mis"
    CANDIDATE_DOMAIN = "candidate_domain"
    FIXINGS = "fixings"


@dataclass(frozen=True, slots=True)
class CandidateRecord:
    """Audit record for one deduplicated MIS sample considered by the pipeline."""

    candidate_id: str
    raw_sample_id: str
    selected_item_ids: tuple[str, ...]
    raw_energy: float | None
    energy_recomputed_after_repair: float | None
    selection_weight: float | None
    num_selected: int | None
    num_violated_edges_before_repair: int
    repair_status: str
    repair_actions: tuple[str, ...] = ()
    candidate_rank_key: tuple[object, ...] | None = None
    selection_status: str = "not_selected"
    rejection_reason: str | None = None
    completion_applied: bool = False
    completion_actions: tuple[str, ...] = ()
    completion_policy_id: str | None = None
    energy_after_completion: float | None = None
    completion_runtime_seconds: float | None = None
    source_raw_sample_ids: tuple[str, ...] = ()
    raw_delta: tuple[int, ...] = ()
    repaired_delta: tuple[int, ...] | None = None
    completed_delta: tuple[int, ...] | None = None
    occurrence_count: int | None = None

    def __post_init__(self) -> None:
        if not self.candidate_id.strip() or not self.raw_sample_id.strip():
            raise ValueError("Candidate IDs cannot be blank.")
        object.__setattr__(self, "selected_item_ids", tuple(self.selected_item_ids))
        object.__setattr__(self, "repair_actions", tuple(self.repair_actions))
        object.__setattr__(self, "completion_actions", tuple(self.completion_actions))
        object.__setattr__(self, "source_raw_sample_ids", tuple(self.source_raw_sample_ids))
        object.__setattr__(self, "raw_delta", tuple(self.raw_delta))
        for name in ("repaired_delta", "completed_delta"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, tuple(getattr(self, name)))
        if self.candidate_rank_key is not None:
            object.__setattr__(self, "candidate_rank_key", tuple(self.candidate_rank_key))

    def to_dict(self) -> dict[str, object]:
        """Return the candidate audit as primitive values."""
        return redact_metadata(to_primitive(self))  # type: ignore[return-value]


@dataclass(frozen=True, slots=True)
class CandidateDomainItemRecord:
    """Audit record explaining one item's retained or excluded domain status."""

    item_id: str
    selection_frequency: int
    mean_candidate_quality: float | None
    decision: str
    reason: str

    def __post_init__(self) -> None:
        if not self.item_id.strip() or self.selection_frequency < 0:
            raise ValueError("Candidate-domain item records require valid item data.")
        if self.decision not in {"retained", "excluded"} or not self.reason.strip():
            raise ValueError("Candidate-domain item records require a decision and reason.")

    def to_dict(self) -> dict[str, object]:
        """Return the item audit as primitive values."""
        return redact_metadata(to_primitive(self))  # type: ignore[return-value]


@dataclass(frozen=True, slots=True)
class ReductionResult:
    """A reduction proposal and its audit, with no residual-solver outcome."""

    config: ReductionConfig
    stage: ReductionStage
    terminal_reason: TerminalReason | None = None
    diagnostic_message: str | None = None
    input_hash: str | None = None
    input_item_ids: tuple[str, ...] = ()
    retained_item_ids: tuple[str, ...] = ()
    fixing_manifest: FixingManifest | None = None
    selected_mis_samples: tuple[RawMISSample, ...] = ()
    candidate_records: tuple[CandidateRecord, ...] = ()
    candidate_domain_item_records: tuple[CandidateDomainItemRecord, ...] = ()
    protection_declaration: ProtectionDeclaration | None = None
    mis_compilation_result: MISCompilationResult | None = None
    mis_execution_result: MISBackendResult | None = None
    recovery_ranking: tuple[str, ...] = ()
    graph_policy_version: str | None = None
    metrics: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metrics", MappingProxyType(dict(self.metrics)))

    @property
    def is_usable(self) -> bool:
        """Indicate a validated proposal, not feasibility or optimality of the residual."""
        return self.terminal_reason is None and self.fixing_manifest is not None

    @property
    def excluded_item_ids(self) -> tuple[str, ...]:
        """Return the proposed complement, even if the proposal is too small."""
        retained = set(self.retained_item_ids)
        return tuple(item for item in self.input_item_ids if item not in retained)

    def to_dict(self) -> dict[str, object]:
        """Return redacted, serialization-ready proposal and diagnostics."""
        return redact_metadata(to_primitive(self))  # type: ignore[return-value]


def run_reduction(
    problem: object,
    adapter: ReductionAdapter,
    config: ReductionConfig,
    *,
    mis_solver_registry: MISSolverRegistry | None = None,
    graph_context: GraphBuildContext | None = None,
) -> ReductionResult:
    """Propose one round of fixings without applying them or solving the residual."""
    started_at = perf_counter()
    validation = validate_reduction_config(config)
    if not validation.is_valid:
        return _failed(config, ReductionStage.VALIDATION, validation.terminal_reason, _issues_message(validation))
    config = resolve_mis_sampling(config)
    with logging_context(run_id=config.run_identity.run_id, round_index=config.round_index):
        input_hash = compute_input_hash(adapter, problem)
        result = _propose(problem, adapter, config, mis_solver_registry, started_at, graph_context)
    metrics = dict(result.metrics)
    if graph_context is not None and graph_context.metrics:
        metrics["graph_build"] = dict(graph_context.metrics)
    if result.mis_execution_result is not None:
        execution = result.mis_execution_result
        received_count = len({(sample.node_order, sample.delta) for sample in execution.samples})
        metrics.update(
            effective_mis_reads=execution.effective_execution_parameters.get("effective_shots"),
            received_distinct_sample_count=received_count,
            unique_sample_count=received_count,
            processed_unique_sample_count=len(result.candidate_records),
            aggregated_candidate_count=len(result.selected_mis_samples),
            repaired_candidate_count=sum(record.repair_status == "repaired" for record in result.candidate_records),
        )
    elapsed = perf_counter() - started_at
    metrics["reduction_runtime_seconds"] = elapsed
    if result.is_usable and 0 < config.max_reduction_runtime_seconds <= elapsed:
        return replace(
            result, input_hash=input_hash, metrics=metrics, fixing_manifest=None,
            terminal_reason=TerminalReason.REDUCTION_TIME_LIMIT_EXHAUSTED,
            diagnostic_message="The reduction budget was exhausted before the proposal could be returned.",
        )
    return replace(result, input_hash=input_hash, metrics=metrics)


def expand_reduction(
    problem: object, adapter: ReductionAdapter, proposal: ReductionResult,
) -> ReductionResult:
    """Add one eligible ranked item and revalidate, without any MWIS backend call.

    Use the same input problem as the proposal. Return the unchanged result
    when the round cannot be expanded or its cap has been reached.
    """
    if not proposal.recovery_ranking or (
        not proposal.is_usable and proposal.terminal_reason is not TerminalReason.CANDIDATE_DOMAIN_TOO_SMALL
    ):
        return proposal
    retained = expand_ranked_domain(
        proposal.input_item_ids, proposal.retained_item_ids, proposal.recovery_ranking,
        proposal.config.reduction.candidate_domain_max_items,
    )
    if retained == proposal.retained_item_ids:
        return proposal
    return _validate_proposal(problem, adapter, replace(proposal, retained_item_ids=retained), expanded=True)


def _validate_proposal(
    problem: object, adapter: ReductionAdapter, proposal: ReductionResult, *, expanded: bool,
) -> ReductionResult:
    retained = proposal.retained_item_ids
    assert proposal.protection_declaration is not None
    proposal = replace(
        proposal, stage=ReductionStage.CANDIDATE_DOMAIN, fixing_manifest=None,
        terminal_reason=None, diagnostic_message=None,
        candidate_domain_item_records=_candidate_domain_item_records(
            proposal.input_item_ids, proposal.selected_mis_samples, retained, proposal.protection_declaration,
        ),
        metrics={**proposal.metrics, "candidate_domain_size": len(retained)},
    )

    def too_small(reason: str) -> ReductionResult:
        return replace(proposal, terminal_reason=TerminalReason.CANDIDATE_DOMAIN_TOO_SMALL, diagnostic_message=reason)

    if len(retained) < proposal.config.reduction.candidate_domain_min_items:
        return too_small("The capped candidate domain is smaller than candidate_domain_min_items.")
    try:
        domain_validation = adapter.validate_candidate_domain(problem, retained)
        if not isinstance(domain_validation, DomainValidationResult):
            raise TypeError("validate_candidate_domain must return DomainValidationResult.")
    except Exception as error:  # noqa: BLE001 - Adapter failures are normalized.
        return replace(proposal, terminal_reason=TerminalReason.ADAPTER_FAILURE,
                       diagnostic_message=f"The adapter failed while validating the candidate domain: {error}")
    if not domain_validation.is_valid:
        return too_small("; ".join(domain_validation.failure_reasons))
    if domain_validation.minimum_required_items is not None and len(retained) < domain_validation.minimum_required_items:
        return too_small("The candidate domain is smaller than the adapter's minimum_required_items.")

    proposal = replace(proposal, stage=ReductionStage.FIXINGS)
    try:
        manifest = adapter.build_fixing_manifest(problem, retained)
        if not isinstance(manifest, FixingManifest) or not _fixing_manifest_matches_candidate_domain(
            manifest, proposal.input_item_ids, retained,
        ):
            raise ValueError("The adapter returned a fixing manifest inconsistent with the candidate domain.")
        manifest = replace(
            manifest,
            round_index=proposal.config.round_index,
            source_candidate_ids=tuple(record.candidate_id for record in proposal.candidate_records
                                       if record.selection_status == "selected"),
            policy_version=proposal.graph_policy_version,
            provenance={**manifest.provenance, "recovery_expanded": True} if expanded else manifest.provenance,
        )
        validate_round_manifest(proposal.input_item_ids, manifest, proposal.config.round_index)
    except Exception as error:  # noqa: BLE001 - An invalid manifest must not escape as usable.
        return replace(proposal, terminal_reason=TerminalReason.ADAPTER_FAILURE, diagnostic_message=str(error))
    return replace(proposal, fixing_manifest=manifest)


def _propose(
    problem: object, adapter: ReductionAdapter, config: ReductionConfig,
    mis_solver_registry: MISSolverRegistry | None, started_at: float,
    graph_context: GraphBuildContext | None,
) -> ReductionResult:
    assert config.mis_solver_id is not None and config.mis_execution is not None
    mis_solver_registry = mis_solver_registry or builtin_mis_solver_registry()
    try:
        mis_solver = mis_solver_registry.create(config.mis_solver_id)
    except UnknownMISSolverError as error:
        return _failed(
            config,
            ReductionStage.VALIDATION,
            TerminalReason.INVALID_CONFIGURATION,
            str(error),
        )
    with logging_context(stage="graph_construction"):
        logger.debug("Building conflict graph")
        try:
            canonical_problem = build_canonical_mwis_problem(problem, adapter, config, graph_context=graph_context)
            graph = canonical_problem.graph
            item_ids = tuple(adapter.identify_reducible_items(problem))
            if len(set(item_ids)) != len(item_ids) or set(item_ids) != set(graph.node_ids):
                raise ValueError("The MWIS graph must contain exactly the adapter's reducible items.")
            logger.debug("Graph built: nodes=%d edges=%d", len(graph.node_ids), len(graph.edges))
        except Exception as error:  # noqa: BLE001 - Domain errors become normalized outcomes.
            logger.warning("Graph construction failed: %s", error)
            return _failed(
                config,
                ReductionStage.GRAPH,
                TerminalReason.GRAPH_CONSTRUCTION_FAILED,
                str(error),
            )

    try:
        capabilities = mis_solver.capabilities()
    except Exception as error:  # noqa: BLE001 - Extension failures must be normalized.
        return _failed(config, ReductionStage.MIS, TerminalReason.MIS_BACKEND_UNAVAILABLE, str(error))
    required_problem_form = _select_problem_form(capabilities.supported_problem_forms)
    if required_problem_form is None:
        return _failed(
            config,
            ReductionStage.MIS,
            TerminalReason.MIS_PROBLEM_REPRESENTATION_UNSUPPORTED,
            "The selected MIS solver does not support a canonical QReduce problem representation.",
        )
    capability_validation = validate_backend_compatibility(
        config.mis_execution, capabilities, required_problem_form
    )
    if not capability_validation.is_valid:
        return _failed(
            config,
            ReductionStage.MIS,
            capability_validation.terminal_reason,
            _issues_message(capability_validation),
        )
    compilation_timeout = effective_timeout(
        config.mis_execution.compilation_time_limit_seconds or 0.0,
        _remaining_time_limit_seconds(config, started_at),
        config.max_reduction_runtime_seconds,
    )
    if not compilation_timeout.validation.is_valid:
        return _time_limit_exhausted(config, ReductionStage.MIS)
    # Determine the effective timeout: None with is_unlimited means no limit (pass 0 to MWIS)
    # A finite value means use that value
    compilation_timeout_value = 0.0 if compilation_timeout.is_unlimited else (compilation_timeout.timeout_seconds or 0.0)
    try:
        # Include random seed in compilation parameters for embedding search
        effective_compilation_parameters = dict(config.mis_execution.compilation_parameters)
        if config.mis_execution.random_seed is not None:
            effective_compilation_parameters["_random_seed"] = config.mis_execution.random_seed
        compilation = mis_solver.compile(
        canonical_problem,
        MISCompilationRequest(
            run_id=config.run_identity.run_id,
            round_index=config.round_index,
            node_order=graph.node_ids,
            remaining_time_seconds=compilation_timeout_value,
            requested_provider_id=capabilities.provider_id,
            requested_backend_id=capabilities.backend_id,
            requested_backend_family=capabilities.backend_family,
            requested_execution_mode=capabilities.execution_mode,
            required_problem_form=required_problem_form,
            requested_device_id=config.mis_execution.requested_device_id,
            compilation_parameters=effective_compilation_parameters,
        ),
        )
        if not isinstance(compilation, MISCompilationResult):
            raise TypeError("MIS backend must return MISCompilationResult.")
    except Exception as error:  # noqa: BLE001 - Extension failures must be normalized.
        return _failed(config, ReductionStage.MIS, TerminalReason.MIS_COMPILATION_FAILED, str(error))
    if compilation.compiled_job is None:
        return _failed(
            config,
            ReductionStage.MIS,
            compilation.terminal_reason,
            compilation.diagnostic_message,
            mis_compilation_result=compilation,
            metrics=_run_metrics(started_at, mis_compilation_result=compilation),
        )
    execution_timeout = effective_timeout(
        config.mis_execution.execution_time_limit_seconds or 0.0,
        _remaining_time_limit_seconds(config, started_at),
        config.max_reduction_runtime_seconds,
    )
    if not execution_timeout.validation.is_valid:
        return _time_limit_exhausted(
            config, ReductionStage.MIS, mis_compilation_result=compilation
        )
    # Determine the effective timeout: None with is_unlimited means no limit (pass 0 to MWIS)
    execution_timeout_value = 0.0 if execution_timeout.is_unlimited else (execution_timeout.timeout_seconds or 0.0)
    effective_log_timeout = "unlimited" if execution_timeout.is_unlimited else f"{execution_timeout_value:.1f}s"
    with logging_context(stage="mwis_execution", solver_id=config.mis_solver_id):
        logger.info("Starting MWIS execution solver_id=%s timeout=%s", config.mis_solver_id, effective_log_timeout)
        try:
            execution = mis_solver.solve(
            compilation.compiled_job,
            MISBackendRequest(
                run_id=config.run_identity.run_id,
                round_index=config.round_index,
                compiled_job_id=compilation.compiled_job.compiled_job_id,
                node_order=graph.node_ids,
                random_seed=config.mis_execution.random_seed,
                remaining_time_seconds=execution_timeout_value,
                execution_parameters=config.mis_execution.provider_parameters,
            ),
            )
            if not isinstance(execution, MISBackendResult):
                raise TypeError("MIS backend must return MISBackendResult.")
            logger.debug("MWIS execution completed status=%s samples=%d", execution.completion_status.value, len(execution.samples) if execution.samples else 0)
        except Exception as error:  # noqa: BLE001 - Extension failures must be normalized.
            logger.warning("MWIS execution failed: %s", error)
            return _failed(
                config, ReductionStage.MIS, TerminalReason.MIS_EXECUTION_FAILED, str(error),
                mis_compilation_result=compilation,
                metrics=_run_metrics(started_at, mis_compilation_result=compilation),
            )
    if execution.completion_status not in {
        MISCompletionStatus.COMPLETED,
        MISCompletionStatus.TIME_LIMITED,
    }:
        return _failed(
            config,
            ReductionStage.MIS,
            execution.terminal_reason,
            execution.diagnostic_message,
            mis_compilation_result=compilation,
            mis_execution_result=execution,
            metrics=_run_metrics(
                started_at,
                mis_compilation_result=compilation,
                mis_execution_result=execution,
            ),
        )
    if execution.completion_status is MISCompletionStatus.TIME_LIMITED and not execution.samples:
        return _failed(
            config,
            ReductionStage.MIS,
            execution.terminal_reason or TerminalReason.MIS_EXECUTION_TIME_LIMIT_EXHAUSTED,
            execution.diagnostic_message,
            mis_compilation_result=compilation,
            mis_execution_result=execution,
            metrics=_run_metrics(
                started_at,
                mis_compilation_result=compilation,
                mis_execution_result=execution,
            ),
        )
    normalized = normalize_backend_result(canonical_problem, execution)
    if normalized.terminal_reason is not None:
        return _failed(
            config,
            ReductionStage.MIS,
            normalized.terminal_reason,
            normalized.diagnostic_message,
            mis_compilation_result=compilation,
            mis_execution_result=execution,
            metrics=_run_metrics(
                started_at,
                mis_compilation_result=compilation,
                mis_execution_result=execution,
            ),
        )
    all_distinct = deduplicate_raw_mis_samples(normalized.samples)
    ranked_distinct = tuple(sorted(
        all_distinct,
        key=lambda sample: (not sample.is_independent_set, _candidate_rank_key(sample)),
    ))
    valid_samples = _valid_or_repaired_samples(
        canonical_problem, ranked_distinct, config
    )
    unique_candidates = deduplicate_raw_mis_samples(valid_samples)
    selected_samples, selection_rejection_reasons = _select_diverse_samples_with_audit(
        unique_candidates, config
    )
    representative_ids = {sample.raw_sample_id for sample in unique_candidates}
    selection_rejection_reasons = {
        **selection_rejection_reasons,
        **{sample.raw_sample_id: "duplicate_after_processing" for sample in valid_samples
           if sample.raw_sample_id not in representative_ids},
    }
    candidate_records = _candidate_records(
        canonical_problem,
        ranked_distinct,
        valid_samples,
        selected_samples,
        selection_rejection_reasons,
        config,
    )
    if not selected_samples:
        return _failed(
            config,
            ReductionStage.CANDIDATE_DOMAIN,
            TerminalReason.NO_VALID_MIS_CANDIDATE,
            "The MIS solver produced no valid independent-set candidate samples.",
            mis_compilation_result=compilation,
            mis_execution_result=execution,
            candidate_records=candidate_records,
            metrics=_run_metrics(
                started_at,
                raw_sample_count=len(execution.samples),
                unique_sample_count=len(ranked_distinct),
                valid_candidate_count=len(valid_samples),
                mis_compilation_result=compilation,
                mis_execution_result=execution,
            ),
        )
    try:
        protection_declaration = _normalize_protection_declaration(
            adapter.declare_protected_items(problem)
        )
    except Exception as error:  # noqa: BLE001 - Adapter failures are normalized.
        return _failed(
            config,
            ReductionStage.CANDIDATE_DOMAIN,
            TerminalReason.ADAPTER_FAILURE,
            f"The adapter failed while declaring protected items: {error}",
            selected_mis_samples=selected_samples,
            candidate_records=candidate_records,
            mis_compilation_result=compilation,
            mis_execution_result=execution,
            metrics=_candidate_metrics(
                started_at,
                execution,
                compilation,
                ranked_distinct,
                valid_samples,
                selected_samples,
                (),
            ),
        )
    protected_item_ids = (
        protection_declaration.required_item_ids
        + protection_declaration.best_effort_item_ids
    )
    unknown_protected_item_ids = tuple(
        item_id for item_id in protected_item_ids if item_id not in graph.node_weights
    )
    if unknown_protected_item_ids:
        return _failed(
            config,
            ReductionStage.CANDIDATE_DOMAIN,
            TerminalReason.ADAPTER_FAILURE,
            "The adapter declared protected item IDs outside the reduction graph: "
            + ", ".join(unknown_protected_item_ids),
            selected_mis_samples=selected_samples,
            candidate_records=candidate_records,
            protection_declaration=protection_declaration,
            mis_compilation_result=compilation,
            mis_execution_result=execution,
            metrics=_candidate_metrics(
                started_at,
                execution,
                compilation,
                ranked_distinct,
                valid_samples,
                selected_samples,
                (),
            ),
        )
    if (
        len(protection_declaration.required_item_ids)
        > config.reduction.candidate_domain_max_items
    ):
        return _failed(
            config,
            ReductionStage.CANDIDATE_DOMAIN,
            TerminalReason.PROTECTED_ITEMS_EXCEED_CANDIDATE_DOMAIN_CAP,
            "The number of protected candidate-domain items exceeds candidate_domain_max_items.",
            selected_mis_samples=selected_samples,
            candidate_records=candidate_records,
            protection_declaration=protection_declaration,
            mis_compilation_result=compilation,
            mis_execution_result=execution,
            metrics=_candidate_metrics(
                started_at,
                execution,
                compilation,
                ranked_distinct,
                valid_samples,
                selected_samples,
                (),
            ),
        )
    retained_item_ids = _candidate_domain_item_ids(
        graph.node_ids,
        graph.node_weights,
        selected_samples,
        config,
        protected_item_ids=protection_declaration.required_item_ids,
        best_effort_item_ids=protection_declaration.best_effort_item_ids,
    )
    frequencies = Counter(
        item for record in candidate_records if record.selection_status == "selected"
        for item in record.selected_item_ids
    )
    recovery_items = tuple(sorted(frequencies, key=lambda item: (-frequencies[item], item)))
    proposal = ReductionResult(
        config=config,
        stage=ReductionStage.CANDIDATE_DOMAIN,
        input_item_ids=graph.node_ids,
        retained_item_ids=retained_item_ids,
        recovery_ranking=rank_recovery_items(graph.node_ids, recovery_items, graph.node_weights),
        selected_mis_samples=selected_samples,
        candidate_records=candidate_records,
        protection_declaration=protection_declaration,
        mis_compilation_result=compilation,
        mis_execution_result=execution,
        metrics=_candidate_metrics(
            started_at, execution, compilation, ranked_distinct, valid_samples,
            selected_samples, retained_item_ids,
        ),
        graph_policy_version=graph.graph_policy_version,
    )
    return _validate_proposal(problem, adapter, proposal, expanded=False)


def _failed(
    config: ReductionConfig, stage: ReductionStage, terminal_reason: TerminalReason | None,
    diagnostic_message: str | None, **audit: object,
) -> ReductionResult:
    return ReductionResult(
        config=config, stage=stage, terminal_reason=terminal_reason or TerminalReason.ADAPTER_FAILURE,
        diagnostic_message=diagnostic_message, **audit,
    )


def _issues_message(validation: object) -> str:
    issues = getattr(validation, "issues", ())
    return "; ".join(issue.message for issue in issues)


def _select_problem_form(supported_forms: frozenset[ProblemForm]) -> ProblemForm | None:
    """Choose the first canonical form accepted by the selected MIS backend."""
    for problem_form in (
        ProblemForm.MIS_GRAPH,
        ProblemForm.QUBO,
        ProblemForm.BQM,
        ProblemForm.ISING,
    ):
        if problem_form in supported_forms:
            return problem_form
    return None


def build_canonical_mwis_problem(
    problem: object, adapter: ReductionAdapter, config: ReductionConfig,
    *, graph_context: GraphBuildContext | None = None,
) -> CanonicalMWISProblem:
    """Build the same canonical problem for reduction and compile-only preflight."""
    contextual_builder = getattr(adapter, "build_conflict_graph_with_context", None)
    graph = (
        contextual_builder(problem, graph_context)
        if graph_context is not None and callable(contextual_builder)
        else adapter.build_conflict_graph(problem)
    )
    qubo = build_mwis_qubo(
        graph, _resolved_lambda_edge(config),
        allow_noncertifying_penalty=config.allow_noncertifying_penalty,
    )
    return CanonicalMWISProblem(graph, qubo, qubo_to_ising(qubo))


def _resolved_lambda_edge(config: ReductionConfig) -> float:
    """Return the validated effective edge penalty from the explicit value or policy."""
    if config.lambda_edge is not None:
        return config.lambda_edge
    assert config.lambda_edge_policy is not None
    assert config.lambda_edge_policy.effective_lambda_edge is not None
    return config.lambda_edge_policy.effective_lambda_edge


def _remaining_time_limit_seconds(
    config: ReductionConfig, started_at: float
) -> float:
    """Return the remaining budget of this reduction call.

    Returns:
        - 0.0 if the configured time limit is 0 (unlimited)
        - The positive remaining time if still available
        - A non-positive value if the time limit is exhausted
    """
    configured = config.max_reduction_runtime_seconds
    if configured == 0:
        return 0.0  # Unlimited time
    return configured - (perf_counter() - started_at)


def _time_limit_exhausted(
    config: ReductionConfig,
    stage: ReductionStage,
    retained_item_ids: tuple[str, ...] = (),
    **result_context: object,
) -> ReductionResult:
    """Produce the normalized result used when no positive backend time_limit remains."""
    return _failed(
        config,
        stage,
        TerminalReason.REDUCTION_TIME_LIMIT_EXHAUSTED,
        "The reduction budget was exhausted before the next backend invocation.",
        retained_item_ids=retained_item_ids,
        **result_context,
    )


def _candidate_metrics(
    started_at: float,
    execution: MISBackendResult,
    compilation: MISCompilationResult,
    unique_samples: tuple[RawMISSample, ...],
    valid_samples: tuple[RawMISSample, ...],
    selected_samples: tuple[RawMISSample, ...],
    retained_item_ids: tuple[str, ...],
) -> dict[str, object]:
    """Build the common in-memory observability summary after candidate selection."""
    return _run_metrics(
        started_at,
        raw_sample_count=len(execution.samples),
        unique_sample_count=len(unique_samples),
        valid_candidate_count=len(valid_samples),
        selected_candidate_count=len(selected_samples),
        candidate_domain_size=len(retained_item_ids),
        mis_compilation_result=compilation,
        mis_execution_result=execution,
    )


def _run_metrics(
    started_at: float,
    *,
    raw_sample_count: int | None = None,
    unique_sample_count: int | None = None,
    valid_candidate_count: int | None = None,
    selected_candidate_count: int | None = None,
    candidate_domain_size: int | None = None,
    mis_compilation_result: MISCompilationResult | None = None,
    mis_execution_result: MISBackendResult | None = None,
) -> dict[str, object]:
    """Build metrics that callers may inspect or persist without filesystem side effects."""
    metrics: dict[str, object] = {
        "reduction_runtime_seconds": perf_counter() - started_at
    }
    if raw_sample_count is not None:
        metrics["raw_sample_count"] = raw_sample_count
    if unique_sample_count is not None:
        metrics["unique_sample_count"] = unique_sample_count
    if valid_candidate_count is not None:
        metrics["valid_candidate_count"] = valid_candidate_count
    if selected_candidate_count is not None:
        metrics["selected_candidate_count"] = selected_candidate_count
    if candidate_domain_size is not None:
        metrics["candidate_domain_size"] = candidate_domain_size
    if mis_compilation_result is not None:
        metrics["mis_compilation_runtime_seconds"] = (
            mis_compilation_result.runtime_seconds
        )
    if mis_execution_result is not None:
        metrics["mis_execution_runtime_seconds"] = mis_execution_result.runtime_seconds
        metrics["mis_runtime_seconds"] = (
            mis_compilation_result.runtime_seconds
            if mis_compilation_result is not None
            else 0.0
        ) + mis_execution_result.runtime_seconds
        metrics["mis_provider_id"] = mis_execution_result.effective_provider_id
        metrics["mis_backend_id"] = mis_execution_result.effective_backend_id
        metrics["mis_backend_family"] = mis_execution_result.backend_family
        metrics["mis_execution_mode"] = mis_execution_result.execution_mode
        metrics["mis_device_id"] = mis_execution_result.effective_device_id
    return metrics


def _valid_or_repaired_samples(
    problem: CanonicalMWISProblem,
    samples: tuple[RawMISSample, ...],
    config: ReductionConfig,
) -> tuple[RawMISSample, ...]:
    """Return structurally valid samples, repairing invalid samples only when enabled.

    If completion is enabled, valid samples are further processed to become
    maximal independent sets. Completion is applied AFTER repair, only to
    samples that are (or have become) valid independent sets.
    """
    valid_samples: list[RawMISSample] = []
    for sample in samples:
        if sample.is_independent_set:
            valid_samples.append(sample)
        elif config.mis_execution.repair_enabled:
            repaired = _repair_sample(
                problem, sample, config.mis_execution.repair_max_iterations
            )
            if repaired is not None:
                valid_samples.append(repaired)

    # Apply optional completion to transform valid samples into maximal independent sets
    if config.mis_execution.completion_enabled:
        policy = _build_completion_policy(config)
        completed_samples: list[RawMISSample] = []
        for sample in valid_samples:
            completed = _complete_sample(problem, sample, policy)
            completed_samples.append(completed)
        return tuple(completed_samples)

    return tuple(valid_samples)


def _build_completion_policy(config: ReductionConfig) -> CompletionPolicy:
    """Build a CompletionPolicy from the resolved config."""
    policy_id_str = config.mis_execution.completion_policy_id
    policy_id = CompletionPolicyId(policy_id_str)

    return CompletionPolicy(
        policy_id=policy_id,
        enabled=config.mis_execution.completion_enabled,
        tie_breaker="node_id",  # Deterministic
    )


def _complete_sample(
    problem: CanonicalMWISProblem,
    sample: RawMISSample,
    policy: CompletionPolicy,
) -> RawMISSample:
    """Apply completion to a valid sample and update its metadata."""
    result = complete_candidate(problem.graph, sample.delta, policy)

    completed = _recomputed_sample(problem, sample, result.completed_delta)
    return replace(completed, raw_backend_metadata={
        **sample.raw_backend_metadata,
        "qreduce_completion": {
            "policy_id": policy.policy_id.value,
            "input_delta": list(sample.delta),
            "nodes_added": list(result.nodes_added),
            "runtime_seconds": result.runtime_seconds,
            "input_energy": sample.canonical_qubo_energy,
            "is_maximal": result.is_maximal,
        },
    })


def _candidate_records(
    problem: CanonicalMWISProblem,
    unique_samples: tuple[RawMISSample, ...],
    valid_samples: tuple[RawMISSample, ...],
    selected_samples: tuple[RawMISSample, ...],
    selection_rejection_reasons: Mapping[str, str],
    config: ReductionConfig,
) -> tuple[CandidateRecord, ...]:
    """Describe every deduplicated sample, including invalid and non-selected outcomes."""
    valid_by_id = {sample.raw_sample_id: sample for sample in valid_samples}
    valid_by_id.update({sample.raw_sample_id: sample for sample in selected_samples})
    selected_ids = {sample.raw_sample_id for sample in selected_samples}
    records: list[CandidateRecord] = []
    for index, sample in enumerate(unique_samples):
        processed = valid_by_id.get(sample.raw_sample_id)
        records.append(
            _candidate_record(
                f"candidate:{index:04d}",
                problem,
                sample,
                processed,
                config,
                selection_status=(
                    "selected" if sample.raw_sample_id in selected_ids else "not_selected"
                ),
                rejection_reason=_candidate_rejection_reason(
                    processed, selection_rejection_reasons, config
                ),
            )
        )
    return tuple(records)


def _candidate_record(
    candidate_id: str,
    problem: CanonicalMWISProblem,
    raw_sample: RawMISSample,
    processed_sample: RawMISSample | None,
    config: ReductionConfig,
    *,
    selection_status: str,
    rejection_reason: str | None,
) -> CandidateRecord:
    """Build one audit record without treating a sample as a certified MWIS optimum."""
    selected_item_ids = (
        tuple(
            node_id
            for node_id, value in zip(
                problem.graph.node_ids, processed_sample.delta, strict=True
            )
            if value == 1
        )
        if processed_sample is not None
        else ()
    )
    completion = processed_sample.raw_backend_metadata.get("qreduce_completion", {}) if processed_sample else {}
    before_completion = tuple(completion.get("input_delta", processed_sample.delta)) if processed_sample else ()
    was_repaired = processed_sample is not None and before_completion != raw_sample.delta
    repair_actions = (
        tuple(
            f"removed_item:{node_id}"
            for node_id, raw_value, processed_value in zip(
                problem.graph.node_ids,
                raw_sample.delta,
                before_completion,
                strict=True,
            )
            if raw_value == 1 and processed_value == 0
        )
        if was_repaired
        else ()
    )
    repair_status = (
        "repaired"
        if was_repaired
        else "valid_without_repair"
        if processed_sample is not None
        else "repair_disabled"
        if not config.mis_execution.repair_enabled
        else "repair_failed"
    )
    return CandidateRecord(
        candidate_id=candidate_id,
        raw_sample_id=raw_sample.raw_sample_id,
        selected_item_ids=selected_item_ids,
        raw_energy=raw_sample.canonical_qubo_energy,
        energy_recomputed_after_repair=(
            qubo_energy(problem.qubo, before_completion) if was_repaired else None
        ),
        selection_weight=(
            processed_sample.selection_weight if processed_sample is not None else None
        ),
        num_selected=(processed_sample.num_selected if processed_sample is not None else None),
        num_violated_edges_before_repair=raw_sample.num_violated_edges or 0,
        repair_status=repair_status,
        repair_actions=repair_actions,
        completion_applied=bool(completion.get("nodes_added")),
        completion_actions=tuple(f"added_item:{node}" for node in completion.get("nodes_added", ())),
        completion_policy_id=completion.get("policy_id"),
        completion_runtime_seconds=completion.get("runtime_seconds"),
        energy_after_completion=processed_sample.canonical_qubo_energy if completion else None,
        source_raw_sample_ids=processed_sample.source_raw_sample_ids if processed_sample else raw_sample.source_raw_sample_ids,
        raw_delta=raw_sample.delta,
        repaired_delta=before_completion if processed_sample else None,
        completed_delta=processed_sample.delta if completion else None,
        occurrence_count=processed_sample.occurrence_count if processed_sample else raw_sample.occurrence_count,
        candidate_rank_key=(
            _candidate_rank_key(processed_sample) if processed_sample is not None else None
        ),
        selection_status=selection_status,
        rejection_reason=rejection_reason,
    )


def _candidate_rejection_reason(
    processed_sample: RawMISSample | None,
    selection_rejection_reasons: Mapping[str, str],
    config: ReductionConfig,
) -> str | None:
    """Expose why a candidate did not reach the selected source-candidate set."""
    if processed_sample is None:
        return (
            "invalid_independent_set"
            if not config.mis_execution.repair_enabled
            else "repair_failed"
        )
    return selection_rejection_reasons.get(processed_sample.raw_sample_id)


def _candidate_rank_key(sample: RawMISSample) -> tuple[object, ...]:
    """Return the standard declared lexicographic ranking key for one valid sample."""
    return (
        -(sample.selection_weight or 0.0),
        -(sample.num_selected or 0),
        sample.canonical_qubo_energy
        if sample.canonical_qubo_energy is not None
        else float("inf"),
        sample.raw_sample_id,
    )


def _normalize_protection_declaration(
    declaration: tuple[str, ...] | ProtectionDeclaration,
) -> ProtectionDeclaration:
    """Accept the legacy mandatory tuple while making categorized protections explicit."""
    if isinstance(declaration, ProtectionDeclaration):
        return declaration
    return ProtectionDeclaration(mandatory_item_ids=tuple(declaration))


def _repair_sample(
    problem: CanonicalMWISProblem,
    sample: RawMISSample,
    repair_max_iterations: int,
) -> RawMISSample | None:
    """Repair conflicts by the mandatory deterministic endpoint-removal policy."""
    delta = list(sample.delta)
    for _ in range(repair_max_iterations):
        validation = validate_binary_selection(problem.graph, delta)
        if validation.is_independent_set:
            return _recomputed_sample(problem, sample, tuple(delta))
        left, right = min(validation.violated_edges)
        remove_node_id = _repair_endpoint_to_remove(problem, tuple(delta), left, right)
        delta[problem.graph.node_ids.index(remove_node_id)] = 0
    validation = validate_binary_selection(problem.graph, delta)
    if not validation.is_independent_set:
        return None
    return _recomputed_sample(problem, sample, tuple(delta))


def _repair_endpoint_to_remove(
    problem: CanonicalMWISProblem,
    delta: tuple[int, ...],
    left: str,
    right: str,
) -> str:
    """Choose an endpoint by weight, induced degree, then descending item ID."""
    selected = {
        node_id
        for node_id, value in zip(problem.graph.node_ids, delta, strict=True)
        if value == 1
    }
    induced_degree = {
        node_id: sum(
            1
            for edge_left, edge_right in problem.graph.edges
            if node_id in (edge_left, edge_right)
            and edge_left in selected
            and edge_right in selected
        )
        for node_id in (left, right)
    }
    return min(
        (left, right),
        key=lambda node_id: (
            problem.graph.node_weights[node_id],
            -induced_degree[node_id],
            _descending_lexical_key(node_id),
        ),
    )


def _descending_lexical_key(value: str) -> tuple[int, ...]:
    """Sort lexically larger IDs first while retaining a normal ascending key API."""
    return tuple(-ord(character) for character in value)


def _recomputed_sample(
    problem: CanonicalMWISProblem,
    sample: RawMISSample,
    delta: tuple[int, ...],
) -> RawMISSample:
    """Preserve raw provenance while recomputing canonical facts after repair."""
    validation = validate_binary_selection(problem.graph, delta)
    return replace(
        sample,
        delta=delta,
        canonical_qubo_energy=qubo_energy(problem.qubo, delta),
        canonical_ising_energy=ising_energy(problem.ising, delta_to_spin(delta)),
        selection_weight=validation.selection_weight,
        num_selected=validation.num_selected,
        is_independent_set=validation.is_independent_set,
        violated_edges=validation.violated_edges,
        num_violated_edges=validation.num_violated_edges,
    )


def _select_diverse_samples(
    samples: tuple[RawMISSample, ...], config: ReductionConfig
) -> tuple[RawMISSample, ...]:
    """Rank valid samples and retain up to the configured number under Jaccard diversity."""
    selected_samples, _ = _select_diverse_samples_with_audit(samples, config)
    return selected_samples


def _select_diverse_samples_with_audit(
    samples: tuple[RawMISSample, ...], config: ReductionConfig
) -> tuple[tuple[RawMISSample, ...], Mapping[str, str]]:
    """Apply diversity selection while retaining deterministic reasons for every rejection."""
    ranked_samples = sorted(samples, key=_candidate_rank_key)
    selected: list[RawMISSample] = []
    rejection_reasons: dict[str, str] = {}
    for sample in ranked_samples:
        if len(selected) == config.reduction.num_source_mis_candidates:
            rejection_reasons[sample.raw_sample_id] = "candidate_limit_reached"
        elif all(
            _jaccard_distance(sample.delta, accepted.delta)
            >= config.mis_execution.minimum_candidate_jaccard_distance
            for accepted in selected
        ):
            selected.append(sample)
        else:
            rejection_reasons[sample.raw_sample_id] = "insufficient_jaccard_distance"
    return tuple(selected), MappingProxyType(rejection_reasons)


def _jaccard_distance(
    left_delta: tuple[int, ...], right_delta: tuple[int, ...]
) -> float:
    """Return set Jaccard distance, defining two empty selections as distance zero."""
    left = {index for index, value in enumerate(left_delta) if value == 1}
    right = {index for index, value in enumerate(right_delta) if value == 1}
    union = left | right
    return 0.0 if not union else 1.0 - len(left & right) / len(union)


def _candidate_domain_item_ids(
    node_ids: tuple[str, ...],
    node_weights: Mapping[str, float],
    selected_samples: tuple[RawMISSample, ...],
    config: ReductionConfig,
    *,
    protected_item_ids: tuple[str, ...] = (),
    best_effort_item_ids: tuple[str, ...] = (),
    apply_cap: bool = True,
) -> tuple[str, ...]:
    """Aggregate candidate votes and apply declared protection before the domain cap."""
    frequencies = {node_id: 0 for node_id in node_ids}
    quality_sums = {node_id: 0.0 for node_id in node_ids}
    for sample in selected_samples:
        quality = sample.selection_weight or 0.0
        for node_id, value in zip(node_ids, sample.delta, strict=True):
            if value == 1:
                frequencies[node_id] += 1
                quality_sums[node_id] += quality
    best_effort_item_id_set = set(best_effort_item_ids)
    ranked_item_ids = tuple(sorted(
        (
            node_id
            for node_id in node_ids
            if frequencies[node_id] > 0 or node_id in best_effort_item_id_set
        ),
        key=lambda node_id: (
            -frequencies[node_id],
            -(
                quality_sums[node_id] / frequencies[node_id]
                if frequencies[node_id] > 0
                else 0.0
            ),
            -node_weights[node_id],
            node_id,
        ),
    ))
    if not apply_cap:
        return ranked_item_ids
    protected_item_id_set = set(protected_item_ids)
    protected_in_canonical_order = tuple(
        node_id for node_id in node_ids if node_id in protected_item_id_set
    )
    ranked_unprotected_item_ids = tuple(
        node_id for node_id in ranked_item_ids if node_id not in protected_item_id_set
    )
    remaining_capacity = (
        config.reduction.candidate_domain_max_items - len(protected_in_canonical_order)
    )
    return protected_in_canonical_order + ranked_unprotected_item_ids[:remaining_capacity]


def _candidate_domain_item_records(
    node_ids: tuple[str, ...],
    selected_samples: tuple[RawMISSample, ...],
    retained_item_ids: tuple[str, ...],
    protection_declaration: ProtectionDeclaration,
) -> tuple[CandidateDomainItemRecord, ...]:
    """Record the policy reason for every retained or excluded graph item."""
    frequencies = {node_id: 0 for node_id in node_ids}
    quality_sums = {node_id: 0.0 for node_id in node_ids}
    for sample in selected_samples:
        quality = sample.selection_weight or 0.0
        for node_id, value in zip(node_ids, sample.delta, strict=True):
            if value == 1:
                frequencies[node_id] += 1
                quality_sums[node_id] += quality
    retained_item_id_set = set(retained_item_ids)
    required_item_id_set = set(protection_declaration.required_item_ids)
    best_effort_item_id_set = set(protection_declaration.best_effort_item_ids)
    records: list[CandidateDomainItemRecord] = []
    for node_id in node_ids:
        frequency = frequencies[node_id]
        mean_quality = quality_sums[node_id] / frequency if frequency else None
        if node_id in retained_item_id_set:
            reason = (
                "required_protection"
                if node_id in required_item_id_set
                else "best_effort_protection"
                if node_id in best_effort_item_id_set
                else "selected_candidate_aggregation"
            )
            decision = "retained"
        else:
            reason = (
                "best_effort_protection_excluded_by_cap"
                if node_id in best_effort_item_id_set
                else "candidate_domain_cap"
                if frequency > 0
                else "not_present_in_selected_candidates"
            )
            decision = "excluded"
        records.append(
            CandidateDomainItemRecord(
                item_id=node_id,
                selection_frequency=frequency,
                mean_candidate_quality=mean_quality,
                decision=decision,
                reason=reason,
            )
        )
    return tuple(records)


def _fixing_manifest_matches_candidate_domain(
    fixing_manifest: FixingManifest,
    graph_node_ids: tuple[str, ...],
    retained_item_ids: tuple[str, ...],
) -> bool:
    """Ensure an adapter fixes exactly the graph items outside the requested domain."""
    retained_item_id_set = set(retained_item_ids)
    expected_excluded_item_ids = tuple(
        node_id for node_id in graph_node_ids if node_id not in retained_item_id_set
    )
    return (
        fixing_manifest.retained_item_ids == retained_item_ids
        and fixing_manifest.excluded_item_ids == expected_excluded_item_ids
    )
