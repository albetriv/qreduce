"""Validation helpers for immutable resolved run configuration."""

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace

from qreduce.models import MISExecutionOptions, ResolvedRunConfig
from qreduce.status import TerminalReason

# Default timeout for classical solver invocations when not explicitly configured.
# Used by experiment interfaces (portfolio, facility_location, web) as the default
# value for classical_time_limit_seconds.
DEFAULT_CLASSICAL_TIME_LIMIT_SECONDS: float = 60.0

# Default time limit for end-to-end pipeline execution when not configured.
DEFAULT_END_TO_END_RUNTIME_SECONDS: float = 60.0

LOCAL_CHAIN_EMBEDDING_PROFILES = ("pegasus_p16", "zephyr_z12")

# Defaults for low-level requests when an experiment has not provided a budget.
DEFAULT_MIS_SHOTS = 1
DEFAULT_DWAVE_NUM_READS = 1
DEFAULT_IBM_QPU_SHOTS = 1024


def resolve_mis_sampling(config: ResolvedRunConfig) -> ResolvedRunConfig:
    """Resolve built-in sampling budgets and default the processing cap to final reads."""
    execution = config.mis_execution
    if execution is None or config.reduction.max_reduction_rounds == 0:
        return config
    params = dict(execution.provider_parameters)
    match config.mis_solver_id:
        case "dwave_simulated_annealing":
            budget = params.setdefault("num_reads", DEFAULT_DWAVE_NUM_READS)
        case "ibm_cloud_qpu":
            budget = params.setdefault("shots", DEFAULT_IBM_QPU_SHOTS)
        case "ibm_local_simulator" | "pasqal_local" | "pasqal_cloud_emulator":
            budget = params.setdefault("shots", DEFAULT_MIS_SHOTS)
        case "aws_braket_hybrid":
            qaoa = params.get("qaoa")
            budget = qaoa.get("final_shots") if isinstance(qaoa, Mapping) else None
        case _:
            budget = next((params[key] for key in ("final_shots", "shots", "num_reads")
                           if key in params), None)
    limit = execution.max_distinct_samples
    if limit is None and type(budget) is int and budget > 0:
        limit = budget
    return replace(config, mis_execution=replace(
        execution, max_distinct_samples=limit, provider_parameters=params,
    ))


def validate_chain_strength(
    value: object,
    *,
    embedding_profile: object,
    solver_id: str | None = "dwave_simulated_annealing",
    reduction_active: bool = True,
) -> str | None:
    """Validate an explicit chain strength and its compilation context."""
    try:
        valid_value = (
            isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value > 0
        )
    except OverflowError:
        valid_value = False
    if not valid_value:
        return "chain_strength must be a finite number strictly greater than zero (not a boolean)."
    if (
        not reduction_active
        or solver_id != "dwave_simulated_annealing"
        or embedding_profile not in LOCAL_CHAIN_EMBEDDING_PROFILES
    ):
        return (
            "chain_strength requires active reduction, mis_solver_id='dwave_simulated_annealing' "
            "and embedding_profile='pegasus_p16' or 'zephyr_z12'."
        )
    return None


def validate_timeout_value(value: object, field_name: str) -> str | None:
    """Validate a timeout or time limit value.

    Accepts finite floats >= 0. Rejects booleans, NaN, infinity, negative
    values, and non-numeric types. Returns None if valid, or an error message.

    Args:
        value: The value to validate.
        field_name: The name of the field for error messages.

    Returns:
        None if valid, or an error message string if invalid.
    """
    if isinstance(value, bool):
        return f"{field_name} must be a number, not a boolean"
    if not isinstance(value, (int, float)):
        return f"{field_name} must be a number, got {type(value).__name__}"
    if not math.isfinite(value):
        return f"{field_name} must be a finite number, not NaN or infinity"
    if value < 0:
        return f"{field_name} must be >= 0 (0 means unlimited)"
    return None


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    """One observable validation violation without runtime-specific objects."""

    code: str
    field: str
    message: str


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """Serializable outcome of pre-execution validation."""

    is_valid: bool
    terminal_reason: TerminalReason | None
    issues: tuple[ValidationIssue, ...] = ()

    @classmethod
    def valid(cls) -> "ValidationResult":
        """Create a successful validation result."""
        return cls(is_valid=True, terminal_reason=None)

    @classmethod
    def invalid(
        cls,
        *issues: ValidationIssue,
        terminal_reason: TerminalReason = TerminalReason.INVALID_CONFIGURATION,
    ) -> "ValidationResult":
        """Create an invalid result with a normalized terminal reason."""
        return cls(is_valid=False, terminal_reason=terminal_reason, issues=issues)


