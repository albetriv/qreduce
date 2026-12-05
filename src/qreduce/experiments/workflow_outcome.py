"""Serializable workflow outcomes independent of adapter and backend objects."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from qreduce.status import (
    AdoptionStatus,
    ClassicalSolverStatus,
    PipelineStage,
    PostcheckStatus,
    RunStatus,
    TerminalReason,
)


@dataclass(frozen=True, slots=True)
class RoundResult:
    """Serializable partial result for one reduction round."""

    round_index: int
    stage: PipelineStage
    terminal_reason: TerminalReason | None = None
    runtime_seconds: float | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Freeze metadata captured at the end of a reduction round."""
        object.__setattr__(self, "metadata", MappingProxyType(dict(self.metadata)))

    def to_dict(self) -> dict[str, object]:
        """Return primitive metadata suitable for a future round artifact."""
        from qreduce.artifacts.metadata import to_primitive

        return to_primitive(self)


@dataclass(frozen=True, slots=True)
class RunResult:
    """Terminal, serializable run outcome without adapter/runtime objects."""

    run_id: str
    run_status: RunStatus
    stage: PipelineStage
    terminal_reason: TerminalReason | None
    classical_solver_status: ClassicalSolverStatus
    postcheck_status: PostcheckStatus
    adoption_status: AdoptionStatus
    round_results: tuple[RoundResult, ...] = ()
    diagnostic_message: str | None = None
    config_hash: str | None = None
    input_hash: str | None = None
    policy_hash: str | None = None

    def __post_init__(self) -> None:
        """Reject terminal states that would make adoption ambiguous."""
        if self.run_status is RunStatus.SUCCESS:
            if self.adoption_status is not AdoptionStatus.ADOPTED:
                raise ValueError("A successful run must have an adopted solution.")
            if self.postcheck_status is not PostcheckStatus.PASSED:
                raise ValueError("A successful run must have a passed post-check.")
            if (
                self.classical_solver_status
                is ClassicalSolverStatus.TIME_LIMIT_WITH_FEASIBLE_INCUMBENT
            ):
                raise ValueError(
                    "A time-limited incumbent can only produce partial_success."
                )
        if self.run_status is RunStatus.FAILED and self.adoption_status is AdoptionStatus.ADOPTED:
            raise ValueError("A failed run cannot adopt a solution.")
        if (
            self.postcheck_status is PostcheckStatus.FAILED
            and self.adoption_status is AdoptionStatus.ADOPTED
        ):
            raise ValueError("A post-check failure cannot be adopted.")

    def to_dict(self) -> dict[str, object]:
        """Return a serialization-ready terminal result."""
        from qreduce.artifacts.metadata import to_primitive

        return to_primitive(self)
