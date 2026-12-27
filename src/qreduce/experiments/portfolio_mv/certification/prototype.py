"""Run the numerical Portfolio MV experiment without issuing formal guarantees."""

from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction

import numpy as np

from qreduce.domains import FixingManifest
from qreduce.models import ClassicalSolveOptions

from ..models import PortfolioProblem
from .bounds import GramWitness, check_time, factor, linear_bounds, minorant, objective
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
    fixed_domain: bool = False
    allow_reinsertion: bool = True


@dataclass(frozen=True, slots=True)
class Estimate:
    """Report experimental bounds, never a certified domain or solver status."""

    evidence: Evidence
    upper: Fraction
    lower: Fraction
    conditional: tuple[tuple[str, Fraction], ...]
    retained: tuple[str, ...]
    direct: bool
    domain_loss_bound: Fraction
    solution_loss_bound: Fraction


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
    lower, _ = linear_bounds(p, affine, (), deadline)
    if lower > upper:
        raise ValueError("Inconsistent global lower bound")
    gap = upper - lower
    direct = gap <= epsilon
    branches = {}
    retained = manifest.retained_item_ids
    domain_loss = gap if manifest.excluded_item_ids else Fraction()
    if not direct and not evidence.fixed_domain:
        _, branches = linear_bounds(p, affine, manifest.excluded_item_ids, deadline)
        # With fail, prove the original proposal, even if its bound is weaker.
        kept_out = {
            a
            for a in manifest.excluded_item_ids
            if not evidence.allow_reinsertion or branches[a] >= upper - epsilon
        }
        retained = tuple(a for a in p.asset_ids if a not in kept_out)
        # A shared reference suffices for the union of excluded branches.
        domain_loss = max(
            Fraction(), upper - min((branches[a] for a in kept_out), default=upper)
        )
    check_time(deadline)
    return Estimate(
        evidence,
        upper,
        lower,
        tuple(branches.items()),
        retained,
        direct,
        domain_loss,
        gap,
    )


def evaluate(
    problem: PortfolioProblem,
    manifest: FixingManifest,
    variable_values: Mapping[str, float],
    options: ClassicalSolveOptions,
    epsilon: Fraction,
    *,
    deadline: float | None = None,
    fixed_domain: bool = False,
    allow_reinsertion: bool = True,
) -> Estimate:
    """Screen a candidate or use only the global gap on an already solved domain."""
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
            fixed_domain,
            allow_reinsertion,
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
        raise ValueError("Inconsistent experimental bounds or domain")
