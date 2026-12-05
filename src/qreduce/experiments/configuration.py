"""Configuration and static validation for experiment workflows."""

from dataclasses import dataclass, field, replace

from qreduce.config import (
    ValidationIssue,
    ValidationResult,
    _add_issue,
    _require_finite_at_least,
    _require_finite_nonnegative,
    _require_int_at_least,
    _require_nonempty,
    _validate_reduction_fields,
    resolve_mis_sampling,
)
from qreduce.models import (
    ClassicalSolveOptions,
    LambdaEdgePolicy,
    MISExecutionOptions,
    PolicyProvenance,
    ReductionConfig,
    ReductionPolicy,
    RunIdentity,
)

DEFAULT_CLASSICAL_TIME_LIMIT_SECONDS: float = 60.0
DEFAULT_END_TO_END_RUNTIME_SECONDS: float = 60.0
_VALID_RECOVERY_POLICIES = {"fail", "retry_with_larger_domain"}


@dataclass(frozen=True, slots=True)
class ExperimentReductionPolicy:
    """Resolved controls for the reduction portion of a run.

    Attributes:
        max_end_to_end_runtime_seconds: Maximum wall-clock time for the entire
            pipeline run, shared across all rounds and recovery attempts.
            A value of 0 means no time limit is enforced. The time limit does not
            reset between rounds or recovery attempts. Default is 60 seconds
            when not explicitly configured.
    """

    max_reduction_rounds: int
    candidate_domain_min_items: int
    candidate_domain_max_items: int
    num_source_mis_candidates: int
    min_reduction_ratio: float
    target_binary_variables: int
    max_end_to_end_runtime_seconds: float
    recovery_policy_on_domain_too_small: str = "fail"
    recovery_policy_on_infeasible: str = "fail"
    max_recovery_attempts: int = 0



@dataclass(frozen=True, slots=True)
class ExperimentConfig:
    """Complete immutable request, resolved before a QReduce run begins."""

    schema_version: str
    reduction: ExperimentReductionPolicy
    lambda_edge: float | None
    lambda_edge_policy: LambdaEdgePolicy | None
    allow_noncertifying_penalty: bool
    mis_solver_id: str | None
    mis_execution: MISExecutionOptions | None
    classical_solve: ClassicalSolveOptions
    run_identity: RunIdentity
    policy_provenance: PolicyProvenance = field(default_factory=PolicyProvenance)

    def for_round(self, round_index: int, *, budget_seconds: float = 0.0) -> ReductionConfig:
        """Project this experiment onto a single reduction-only request."""
        return ReductionConfig(
            schema_version=self.schema_version,
            reduction=ReductionPolicy(
                candidate_domain_min_items=self.reduction.candidate_domain_min_items,
                candidate_domain_max_items=self.reduction.candidate_domain_max_items,
                num_source_mis_candidates=self.reduction.num_source_mis_candidates,
            ),
            lambda_edge=self.lambda_edge,
            lambda_edge_policy=self.lambda_edge_policy,
            allow_noncertifying_penalty=self.allow_noncertifying_penalty,
            mis_solver_id=self.mis_solver_id,
            mis_execution=self.mis_execution,
            run_identity=self.run_identity,
            policy_provenance=self.policy_provenance,
            round_index=round_index,
            max_reduction_runtime_seconds=budget_seconds,
        )

    def to_dict(self) -> dict[str, object]:
        """Return a deterministic, serialization-ready representation."""
        from qreduce.artifacts.metadata import redact_metadata, to_primitive

        return redact_metadata(to_primitive(self))  # type: ignore[return-value]

    def to_canonical_json(self) -> str:
        """Return deterministic JSON suitable for persisted resolved configuration."""
        from qreduce.artifacts.metadata import canonical_json

        return canonical_json(self)

    def config_hash(self) -> str:
        """Return the SHA-256 digest of this resolved configuration."""
        from qreduce.artifacts.metadata import sha256_hex

        return sha256_hex(self)




def resolve_experiment_sampling(config: ExperimentConfig) -> ExperimentConfig:
    """Record effective MWIS defaults in the experiment artifact configuration."""
    if config.reduction.max_reduction_rounds == 0:
        return config
    return replace(config, mis_execution=resolve_mis_sampling(config.for_round(0)).mis_execution)


