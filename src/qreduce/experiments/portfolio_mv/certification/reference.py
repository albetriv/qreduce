"""Reconstruct an exact feasible witness from a post-checked numerical solution."""

from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction

from qreduce.domains import FixingManifest
from qreduce.models import ClassicalSolveOptions

from ..models import PortfolioProblem, PortfolioVariableMapping
from ..postcheck import validate_portfolio_solution


@dataclass(frozen=True, slots=True)
class Reference:
    """Store weights and selections separately, in original asset order."""

    x: tuple[Fraction, ...]
    delta: tuple[int, ...]


def check_manifest(problem: PortfolioProblem, manifest: FixingManifest) -> None:
    """Accept only complete exclusion pairs, with no other restrictions."""
    if set(manifest.retained_item_ids) | set(manifest.excluded_item_ids) != set(
        problem.asset_ids
    ):
        raise ValueError("Manifest does not partition the original assets")
    mapping = PortfolioVariableMapping.for_problem(problem)
    for entry in manifest.entries:
        if entry.variable_values != {
            mapping.x_variable_by_asset[entry.item_id]: 0,
            mapping.delta_variable_by_asset[entry.item_id]: 0,
        }:
            raise ValueError("Manifest contains unsupported fixings")


def check_reference(
    problem: PortfolioProblem, manifest: FixingManifest, ref: Reference
) -> None:
    """Recheck every original constraint and fixing without solver tolerances."""
    check_manifest(problem, manifest)
    excluded = set(manifest.excluded_item_ids)
    for a, x, delta in zip(problem.asset_ids, ref.x, ref.delta, strict=True):
        if type(delta) is not int or delta not in (0, 1) or not isinstance(x, Fraction):
            raise ValueError("Invalid exact witness")
        if a in excluded and (delta or x):
            raise ValueError("Reference violates exclusion")
        if (
            not Fraction(problem.lower_bounds[a]) * delta
            <= x
            <= Fraction(problem.upper_bounds[a]) * delta
        ):
            raise ValueError("Reference violates linking bounds")
    if sum(ref.x) != 1:
        raise ValueError("Invalid exact budget")
    if (
        not (problem.min_selected_assets or 0)
        <= sum(ref.delta)
        <= (problem.max_selected_assets or len(ref.x))
    ):
        raise ValueError("Invalid exact cardinality")


def reconstruct(
    problem: PortfolioProblem,
    manifest: FixingManifest,
    values: Mapping[str, float],
    options: ClassicalSolveOptions,
) -> Reference:
    """Clamp tiny numerical violations and distribute slack on the same support."""
    check_manifest(problem, manifest)
    if not validate_portfolio_solution(
        problem, values, manifest, options
    ).postcheck_feasible:
        raise ValueError("Reference failed numerical post-check")
    mapping = PortfolioVariableMapping.for_problem(problem)
    delta = tuple(
        round(values[mapping.delta_variable_by_asset[a]]) for a in problem.asset_ids
    )
    lower = []
    upper = []
    weights = []
    for a, selected in zip(problem.asset_ids, delta, strict=True):
        lower.append(Fraction(problem.lower_bounds[a]) * selected)
        upper.append(Fraction(problem.upper_bounds[a]) * selected)
        value = Fraction(values[mapping.x_variable_by_asset[a]])
        weights.append(min(upper[-1], max(lower[-1], value)))
    slack = 1 - sum(weights)
    for i, weight in enumerate(weights):
        if not slack:
            break
        change = min(upper[i] - weight, max(lower[i] - weight, slack))
        weights[i] += change
        slack -= change
    ref = Reference(tuple(weights), delta)
    check_reference(problem, manifest, ref)
    return ref
