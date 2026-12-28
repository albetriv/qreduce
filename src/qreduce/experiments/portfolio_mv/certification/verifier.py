"""Bind a single MV instance to a local, separately built Lean checker."""

import json
from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
from re import fullmatch
from time import perf_counter

from qreduce.domains import FixingManifest

from ..models import PortfolioProblem
from .bounds import check_time, minorant, multipliers
from .interact import VERSION, LeanSession
from .prototype import Estimate
from .quality import QualityRequest, VerificationStatus
from .reference import Reference, check_manifest, check_reference


def _r(value):
    if type(value) in (float, int, Fraction):
        numerator, denominator = value.as_integer_ratio()
    else:
        numerator, denominator = Fraction(value).as_integer_ratio()
    return f"{numerator}/{denominator}"


def _vector(values):
    return [_r(value) for value in values]


def payload(
    problem: PortfolioProblem,
    manifest: FixingManifest,
    reference: Reference,
    result: Estimate,
    request: QualityRequest,
    *,
    deadline: float | None = None,
) -> bytes:
    """Encode original binary coefficients as rationals, never rounded text.

    The caller supplies the actual final manifest, not just the generator's
    proposed domain. The only supported restrictions are paired zero fixings.
    """
    check_time(deadline)
    e = result.evidence
    if (
        request.allowed_absolute_loss != e.epsilon
        or problem != e.problem
        or manifest != e.manifest
        or reference != e.reference
    ):
        raise ValueError("Substituted instance, manifest, budget or reference")
    check_reference(problem, manifest, reference)
    check_manifest(problem, manifest)
    ids = problem.asset_ids
    indices = range(len(ids))
    affine = minorant(problem, e.factorization, e.anchor, deadline)
    dual = multipliers(problem, affine, deadline)
    # Subtract F^T * anchor from every row. On the simplex this represents
    # (x-anchor)^T F F^T (x-anchor) as a Gram form in x alone.
    rows = e.factorization.rows
    support = [(w, row) for w, row in zip(e.anchor, rows, strict=True) if w]
    center = [sum((w * row[j] for w, row in support), Fraction()) for j in indices]
    zeros = [_r(-c / e.factorization.scale) for c in center]
    factor = []
    covariance = []
    for row, cov in zip(rows, problem.covariance, strict=True):
        check_time(deadline)
        covariance.append(_vector(cov))
        factor.append(
            [
                _r((row[j] - center[j]) / e.factorization.scale) if row[j] else zeros[j]
                for j in indices
            ]
        )
    adjusted = [dual.costs[a] - dual.cutoff for a in ids]
    blocked = set(manifest.excluded_item_ids)
    body = {
        "model": "portfolio-mv/1:minimize:original",
        "assets": ids,
        "covariance": covariance,
        "mu": _vector(problem.expected_returns[a] for a in ids),
        "risk": _r(problem.risk_aversion),
        "kmin": _r(problem.min_selected_assets or 0),
        "kmax": _r(
            len(ids)
            if problem.max_selected_assets is None
            else problem.max_selected_assets
        ),
        "lo": _vector(problem.lower_bounds[a] for a in ids),
        "hi": _vector(problem.upper_bounds[a] for a in ids),
        "x": _vector(reference.x),
        "delta": _vector(reference.delta),
        "excluded": [i for i, a in enumerate(ids) if a in blocked],
        "factor": factor,
        "intercept": _r(affine.intercept),
        "slope": _vector(
            (g + Fraction(problem.expected_returns[a])) / 2
            for a, g in zip(ids, affine.gradient, strict=True)
        ),
        "price": _r(dual.price),
        "alpha": _r(max(dual.cutoff, 0)),
        "beta": _r(max(-dual.cutoff, 0)),
        "offset": _vector(min(c, 0) for c in adjusted),
        "budget": _r(request.allowed_absolute_loss),
    }
    data = json.dumps(
        body, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()
    check_time(deadline)
    return data


@dataclass(frozen=True, slots=True)
class Verification:
    """Retain the input and exact bounds for valid Lean evidence, even above budget."""

    status: VerificationStatus
    seconds: float
    version: str | None = None
    data: bytes | None = None
    diagnostic: str | None = None
    upper_bound: Fraction | None = None
    lower_bound: Fraction | None = None
    gap: Fraction | None = None

    @property
    def certificate_reference(self) -> str | None:
        """Identify the complete instance, restrictions, witness and claim."""
        return sha256(self.data).hexdigest() if self.data is not None else None


def _read_bound(value: object) -> Fraction:
    if not isinstance(value, str) or not fullmatch(r"-?[0-9]+/[1-9][0-9]*", value):
        raise ValueError("Expected an exact Lean rational bound (n/d)")
    return Fraction(value)


def verify(
    session: LeanSession,
    problem: PortfolioProblem,
    manifest: FixingManifest,
    reference: Reference,
    result: Estimate,
    request: QualityRequest,
    *,
    deadline: float | None = None,
) -> Verification:
    """Verify a fresh certificate through the local LeanInteract session.

    Lean proves the checker predicate, not this transport, model extraction,
    the JSON decoder, compiler, or native runtime. Never accept arbitrary
    pre-encoded certificates instead of the current original problem.
    """
    started = perf_counter()
    status = VerificationStatus
    if request.time_limit_seconds:
        cap = started + request.time_limit_seconds
        deadline = min(cap, deadline) if deadline is not None else cap
    version = data = None

    def finish(state, reason=None, *, bounds=(None, None, None)):
        return Verification(
            state, perf_counter() - started, version, data, reason, *bounds
        )

    try:
        check_time(deadline)
        data = payload(problem, manifest, reference, result, request, deadline=deadline)
        response = session.check(json.loads(data), deadline=deadline)
        check_time(deadline)
        if not isinstance(response, dict):
            return finish(status.INVALID_CERTIFICATE, "Malformed response")
        version = response.get("version")
        if version != VERSION:
            return finish(status.UNSUPPORTED_MODEL, "Unexpected verifier version")
        valid, accepted = response.get("valid"), response.get("accepted")
        if type(valid) is not bool or type(accepted) is not bool:
            return finish(status.INVALID_CERTIFICATE, "Malformed verification flags")
        if not valid:
            return finish(status.INVALID_CERTIFICATE, "Lean rejected the evidence")
        upper, lower, gap = bounds = tuple(
            _read_bound(response.get(key)) for key in ("upper", "lower", "gap")
        )
        if gap < 0 or upper - lower != gap:
            return finish(status.INVALID_CERTIFICATE, "Inconsistent exact bounds")
        if accepted != (gap <= request.allowed_absolute_loss):
            return finish(status.INVALID_CERTIFICATE, "Inconsistent threshold response")
        check_time(deadline)
        if not accepted:
            return finish(
                status.INSUFFICIENT_BOUND,
                "Requested threshold not established",
                bounds=bounds,
            )
        return finish(status.VERIFIED, bounds=bounds)
    except TimeoutError:
        return finish(status.VERIFICATION_TIMEOUT, "Verification deadline reached")
    except OSError as exc:
        return finish(status.VERIFIER_UNAVAILABLE, str(exc))
    except ValueError as exc:
        return finish(status.INVALID_CERTIFICATE, str(exc))
