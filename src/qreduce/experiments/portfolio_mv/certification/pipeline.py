"""Publish the one certification decision and its exact evidence atomically."""

import os
from dataclasses import replace
from pathlib import Path
from threading import TIMEOUT_MAX
from time import perf_counter

from qreduce.experiments.artifacts import CERTIFICATE_FILES

from ..adapter import MeanVariancePortfolioAdapter
from .application import apply_candidate
from .interact import LeanSession
from .publish import publish
from .quality import VerificationStatus as Status


class TimedAdapter(MeanVariancePortfolioAdapter):
    """Measure graph construction without changing the similarity policy."""

    graph_seconds = 0.0

    def build_conflict_graph(self, problem, state=None):
        """Time the same graph call used by the heuristic workflow."""
        start = perf_counter()
        try:
            return super().build_conflict_graph(problem, state)
        finally:
            self.graph_seconds += perf_counter() - start


def process_candidate(problem, adapter, request, candidate, started):
    """Use the original clock and never perform a second classical solve."""
    config = candidate.resolved_config
    budget = config.reduction.max_end_to_end_runtime_seconds
    deadline = started + min(budget or TIMEOUT_MAX, TIMEOUT_MAX)
    solver = candidate.classical_result
    reason = (
        solver.terminal_reason if solver else None
    ) or candidate.run_result.terminal_reason
    project = Path(
        os.environ.get("QREDUCE_LEAN_PROJECT")
        or Path(__file__).resolve().parents[5] / "lean"
    )
    with LeanSession(project) as session:
        outcome = apply_candidate(
            problem,
            adapter,
            candidate,
            config.classical_solve,
            request,
            session,
            deadline=deadline,
        )

    proof = outcome.assessment
    verification = proof.verification
    status, diagnostic = verification.status, verification.diagnostic
    result = publish(problem, candidate, outcome, diagnostic)
    if perf_counter() >= deadline:
        status, diagnostic = (
            Status.END_TO_END_TIMEOUT,
            "End-to-end deadline reached before publication",
        )
        result = publish(problem, candidate, None, diagnostic)

    valid = status in (Status.VERIFIED, Status.INSUFFICIENT_BOUND)
    witness = outcome.certified_solution if status == Status.VERIFIED else None
    evidence = (
        {CERTIFICATE_FILES[0]: verification.data}
        if valid and verification.data is not None
        else {}
    )

    def exact(value):
        return str(value) if valid and value is not None else None

    elapsed = perf_counter() - started
    report = {
        "adopted": witness is not None,
        "verification_status": status.value,
        "diagnostic": diagnostic,
        "max_absolute_loss": request.max_absolute_loss,
        "time_limit_seconds": request.time_limit_seconds,
        "upper_bound": exact(verification.upper_bound),
        "lower_bound": exact(verification.lower_bound),
        "gap": exact(verification.gap),
        "certificate_reference": verification.certificate_reference if evidence else None,
        "certificate_bytes": len(verification.data) if evidence else 0,
        "verifier_version": verification.version,
        "verifier_sha256": session.binary_sha256,
        "startup_seconds": session.startup_seconds,
        "solver_terminal_reason": reason.value if reason is not None else None,
        "solver_time_limited": solver.is_time_limited if solver else None,
        "solver_seconds": solver.runtime_seconds if solver else None,
        "graph_seconds": adapter.graph_seconds,
        "mwis_seconds": candidate.metrics.get("mis_runtime_seconds"),
        "generation_seconds": proof.generation_seconds,
        "verification_seconds": verification.seconds,
        "total_seconds": elapsed,
    }
    if witness is not None:
        report["witness"] = {
            "asset_ids": problem.asset_ids,
            "x": tuple(map(str, witness.x)),
            "delta": witness.delta,
        }
    metrics = dict(
        result.metrics, certification=report, end_to_end_runtime_seconds=elapsed
    )
    return replace(result, metrics=metrics), evidence
