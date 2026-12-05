"""Application-side contract for building and checking residual problems."""

from typing import Protocol

from qreduce.domains import (
    DomainEvaluationMetric,
    FinalSolutionValidationResult,
    FixingManifest,
    LogicalVariableCounts,
    ReductionAdapter,
)
from qreduce.solving.residual import ClassicalSolveResult


class ExperimentAdapter(ReductionAdapter, Protocol):
    """Supply the additional application steps for end-to-end experiments."""

    def describe_logical_variables(self, problem: object) -> LogicalVariableCounts:
        """Count logical free variables in the problem, excluding fixings.

        Called by the kernel early in the pipeline to record the original
        problem size. Called again after restriction to record the residual
        size. The counts exclude variables already fixed by the adapter and
        auxiliary variables introduced by solvers.

        Args:
            problem: The domain problem (original or residual).

        Returns:
            Counts of binary, integer, and continuous free variables.

        Raises:
            Exception: Any exception produces adapter_failure; the kernel
                preserves prior results without adopting this phase's output.

        Note:
            The method does not require solving to compute counts. Implicit
            fixings deduced by solvers are not reflected here.
        """
        ...

    def evaluate_domain_metrics(
        self,
        problem: object,
        classical_result: ClassicalSolveResult,
        postcheck_result: FinalSolutionValidationResult,
    ) -> tuple[DomainEvaluationMetric, ...]:
        """Compute domain-specific quality metrics after post-check completion.

        Called when the post-check has been reached and returned a valid
        result, regardless of whether the post-check passed or failed.
        The adapter may return an empty tuple if no metrics are defined
        or if the metrics are not meaningful for a failed post-check.

        Each metric includes value, unit, comparison convention, and
        provenance for auditability.

        Args:
            problem: The original domain problem.
            classical_result: The result of the classical residual solve.
            postcheck_result: The validation result (may be passed or failed).

        Returns:
            A tuple of domain metrics, possibly empty. Each metric is
            independently serializable.

        Raises:
            Exception: Any exception produces adapter_failure; the solution
                is not adopted, but solve and fixing results are preserved.

        Note:
            This method is not called when the post-check was not reached
            (e.g., classical solve failed). In that case, the result field
            is None.
        """
        ...

    def restrict_problem(
        self,
        problem: object,
        retained_item_ids: tuple[str, ...],
        fixing_manifest: FixingManifest,
    ) -> object:
        """Create the residual problem by applying fixings.

        Called after building the fixing manifest. The adapter produces a
        new problem instance with the excluded variables fixed according
        to the manifest. The residual problem is then solved by the
        classical backend.

        The original problem must remain unmodified.

        Args:
            problem: The original domain problem (unmodified).
            retained_item_ids: Items to keep free.
            fixing_manifest: Explicit fixings for excluded items.

        Returns:
            A new residual problem instance suitable for classical solving.
            The return type is domain-specific and opaque to the kernel.

        Raises:
            Exception: Any exception produces adapter_failure.

        Note:
            The residual problem may have a different structure than the
            original (fewer variables, simplified constraints). The adapter
            must ensure the classical backend can solve it.
        """
        ...

    def validate_final_solution(
        self,
        original_problem: object,
        solution: object,
        fixing_manifest: FixingManifest,
        tolerances: object,
        solver_objective_value: float | None = None,
    ) -> FinalSolutionValidationResult:
        """Validate the residual solution against the original problem.

        Called after classical solve succeeds. The adapter performs an
        independent post-check: verifying fixed variable compliance,
        original constraint satisfaction, integrality, and optionally
        objective consistency.

        Args:
            original_problem: The unmodified domain problem.
            solution: The solution returned by the classical solver.
            fixing_manifest: The fixings applied during restriction.
            tolerances: Domain-specific numerical tolerances.
            solver_objective_value: The objective reported by the solver,
                if available. None if the solver did not report one.

        Returns:
            A validation result with compliance flags, recomputed objective,
            failure reasons if any, and tolerances used.

        Raises:
            Exception: Any exception produces adapter_failure; the solution
                is not adopted, but solve and fixing results are preserved.

        Note:
            A failed post-check does not invalidate the experiment: the
            failure is recorded and the run is published as analyzable.
            The adapter should not raise for validation failures; it should
            return a result with postcheck_feasible=False and reasons.
        """
        ...
