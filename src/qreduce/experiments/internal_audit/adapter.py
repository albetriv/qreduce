"""Shared pipeline adapter for the internal-audit set-covering experiment."""

from time import perf_counter

from qreduce.domains.contracts import (
    DomainEvaluationMetric,
    DomainValidationResult,
    FinalSolutionValidationResult,
    FixingEntry,
    FixingManifest,
    LogicalVariableCounts,
)

from .formulation import FORMULATION, InternalAuditResidualProblem, audit_id
from .graph_policy import InternalAuditGraphPolicy
from .postcheck import uncovered_areas, validate_solution


def _active(problem):
    original = getattr(problem, "original_problem", problem)
    excluded = set(getattr(problem, "excluded_audits", ()))
    return original, {audit_id(i): i for i in range(len(original.costs)) if i not in excluded}


def _validate_manifest(manifest, active, retained):
    if set(retained) != set(manifest.retained_item_ids) or not set(retained) <= active.keys():
        raise ValueError("Invalid retained interventions in fixing manifest.")
    excluded = active.keys() - set(retained)
    if set(manifest.excluded_item_ids) != excluded or {entry.item_id for entry in manifest.entries} != excluded:
        raise ValueError("Manifest exclusions do not match the candidate domain.")
    if any(entry.variable_values != {entry.item_id: 0.0} for entry in manifest.entries):
        raise ValueError("Each excluded intervention must be fixed to zero, with no other fixings.")


class InternalAuditAdapter:
    """Reduce only interventions that are not required for feasibility."""

    def __init__(self, policy=None, *, protect_all=False, timing_metadata=None):
        """Set the graph policy, optional protection override and timing sink."""
        self.policy = policy or InternalAuditGraphPolicy()
        self.protect_all = protect_all
        self.timing_metadata = timing_metadata
        self.graph_build_seconds = 0.0

    def describe_input(self, problem):
        """Return deterministic input data for the shared artifact runner."""
        return problem

    def identify_reducible_items(self, problem):
        """Return interventions not excluded in previous rounds."""
        return list(_active(problem)[1])

    def describe_logical_variables(self, problem):
        """Count the free binaries in the current problem."""
        return LogicalVariableCounts(len(self.identify_reducible_items(problem)), 0, 0)

    def build_conflict_graph(self, problem, state=None):
        """Build and time the heuristic graph of the current round."""
        original, active = _active(problem)
        start = perf_counter()
        try:
            return self.policy.build(original, tuple(active.values()))
        finally:
            self.graph_build_seconds += perf_counter() - start
            if self.timing_metadata is not None:
                self.timing_metadata["graph_build_seconds"] = self.graph_build_seconds

    def declare_protected_items(self, problem):
        """Protect unique remaining coverers, not just unique original coverers."""
        original, active = _active(problem)
        if self.protect_all:
            return tuple(active)
        available = set(active.values())
        mandatory = set()
        for row in original.coverage:
            covering = available.intersection(row)
            if len(covering) == 1:
                mandatory.update(covering)
        return tuple(sorted(audit_id(i) for i in mandatory))

    def validate_candidate_domain(self, problem, retained_item_ids):
        """Report uncovered area IDs before producing any fixings."""
        original, active = _active(problem)
        retained = set(retained_item_ids)
        if len(retained) != len(retained_item_ids) or not retained <= active.keys():
            return DomainValidationResult(False, None, ("invalid_retained_items",))
        missing = uncovered_areas(original, {active[item] for item in retained})
        return DomainValidationResult(not missing, None, tuple(f"uncovered:{area}" for area in missing))

    def build_fixing_manifest(self, problem, retained_item_ids):
        """Fix only interventions outside an admissible candidate domain."""
        validation = self.validate_candidate_domain(problem, retained_item_ids)
        if not validation.is_valid:
            raise ValueError("; ".join(validation.failure_reasons))
        retained = set(retained_item_ids)
        excluded = tuple(item for item in self.identify_reducible_items(problem) if item not in retained)
        entries = tuple(FixingEntry(item, {item: 0.0}, "mis_heuristic_exclusion") for item in excluded)
        return FixingManifest(tuple(retained_item_ids), excluded, entries, "heuristic_candidate_domain",
                              {"optimality_preservation_claim": "none"}, policy_version=self.policy.policy_version)

    def restrict_problem(self, problem, retained_item_ids, fixing_manifest):
        """Carry forward earlier exclusions without changing costs or coverage."""
        validation = self.validate_candidate_domain(problem, retained_item_ids)
        if not validation.is_valid:
            raise ValueError("; ".join(validation.failure_reasons))
        original, active = _active(problem)
        _validate_manifest(fixing_manifest, active, retained_item_ids)
        excluded = set(getattr(problem, "excluded_audits", ()))
        excluded.update(active[item] for item in fixing_manifest.excluded_item_ids)
        return InternalAuditResidualProblem(original, tuple(sorted(excluded)))

    def validate_final_solution(self, original_problem, solution, fixing_manifest, tolerances,
                                solver_objective_value=None):
        """Verify the complete reconstructed solution against the original MILP."""
        _, active = _active(original_problem)
        try:
            _validate_manifest(fixing_manifest, active, fixing_manifest.retained_item_ids)
        except ValueError as error:
            return FinalSolutionValidationResult(False, False, False, False, None, None,
                                                 (f"invalid_manifest:{error}",))
        excluded = tuple(active[item] for item in fixing_manifest.excluded_item_ids)
        return validate_solution(original_problem, solution, excluded, tolerances, solver_objective_value)

    def evaluate_domain_metrics(self, problem, classical_result, postcheck_result):
        """Record intervention count and area coverage only for a valid plan."""
        if not postcheck_result.postcheck_feasible:
            return ()
        selected = sum(classical_result.variable_values[audit_id(i)] > 0.5 for i in range(len(problem.costs)))
        return tuple(DomainEvaluationMetric(key, value, "count", "descriptive", FORMULATION)
                     for key, value in (("selected_audits", selected), ("covered_areas", len(problem.coverage))))