def validate_experiment_config(config: ExperimentConfig) -> ValidationResult:
    """Validate workflow policy and the independent MWIS and residual options."""
    issues: list[ValidationIssue] = []
    reduction = config.reduction
    _validate_reduction_fields(issues, config.for_round(0), active=reduction.max_reduction_rounds != 0)
    classical = config.classical_solve

    if classical.model_export_enabled and (
        not isinstance(classical.model_export_path, str)
        or not classical.model_export_path.strip()
    ):
        _add_issue(
            issues, "missing_export_path", "classical_solve.model_export_path",
            "Model export requires an explicit non-blank file path.",
        )
    if type(reduction.max_reduction_rounds) is int and reduction.max_reduction_rounds == 0 and (
        config.mis_solver_id is not None or config.mis_execution is not None
    ):
        _add_issue(issues, "mis_requires_reduction", "mis_solver_id",
                   "mis_solver_id and mis_execution must be absent for a classical-only run.")
    _require_nonempty(
        issues, "classical_solve.classical_solver_id", classical.classical_solver_id
    )

    _require_int_at_least(
        issues,
        "reduction.max_reduction_rounds",
        reduction.max_reduction_rounds,
        0,
    )
    # Recovery requires at least one reduction round
    if reduction.max_reduction_rounds == 0:
        if reduction.max_recovery_attempts != 0:
            _add_issue(
                issues,
                "recovery_requires_reduction",
                "reduction.max_recovery_attempts",
                "Recovery requires max_reduction_rounds >= 1.",
            )
        if reduction.recovery_policy_on_domain_too_small != "fail":
            _add_issue(
                issues,
                "recovery_requires_reduction",
                "reduction.recovery_policy_on_domain_too_small",
                "Recovery requires max_reduction_rounds >= 1.",
            )
        if reduction.recovery_policy_on_infeasible != "fail":
            _add_issue(
                issues,
                "recovery_requires_reduction",
                "reduction.recovery_policy_on_infeasible",
                "Recovery requires max_reduction_rounds >= 1.",
            )
    _require_int_at_least(
        issues,
        "reduction.target_binary_variables",
        reduction.target_binary_variables,
        0,
    )
    _require_finite_at_least(
        issues, "reduction.min_reduction_ratio", reduction.min_reduction_ratio, 0.0
    )
    if reduction.min_reduction_ratio > 1.0:
        _add_issue(
            issues,
            "ratio_above_one",
            "reduction.min_reduction_ratio",
            "min_reduction_ratio cannot exceed 1.",
        )
    _require_finite_nonnegative(
        issues,
        "reduction.max_end_to_end_runtime_seconds",
        reduction.max_end_to_end_runtime_seconds,
    )
    _validate_recovery_policy(
        issues,
        "reduction.recovery_policy_on_domain_too_small",
        reduction.recovery_policy_on_domain_too_small,
    )
    _validate_recovery_policy(
        issues,
        "reduction.recovery_policy_on_infeasible",
        reduction.recovery_policy_on_infeasible,
    )
    _require_int_at_least(
        issues,
        "reduction.max_recovery_attempts",
        reduction.max_recovery_attempts,
        0,
    )
    if reduction.max_recovery_attempts > 0 and (
        reduction.recovery_policy_on_domain_too_small == "fail"
        and reduction.recovery_policy_on_infeasible == "fail"
    ):
        _add_issue(
            issues,
            "recovery_attempts_without_policy",
            "reduction.max_recovery_attempts",
            "max_recovery_attempts > 0 requires at least one recovery policy other than fail.",
        )
    _require_finite_nonnegative(
        issues, "classical_solve.time_limit_seconds", classical.time_limit_seconds
    )
    if classical.mip_gap_tolerance is not None:
        _require_finite_at_least(
            issues,
            "classical_solve.mip_gap_tolerance",
            classical.mip_gap_tolerance,
            0.0,
        )
    if classical.threads is not None:
        _require_int_at_least(issues, "classical_solve.threads", classical.threads, 1)
    for name in (
        "primal_feasibility_tolerance", "integrality_tolerance",
        "objective_recomputation_absolute_tolerance", "objective_recomputation_relative_tolerance",
    ):
        _require_finite_at_least(issues, f"classical_solve.{name}", getattr(classical, name), 0.0)
    return ValidationResult.invalid(*issues) if issues else ValidationResult.valid()


def _validate_recovery_policy(
    issues: list[ValidationIssue], field: str, value: str
) -> None:
    if value not in _VALID_RECOVERY_POLICIES:
        _add_issue(
            issues,
            "invalid_recovery_policy",
            field,
            f"Recovery policy must be one of: {', '.join(sorted(_VALID_RECOVERY_POLICIES))}.",
        )
