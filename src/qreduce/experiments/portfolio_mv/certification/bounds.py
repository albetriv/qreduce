"""Generate and replay rational lower bounds for the original Portfolio MV model."""

from dataclasses import dataclass
from fractions import Fraction
from math import isqrt
from time import perf_counter

import numpy as np

from ..models import PortfolioProblem


def check_time(deadline: float | None) -> None:
    """Use a shared absolute monotonic deadline for all stages."""
    if deadline is not None and perf_counter() >= deadline:
        raise TimeoutError("Numerical experiment deadline exceeded")


@dataclass(frozen=True, slots=True)
class GramWitness:
    """Represent an approximate square root as an integer matrix / scale."""

    rows: tuple[tuple[int, ...], ...]
    scale: int


@dataclass(frozen=True, slots=True)
class AffineBound:
    """Minorize the original objective on the entire nonnegative unit simplex."""

    intercept: Fraction
    gradient: tuple[Fraction, ...]


def factor(problem: PortfolioProblem) -> GramWitness:
    """Propose a factor; correctness never depends on floating-point Cholesky."""
    matrix = np.asarray(problem.covariance, dtype=float)
    try:
        root = np.linalg.cholesky(matrix)
    except np.linalg.LinAlgError:
        # Also works for singular and slightly indefinite inputs.
        eig, vectors = np.linalg.eigh(matrix)
        root = vectors * np.sqrt(np.maximum(eig, 0))
    peak = float(np.max(np.abs(root)))
    if not np.isfinite(peak) or peak == 0:
        raise ValueError("Unsupported covariance scale")
    cap = isqrt((2**62 - 1) // len(matrix))
    scale = int(cap / peak)
    if scale < 1:
        raise ValueError("Unsupported covariance scale")
    rows = np.rint(root * scale).astype(np.int64).tolist()
    return GramWitness(tuple(map(tuple, rows)), scale)


def objective(problem: PortfolioProblem, x: tuple[Fraction, ...]) -> Fraction:
    """Evaluate the mathematical objective using the exact input coefficients."""
    active = [(i, w) for i, w in enumerate(x) if w]
    variance = sum(
        w * v * Fraction(problem.covariance[i][j]) for i, w in active for j, v in active
    )
    return Fraction(problem.risk_aversion) * variance - sum(
        w * Fraction(problem.expected_returns[problem.asset_ids[i]]) for i, w in active
    )


def minorant(
    problem: PortfolioProblem,
    witness: GramWitness,
    anchor: tuple[Fraction, ...],
    deadline: float | None = None,
) -> AffineBound:
    """Bound the factorization error entrywise and linearize only the Gram part.

    With G = F F^T and r = min_ij(Sigma - G)_ij, x^T(Sigma-G)x >= r
    because x_i*x_j are nonnegative and sum to one. The omitted quadratic
    term (x-anchor)^T G (x-anchor) is a sum of squares. No PSD tolerance.
    """
    check_time(deadline)
    n = len(problem.asset_ids)
    rows, scale = witness.rows, witness.scale
    cap = isqrt((2**62 - 1) // n)
    if type(scale) is not int or scale < 1 or len(rows) != n or len(anchor) != n:
        raise ValueError("Invalid Gram witness")
    if any(
        len(row) != n or any(type(v) is not int or abs(v) > cap for v in row)
        for row in rows
    ):
        raise ValueError("Invalid Gram matrix or unsafe integer product")
    # Every partial sum is bounded by n * cap**2 < 2**62, including on Windows.
    matrix = np.array(rows, dtype=np.int64)
    gram = matrix @ matrix.T
    check_time(deadline)
    denominator = scale * scale
    risk = Fraction(problem.risk_aversion)
    grad = []
    residual = None
    quadratic = Fraction(0)
    support = [(j, x) for j, x in enumerate(anchor) if x]
    for i, asset in enumerate(problem.asset_ids):
        check_time(deadline)
        row = problem.covariance[i]
        if any(row[j] != problem.covariance[j][i] for j in range(i)):
            raise ValueError("Asymmetric covariance is unsupported")
        entries = gram[i].tolist()
        error = min(
            Fraction(row[j]) - Fraction(entries[j], denominator) for j in range(i + 1)
        )
        residual = error if residual is None else min(error, residual)
        product = sum((entries[j] * x for j, x in support), Fraction()) / denominator
        quadratic += anchor[i] * product
        grad.append(2 * risk * product - Fraction(problem.expected_returns[asset]))
    return AffineBound(risk * (residual - quadratic), tuple(grad))


@dataclass(frozen=True, slots=True)
class Multipliers:
    """Store the dual price, cardinality cutoff and per-selection costs."""

    price: Fraction
    cutoff: Fraction
    costs: dict[str, Fraction]
    lower: Fraction


def multipliers(
    problem: PortfolioProblem,
    affine: AffineBound,
    deadline: float | None = None,
) -> Multipliers:
    """Reuse a single budget multiplier for all mandatory-selection branches.

    For any price p, g*x = p + sum_i (g_i-p)*x_i. With delta_i=1 each
    summand is bounded below by the cheaper endpoint of [l_i,u_i]; with
    delta_i=0 it vanishes. Minimize these contributions over the cardinality
    range. A forced selection outside the cheapest k replaces the kth item.
    """
    check_time(deadline)
    ids = problem.asset_ids
    grad = dict(zip(ids, affine.gradient, strict=True))
    capacity = Fraction(0)
    for asset in sorted(ids, key=grad.get):
        capacity += Fraction(problem.upper_bounds[asset])
        if capacity >= 1:
            price = grad[asset]
            break
    else:
        raise ValueError("No feasible exact budget")
    costs = {
        a: (g - price)
        * Fraction((problem.upper_bounds if g < price else problem.lower_bounds)[a])
        for a, g in grad.items()
    }
    ordered = sorted(ids, key=costs.get)
    k_min = problem.min_selected_assets or 0
    k_max = problem.max_selected_assets or len(ids)
    k = min(k_max, max(k_min, sum(v < 0 for v in costs.values())))
    lower = affine.intercept + price + sum(costs[a] for a in ordered[:k])
    # When another selection fits, the forced asset can also be added without
    # dropping anyone. In that case the replacement penalty uses max(0,c_k).
    cutoff = costs[ordered[k - 1]] if k else Fraction()
    if k < k_max:
        cutoff = max(Fraction(), cutoff)
    check_time(deadline)
    return Multipliers(price, cutoff, costs, lower)


def linear_bounds(
    problem: PortfolioProblem,
    affine: AffineBound,
    excluded: tuple[str, ...],
    deadline: float | None = None,
) -> tuple[Fraction, dict[str, Fraction]]:
    """Apply mandatory-selection bonuses to the common global lower bound."""
    dual = multipliers(problem, affine, deadline)
    return dual.lower, {
        a: dual.lower + max(Fraction(), dual.costs[a] - dual.cutoff) for a in excluded
    }
