"""Sparse heuristic graph: overlap is redundancy, not MILP incompatibility."""

from collections import Counter
from dataclasses import dataclass
from itertools import combinations

from qreduce.mwis import ReductionGraph

from .formulation import audit_id
from .models import InternalAuditProblem


@dataclass(frozen=True, slots=True)
class InternalAuditGraphPolicy:
    """Score scarce coverage discounted by cost; link similar interventions."""

    overlap_threshold: float = 0.5
    policy_version: str = "1"

    def __post_init__(self):
        if not 0 < self.overlap_threshold <= 1:
            raise ValueError("--overlap-threshold must be in (0, 1].")

    def build(self, problem: InternalAuditProblem, available: tuple[int, ...]) -> ReductionGraph:
        """Count intersections only for pairs found together in a sparse row."""
        active = set(available)
        sizes = dict.fromkeys(available, 0)
        scores = dict.fromkeys(available, 0.0)
        intersections = Counter()
        for covering in problem.coverage:
            row = sorted(i for i in covering if i in active)
            for i in row:
                sizes[i] += 1
                scores[i] += 1 / len(row)
            intersections.update(combinations(row, 2))
        discounted = {i: scores[i] / (1 + problem.costs[i]) for i in available}
        scale = max(discounted.values(), default=0) or 1
        weights = {audit_id(i): 0.01 + 0.99 * discounted[i] / scale for i in available}
        edges = tuple((audit_id(i), audit_id(j)) for (i, j), common in sorted(intersections.items())
                      if common / (sizes[i] + sizes[j] - common) >= self.overlap_threshold)
        return ReductionGraph(tuple(weights), weights, edges,
                              dict.fromkeys(edges, "heuristic Jaccard overlap"),
                              "internal-audit-redundancy", self.policy_version)