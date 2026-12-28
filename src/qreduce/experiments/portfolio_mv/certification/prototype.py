"""Run the numerical Portfolio MV experiment without issuing formal guarantees."""

from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction

import numpy as np

from qreduce.domains import FixingManifest
from qreduce.models import ClassicalSolveOptions

from ..models import PortfolioProblem
from .bounds import GramWitness, check_time, factor, minorant, multipliers, objective
from .reference import Reference, check_reference, reconstruct


class ReferenceUnavailable(ValueError):
    """The numerical incumbent could not provide an exact witness."""


@dataclass(frozen=True, slots=True)
class Evidence:
    """Keep the inputs necessary to replay a numerical experiment in memory."""

    problem: PortfolioProblem
    manifest: FixingManifest
    reference: Reference
    factorization: GramWitness
    anchor: tuple[Fraction, ...]
    epsilon: Fraction


@dataclass(frozen=True, slots=True)
class Estimate:
    """Report experimental bounds, never a certified domain or solver status."""

    evidence: Evidence
    upper: Fraction
    lower: Fraction


def _anchor(problem, reference, deadline):
    # Frank-Wolfe on the original capped simplex, dropping selection constraints.
    # This point need not be optimal or feasible for the MIQP. Only its exact
    # rational image is used to form a tangent, never a numerical dual value.
    ids = problem.asset_ids
    q = problem.risk_aversion * np.asarray(problem.covariance, dtype=float)
    mu = np.array([problem.expected_returns[a] for a in ids])
    upper = np.array([problem.upper_bounds[a] for a in ids])
    x = np.asarray(reference.x, dtype=float)
    for _ in range(64):
        check_time(deadline)
        gradient = 2 * (q @ x) - mu
        order = np.argsort(gradient)
        vertex = np.zeros_like(x)
        vertex[order] = np.diff(np.minimum(1, np.cumsum(upper[order])), prepend=0)
        direction = vertex - x
        gap = -gradient @ direction
        if gap <= 1e-14:
            break
        curvature = 2 * direction @ q @ direction
        x += (gap / curvature if curvature > gap else 1) * direction
    if not np.isfinite(x).all():
        raise ValueError("Invalid relaxation point")
    return tuple(map(Fraction, x.tolist()))


def _assess(evidence: Evidence, deadline: float | None) -> Estimate:
    p, manifest, ref = evidence.problem, evidence.manifest, evidence.reference
    epsilon = evidence.epsilon
    if not isinstance(epsilon, Fraction) or epsilon < 0:
        raise ValueError("Expected an exact nonnegative absolute loss")
    if any(not isinstance(x, Fraction) for x in evidence.anchor):
        raise ValueError("Invalid relaxation point")
    check_reference(p, manifest, ref)
    upper = objective(p, ref.x)
    affine = minorant(p, evidence.factorization, evidence.anchor, deadline)
    lower = multipliers(p, affine, deadline).lower
    if lower > upper:
        raise ValueError("Inconsistent global lower bound")
    check_time(deadline)
    return Estimate(evidence, upper, lower)


def evaluate(
    problem: PortfolioProblem,
    manifest: FixingManifest,
    variable_values: Mapping[str, float],
    options: ClassicalSolveOptions,
    epsilon: Fraction,
    *,
    deadline: float | None = None,
) -> Estimate:
    """Reconstruct the incumbent and generate evidence for one global bound."""
    check_time(deadline)
    try:
        ref = reconstruct(problem, manifest, variable_values, options)
    except ValueError as error:
        raise ReferenceUnavailable(str(error)) from error
    anchor = _anchor(problem, ref, deadline)
    return _assess(
        Evidence(
            problem,
            manifest,
            ref,
            factor(problem),
            anchor,
            epsilon,
        ),
        deadline,
    )


def replay(
    problem: PortfolioProblem,
    manifest: FixingManifest,
    reference: Reference,
    epsilon: Fraction,
    result: Estimate,
    *,
    deadline: float | None = None,
) -> None:
    """Reject substituted inputs or claims, without calling the heuristic or solver."""
    check_time(deadline)
    e = result.evidence
    if (problem, manifest, reference, epsilon) != (
        e.problem,
        e.manifest,
        e.reference,
        e.epsilon,
    ):
        raise ValueError(
            "Evidence does not match the requested instance, manifest, witness or budget"
        )
    if _assess(e, deadline) != result:
        raise ValueError("Inconsistent experimental bounds")
