"""Immutable, provider-neutral domain contracts for QReduce runs."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from qreduce.status import PolicySelectionStatus, PostcheckMode


@dataclass(frozen=True, slots=True)
class ReductionPolicy:
    """Select the source candidates and bound the proposed domain."""

    candidate_domain_min_items: int
    candidate_domain_max_items: int
    num_source_mis_candidates: int


@dataclass(frozen=True, slots=True)
class LambdaEdgePolicy:
    """Serializable provenance for the selected MWIS edge-penalty policy."""

    policy_id: str
    policy_version: str
    effective_lambda_edge: float | None
    formula_description: str | None = None
    weight_normalization: str | None = None
    noncertifying_behavior: str | None = None
    proof_condition_satisfied: bool | None = None


@dataclass(frozen=True, slots=True)
class MISExecutionOptions:
    """Provider-neutral MIS execution options and declared conditional parameters."""

    random_seed: int | None
    repair_enabled: bool
    repair_max_iterations: int
    minimum_candidate_jaccard_distance: float
    exact_solver_max_variables: int
    execution_time_limit_seconds: float | None = None
    compilation_time_limit_seconds: float | None = None
    provider_parameters: Mapping[str, object] = field(default_factory=dict)
    compilation_parameters: Mapping[str, object] = field(default_factory=dict)
    requested_device_id: str | None = None
    completion_enabled: bool = False
    completion_policy_id: str = "disabled"

    def __post_init__(self) -> None:
        """Freeze provider and compilation parameters so the resolved request cannot be mutated."""
        object.__setattr__(
            self,
            "provider_parameters",
            MappingProxyType(dict(self.provider_parameters)),
        )
        object.__setattr__(
            self,
            "compilation_parameters",
            MappingProxyType(dict(self.compilation_parameters)),
        )


@dataclass(frozen=True, slots=True)
class ClassicalSolveOptions:
    """Resolved controls for the residual classical solve and its post-check.

    Attributes:
        time_limit_seconds: Maximum time for each invocation of the classical
            solver. A value of 0 means no per-solve time limit is enforced;
            the solver runs until completion or until the end-to-end time limit
            (if configured) is exhausted. Default is 60 seconds when not
            explicitly configured. The limit restarts for each solve; it is
            not cumulative across rounds or recovery attempts.
    """

    classical_solver_id: str
    time_limit_seconds: float
    mip_gap_tolerance: float | None
    threads: int | None
    model_export_enabled: bool
    primal_feasibility_tolerance: float
    integrality_tolerance: float
    objective_recomputation_absolute_tolerance: float
    objective_recomputation_relative_tolerance: float
    postcheck_mode: PostcheckMode
    random_seed: int | None = None
    model_export_path: str | None = None


@dataclass(frozen=True, slots=True)
class RunIdentity:
    """Immutable caller-supplied identity for one in-memory QReduce run."""

    run_id: str


@dataclass(frozen=True, slots=True)
class PolicyProvenance:
    """Opaque caller-provided policy provenance retained without reinterpretation."""

    policy_id: str | None = None
    policy_version: str | None = None
    policy_hash: str | None = None
    policy_source: str | None = None
    policy_selection_status: PolicySelectionStatus | None = None
    external_policy_selection_reference: str | None = None
    external_evaluation_reference: str | None = None
    declared_instance_class: str | None = None
    declared_validity_scope: str | None = None


@dataclass(frozen=True, slots=True)
class ReductionConfig:
    """Immutable request for one round of MWIS reduction."""

    schema_version: str
    reduction: ReductionPolicy
    lambda_edge: float | None
    lambda_edge_policy: LambdaEdgePolicy | None
    allow_noncertifying_penalty: bool
    mis_solver_id: str | None
    mis_execution: MISExecutionOptions | None
    run_identity: RunIdentity
    policy_provenance: PolicyProvenance = field(default_factory=PolicyProvenance)

    round_index: int = 0
    max_reduction_runtime_seconds: float = 0.0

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
