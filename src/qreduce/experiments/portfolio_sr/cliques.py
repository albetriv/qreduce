"""Pure complete-linkage partition for the substitution-cliques policy."""

import math
from collections.abc import Mapping, Sequence
from itertools import combinations

from .models import SharpeGraphPolicy, SharpePortfolioProblem


def partition_substitution_cliques(
    problem: SharpePortfolioProblem, tickers: Sequence[str], x_ref: Mapping[str, float],
    policy: SharpeGraphPolicy,
) -> tuple[tuple[tuple[str, ...], ...], dict[tuple[str, str], str]]:
    """Return the disjoint clique partition and explanations for its internal edges."""
    distance_limit, size_limit = policy.clique_max_distance, policy.clique_max_size
    if distance_limit is None or size_limit is None:
        raise ValueError("Substitution clique parameters are required.")
    if any(t not in x_ref or not math.isfinite(x_ref[t]) or x_ref[t] < 0 for t in tickers):
        raise ValueError("Reference weights must be finite and nonnegative for all available tickers.")

    tickers = sorted(tickers)
    indices = {t: i for i, t in enumerate(problem.tickers)}
    mu = problem.mean_returns
    sigma = problem.covariance
    sectors = problem.sectors
    limits = problem.sector_constraints
    constrained = {s for s in limits.sectors if limits.sector_min[s] > 0 or limits.sector_max[s] < 1} if limits else set()
    a = {t: _ratio(sigma[indices[t]][indices[t]], mu[t] * mu[t]) for t in tickers}
    admissible: dict[tuple[str, str], str] = {}
    pairs: list[tuple[float, str, str]] = []
    for i, j in combinations(tickers, 2):
        si, sj = sectors[i], sectors[j]
        if si != sj and (si in constrained or sj in constrained):
            continue
        denominator = a[i] + a[j]
        b = _ratio(sigma[indices[i]][indices[j]], mu[i] * mu[j])
        numerator = denominator - 2 * b
        if not (math.isfinite(denominator) and denominator > 0 and math.isfinite(numerator)):
            continue
        if numerator < -1e-12 * denominator:
            continue
        distance = max(numerator, 0) / denominator
        if not math.isfinite(distance) or distance > distance_limit:
            continue
        absorb_i = x_ref[i] + x_ref[j] * (mu[j] / mu[i])
        absorb_j = x_ref[j] + x_ref[i] * (mu[i] / mu[j])
        ui, uj = problem.upper_bounds[i], problem.upper_bounds[j]
        if not (absorb_i <= ui + 1e-7 and absorb_j <= uj + 1e-7):
            continue
        pairs.append((distance, i, j))
        admissible[i, j] = (
            f"mode=substitution_cliques; distance={distance:.12g}; threshold={distance_limit:.12g}; "
            f"sector_i={si}; sector_j={sj}; absorb_i={absorb_i:.12g}/{ui:.12g}; "
            f"absorb_j={absorb_j:.12g}/{uj:.12g}"
        )

    groups = {t: (t,) for t in tickers}
    owner = {t: t for t in tickers}
    for _, i, j in sorted(pairs):
        left, right = owner[i], owner[j]
        if left == right or len(groups[left]) + len(groups[right]) > size_limit:
            continue
        if not all((min(a, b), max(a, b)) in admissible for a in groups[left] for b in groups[right]):
            continue
        joined = tuple(sorted(groups.pop(left) + groups.pop(right)))
        root = joined[0]
        groups[root] = joined
        owner.update((t, root) for t in joined)

    partition = tuple(sorted(groups.values()))
    return partition, {pair: admissible[pair] for group in partition for pair in combinations(group, 2)}


def _ratio(numerator: float, denominator: float) -> float:
    return numerator / denominator if math.isfinite(denominator) and denominator > 0 else math.nan