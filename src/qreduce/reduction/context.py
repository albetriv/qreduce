"""Shared validation and provenance helpers for reduction."""

from dataclasses import dataclass, field
from time import perf_counter

from qreduce.artifacts.metadata import redact_metadata, sha256_hex, to_primitive
from qreduce.domains import ReductionAdapter
from qreduce.models import ClassicalSolveOptions
from qreduce.solving.residual.registry import ClassicalSolverRegistry


@dataclass(slots=True)
class GraphBuildContext:
    """Optional per-round resources for graph policies that require a solve."""

    classical_options: ClassicalSolveOptions
    run_id: str
    round_index: int
    deadline: float | None = None
    registry: ClassicalSolverRegistry | None = None
    metrics: dict[str, object] = field(default_factory=dict)

    def remaining_seconds(self) -> float:
        """Return time left, with zero used for an unbounded deadline."""
        return 0.0 if self.deadline is None else self.deadline - perf_counter()


def compute_input_hash(adapter: ReductionAdapter, problem: object) -> str | None:
    """Hash the optional redacted input description; unavailable input has no hash."""
    describe = getattr(adapter, "describe_input", None)
    if callable(describe):
        try:
            return sha256_hex(redact_metadata(to_primitive(describe(problem))))
        except Exception:  # noqa: BLE001, S110 - Input identity is optional.
            pass
    return None