@dataclass(frozen=True, slots=True)
class EffectiveTimeout:
    """Timeout determined from classical limit and remaining time.

    Represents the actual time limit to pass to a backend, distinguishing:
    - A finite limit (timeout_seconds > 0)
    - No configured limit (is_unlimited=True, timeout_seconds=None)
    - Time limit exhausted (is_unlimited=False, timeout_seconds=None, validation invalid)

    The backend should:
    - Apply the limit if timeout_seconds is finite and positive
    - Run without a time limit if is_unlimited is True
    - Not run at all if validation is invalid (time limit exhausted)
    """

    timeout_seconds: float | None
    validation: ValidationResult
    is_unlimited: bool = False


def validate_resolved_run_config(config: ResolvedRunConfig) -> ValidationResult:
    """Validate static invariants without inspecting a reduction graph."""
    issues: list[ValidationIssue] = []
    reduction = config.reduction
    execution = config.mis_execution
    completion_policies = {"disabled", "greedy_by_weight", "greedy_by_degree", "greedy_weight_degree"}
    if execution is not None and not isinstance(execution.completion_enabled, bool):
        _add_issue(issues, "invalid_boolean", "mis_execution.completion_enabled", "Completion flag must be a boolean.")
    if execution is not None and (not isinstance(execution.completion_policy_id, str) or execution.completion_policy_id not in completion_policies):
        _add_issue(issues, "unknown_policy", "mis_execution.completion_policy_id", "Unknown completion policy.")
    elif execution is not None and isinstance(execution.completion_enabled, bool) and execution.completion_enabled == (execution.completion_policy_id == "disabled"):
        _add_issue(issues, "inconsistent_policy", "mis_execution.completion_policy_id", "Completion flag and policy must agree; enable with a non-disabled policy.")
    classical = config.classical_solve

    if classical.model_export_enabled and (
        not isinstance(classical.model_export_path, str)
        or not classical.model_export_path.strip()
    ):
        _add_issue(
            issues, "missing_export_path", "classical_solve.model_export_path",
            "Model export requires an explicit non-blank file path.",
        )

    _require_nonempty(issues, "schema_version", config.schema_version)
    _require_nonempty(issues, "run_identity.run_id", config.run_identity.run_id)
    if type(reduction.max_reduction_rounds) is int and reduction.max_reduction_rounds == 0:
        if config.mis_solver_id is not None or execution is not None:
            _add_issue(issues, "mis_requires_reduction", "mis_solver_id",
                       "mis_solver_id and mis_execution must be absent for a classical-only run.")
    else:
        if not isinstance(config.mis_solver_id, str) or not config.mis_solver_id.strip():
            _add_issue(issues, "missing_mis_solver", "mis_solver_id",
                       "Active reduction requires an explicit MIS backend (mis_solver_id).")
        if execution is None:
            _add_issue(issues, "missing_mis_execution", "mis_execution",
                       "Active reduction requires MIS execution options.")
    if execution is not None and execution.requested_device_id is not None and (
        not isinstance(execution.requested_device_id, str) or not execution.requested_device_id.strip()
    ):
        _add_issue(
            issues, "blank_value", "mis_execution.requested_device_id",
            "Device ID must be a non-blank string.",
        )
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
        "reduction.candidate_domain_min_items",
        reduction.candidate_domain_min_items,
        0,
    )
    _require_int_at_least(
        issues,
        "reduction.candidate_domain_max_items",
        reduction.candidate_domain_max_items,
        0,
    )
    if reduction.candidate_domain_min_items > reduction.candidate_domain_max_items:
        _add_issue(
            issues,
            "candidate_domain_bounds_inverted",
            "reduction.candidate_domain_min_items",
            "candidate_domain_min_items cannot exceed candidate_domain_max_items.",
        )
    _require_int_at_least(
        issues,
        "reduction.num_source_mis_candidates",
        reduction.num_source_mis_candidates,
        1,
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

    if config.lambda_edge is None and config.lambda_edge_policy is None:
        _add_issue(
            issues,
            "missing_lambda_edge",
            "lambda_edge",
            "A lambda_edge or lambda_edge_policy is required.",
        )
    if config.lambda_edge is not None:
        _require_finite_above_zero(issues, "lambda_edge", config.lambda_edge)
    if config.lambda_edge_policy is not None:
        _require_nonempty(
            issues, "lambda_edge_policy.policy_id", config.lambda_edge_policy.policy_id
        )
        _require_nonempty(
            issues,
            "lambda_edge_policy.policy_version",
            config.lambda_edge_policy.policy_version,
        )
        if config.lambda_edge_policy.effective_lambda_edge is not None:
            _require_finite_above_zero(
                issues,
                "lambda_edge_policy.effective_lambda_edge",
                config.lambda_edge_policy.effective_lambda_edge,
            )
        elif config.lambda_edge is None:
            _add_issue(
                issues,
                "missing_effective_lambda_edge",
                "lambda_edge_policy.effective_lambda_edge",
                "A lambda_edge_policy used without lambda_edge must declare effective_lambda_edge.",
            )
    if (
        config.lambda_edge is not None
        and config.lambda_edge_policy is not None
        and config.lambda_edge_policy.effective_lambda_edge is not None
        and config.lambda_edge != config.lambda_edge_policy.effective_lambda_edge
    ):
        _add_issue(
            issues,
            "lambda_edge_policy_mismatch",
            "lambda_edge_policy.effective_lambda_edge",
            "lambda_edge and lambda_edge_policy.effective_lambda_edge must match when both are provided.",
        )
    if config.allow_noncertifying_penalty and config.lambda_edge_policy is None:
        _add_issue(
            issues,
            "noncertifying_policy_missing",
            "lambda_edge_policy",
            "A noncertifying penalty requires explicit lambda_edge_policy provenance.",
        )
    if (
        config.allow_noncertifying_penalty
        and config.lambda_edge_policy is not None
        and not config.lambda_edge_policy.noncertifying_behavior
    ):
        _add_issue(
            issues,
            "noncertifying_behavior_missing",
            "lambda_edge_policy.noncertifying_behavior",
            "A noncertifying penalty policy must declare its intended behavior.",
        )

    if execution is not None:
        _validate_mis_execution(issues, execution)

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
    for field in (
        "primal_feasibility_tolerance", "integrality_tolerance",
        "objective_recomputation_absolute_tolerance", "objective_recomputation_relative_tolerance",
    ):
        _require_finite_at_least(issues, f"classical_solve.{field}", getattr(classical, field), 0.0)
    if execution is not None:
        _validate_mis_compilation(issues, config, execution)
    return ValidationResult.invalid(*issues) if issues else ValidationResult.valid()


def _validate_mis_execution(issues: list[ValidationIssue], execution: MISExecutionOptions) -> None:
    if execution.max_distinct_samples is not None:
        _require_int_at_least(
            issues, "mis_execution.max_distinct_samples", execution.max_distinct_samples, 1
        )
    _require_int_at_least(
        issues,
        "mis_execution.repair_max_iterations",
        execution.repair_max_iterations,
        0,
    )
    _require_int_at_least(
        issues,
        "mis_execution.exact_solver_max_variables",
        execution.exact_solver_max_variables,
        0,
    )
    _require_finite_at_least(
        issues,
        "mis_execution.minimum_candidate_jaccard_distance",
        execution.minimum_candidate_jaccard_distance,
        0.0,
    )
    if execution.minimum_candidate_jaccard_distance > 1.0:
        _add_issue(
            issues,
            "distance_above_one",
            "mis_execution.minimum_candidate_jaccard_distance",
            "minimum_candidate_jaccard_distance cannot exceed 1.",
        )
    _require_optional_timeout(
        issues,
        "mis_execution.execution_time_limit_seconds",
        execution.execution_time_limit_seconds,
    )
    _require_optional_timeout(
        issues,
        "mis_execution.compilation_time_limit_seconds",
        execution.compilation_time_limit_seconds,
    )


def _validate_mis_compilation(
    issues: list[ValidationIssue], config: ResolvedRunConfig, execution: MISExecutionOptions,
) -> None:
    reduction = config.reduction
    # Embedding profile validation
    # Distinguish between: key absent (OK), key=string (validate), key=None (reject)
    compilation_params = execution.compilation_parameters
    has_embedding_profile_key = "embedding_profile" in compilation_params
    embedding_profile = compilation_params.get("embedding_profile")
    hardware_profiles = LOCAL_CHAIN_EMBEDDING_PROFILES
    valid_profiles = ("none", *hardware_profiles)

    if has_embedding_profile_key:
        if embedding_profile is None:
            # Explicit None is not allowed - use "none" string or omit the key
            _add_issue(
                issues,
                "embedding_profile_explicit_none",
                "mis_execution.compilation_parameters.embedding_profile",
                "embedding_profile=None is not allowed. Use \"none\" or omit the key.",
            )
        elif not isinstance(embedding_profile, str):
            # Must be a string (reject numbers, booleans, lists, etc.)
            _add_issue(
                issues,
                "invalid_embedding_profile_type",
                "mis_execution.compilation_parameters.embedding_profile",
                f"embedding_profile must be a string, got {type(embedding_profile).__name__}.",
            )
        elif embedding_profile not in valid_profiles:
            _add_issue(
                issues,
                "invalid_embedding_profile_value",
                "mis_execution.compilation_parameters.embedding_profile",
                f"embedding_profile='{embedding_profile}' is not valid. "
                f"Allowed values: {', '.join(valid_profiles)}.",
            )
        elif embedding_profile in hardware_profiles:
            # Hardware profile requires dwave_simulated_annealing solver
            if config.mis_solver_id != "dwave_simulated_annealing":
                _add_issue(
                    issues,
                    "embedding_requires_dwave_solver",
                    "mis_execution.compilation_parameters.embedding_profile",
                    f"embedding_profile='{embedding_profile}' requires "
                    "mis_solver_id='dwave_simulated_annealing'.",
                )
            # Hardware profile requires reduction enabled
            if reduction.max_reduction_rounds == 0:
                _add_issue(
                    issues,
                    "embedding_requires_reduction",
                    "mis_execution.compilation_parameters.embedding_profile",
                    f"embedding_profile='{embedding_profile}' requires max_reduction_rounds >= 1.",
                )

    if "chain_strength" in compilation_params:
        error = validate_chain_strength(
            compilation_params["chain_strength"],
            embedding_profile=embedding_profile,
            solver_id=config.mis_solver_id,
            reduction_active=reduction.max_reduction_rounds > 0,
        )
        if error:
            _add_issue(issues, "invalid_chain_strength", "mis_execution.compilation_parameters.chain_strength", error)


def effective_timeout(
    requested_timeout_seconds: float,
    remaining_end_to_end_seconds: float,
    configured_end_to_end_runtime_seconds: float,
) -> EffectiveTimeout:
    """Compute the effective timeout for a backend invocation.

    This function determines the actual time limit considering three inputs:
    - The requested timeout for this specific operation (e.g., classical solver limit)
    - The remaining end-to-end time limit (configured time limit minus elapsed time)
    - The originally configured end-to-end time limit (to distinguish 0=unlimited from exhausted)

    Semantics of 0:
    - requested_timeout_seconds = 0: No limit for this operation
    - configured_end_to_end_runtime_seconds = 0: No global time limit

    Return cases:
    - Time limit exhausted (remaining <= 0 with configured > 0): invalid, backend should not run
    - Both unlimited (timeout=0 and time_limit=0): is_unlimited=True, no time limit
    - Timeout unlimited, time limit finite: use remaining time
    - Timeout finite, time limit unlimited: use timeout
    - Both finite: use minimum of timeout and remaining time

    Args:
        requested_timeout_seconds: Per-operation limit (0 = unlimited).
        remaining_end_to_end_seconds: Remaining time (may be <= 0 if exhausted).
        configured_end_to_end_runtime_seconds: Original time_limit (0 = unlimited).

    Returns:
        EffectiveTimeout with the resolved limit, validity, and unlimited flag.
    """
    # Validate inputs - reject booleans and non-finite values
    if isinstance(requested_timeout_seconds, bool) or not math.isfinite(requested_timeout_seconds) or requested_timeout_seconds < 0:
        return EffectiveTimeout(
            timeout_seconds=None,
            validation=ValidationResult.invalid(
                ValidationIssue(
                    code="invalid_requested_timeout",
                    field="requested_timeout_seconds",
                    message="Requested timeout must be a finite number >= 0.",
                )
            ),
            is_unlimited=False,
        )

    if isinstance(configured_end_to_end_runtime_seconds, bool) or not math.isfinite(configured_end_to_end_runtime_seconds) or configured_end_to_end_runtime_seconds < 0:
        return EffectiveTimeout(
            timeout_seconds=None,
            validation=ValidationResult.invalid(
                ValidationIssue(
                    code="invalid_configured_runtime",
                    field="configured_end_to_end_runtime_seconds",
                    message="Configured time limit must be a finite number >= 0.",
                )
            ),
            is_unlimited=False,
        )

    # Residual may be negative if exhausted, but must still be finite (not NaN/inf)
    if isinstance(remaining_end_to_end_seconds, bool) or not math.isfinite(remaining_end_to_end_seconds):
        return EffectiveTimeout(
            timeout_seconds=None,
            validation=ValidationResult.invalid(
                ValidationIssue(
                    code="invalid_remaining_time",
                    field="remaining_end_to_end_seconds",
                    message="Remaining time must be a finite number.",
                )
            ),
            is_unlimited=False,
        )

    timeout_unlimited = requested_timeout_seconds == 0
    time_limit_unlimited = configured_end_to_end_runtime_seconds == 0

    # Case 1: Time limit is configured (finite > 0) but exhausted
    if not time_limit_unlimited and remaining_end_to_end_seconds <= 0:
        return EffectiveTimeout(
            timeout_seconds=None,
            validation=ValidationResult.invalid(
                ValidationIssue(
                    code="time_limit_exhausted",
                    field="remaining_end_to_end_seconds",
                    message="The end-to-end time limit has been exhausted.",
                ),
                terminal_reason=TerminalReason.END_TO_END_TIME_LIMIT_EXHAUSTED,
            ),
            is_unlimited=False,
        )

    # Case 2: Both limits are unlimited (0)
    if timeout_unlimited and time_limit_unlimited:
        return EffectiveTimeout(
            timeout_seconds=None,
            validation=ValidationResult.valid(),
            is_unlimited=True,
        )

    # Case 3: Timeout is unlimited but time limit is finite
    if timeout_unlimited:
        # Use the full remaining time
        return EffectiveTimeout(
            timeout_seconds=remaining_end_to_end_seconds,
            validation=ValidationResult.valid(),
            is_unlimited=False,
        )

    # Case 4: Time limit is unlimited but timeout is finite
    if time_limit_unlimited:
        return EffectiveTimeout(
            timeout_seconds=requested_timeout_seconds,
            validation=ValidationResult.valid(),
            is_unlimited=False,
        )

    # Case 5: Both are finite - use the minimum
    return EffectiveTimeout(
        timeout_seconds=min(requested_timeout_seconds, remaining_end_to_end_seconds),
        validation=ValidationResult.valid(),
        is_unlimited=False,
    )


def _add_issue(
    issues: list[ValidationIssue], code: str, field: str, message: str
) -> None:
    issues.append(ValidationIssue(code=code, field=field, message=message))


def _require_nonempty(issues: list[ValidationIssue], field: str, value: str) -> None:
    if not value.strip():
        _add_issue(issues, "blank_value", field, "Value cannot be blank.")


def _require_int_at_least(
    issues: list[ValidationIssue], field: str, value: int, minimum: int
) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        _add_issue(
            issues,
            "integer_below_minimum",
            field,
            f"Value must be an integer >= {minimum}.",
        )




def _require_finite_at_least(
    issues: list[ValidationIssue], field: str, value: float, minimum: float
) -> None:
    if not math.isfinite(value) or value < minimum:
        _add_issue(
            issues,
            "invalid_numeric_value",
            field,
            f"Value must be finite and >= {minimum}.",
        )


def _require_finite_nonnegative(
    issues: list[ValidationIssue], field: str, value: float
) -> None:
    """Require a finite value >= 0.

    Used for timeout and time limit fields where 0 means 'unlimited'.
    Rejects booleans, negative values, NaN, and infinity.
    """
    if isinstance(value, bool) or not math.isfinite(value) or value < 0:
        _add_issue(
            issues,
            "invalid_nonnegative_value",
            field,
            "Value must be finite and >= 0.",
        )


def _require_finite_above_zero(
    issues: list[ValidationIssue], field: str, value: float
) -> None:
    if not math.isfinite(value) or value <= 0:
        _add_issue(
            issues, "nonpositive_numeric_value", field, "Value must be finite and > 0."
        )


def _require_optional_timeout(
    issues: list[ValidationIssue], field: str, value: float | None
) -> None:
    """Validate an optional timeout where 0 means unlimited.

    Accepts None (not configured), 0 (unlimited), or positive finite values.
    Rejects booleans, negative, NaN, and infinity.
    """
    if value is not None:
        _require_finite_nonnegative(issues, field, value)


_VALID_RECOVERY_POLICIES = frozenset({"fail", "retry_with_larger_domain"})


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
