"""Provider-independent QAOA optimization, also packaged in the Braket job."""

from dataclasses import dataclass
from numbers import Integral

import numpy as np
from scipy.optimize import minimize


def positive_integer(value, name):
    """Validate a positive non-boolean integer option."""
    if isinstance(value, bool) or not isinstance(value, Integral) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return int(value)


def initial_point(reps, initial_parameters):
    """Return the finite initial vector in gamma-then-beta order."""
    initial = np.asarray(
        initial_parameters if initial_parameters is not None else [0.8] * reps + [0.4] * reps,
        dtype=float,
    )
    if initial.shape != (2 * reps,) or not np.all(np.isfinite(initial)):
        raise ValueError("initial_parameters must contain 2 * reps finite values")
    return initial


def coefficient_scale(coefficients):
    """Return the largest coefficient magnitude, or one for a zero cost."""
    coefficients = tuple(coefficients)
    if not all(np.isfinite(v) for v in coefficients):
        raise ValueError("qubo coefficients must be finite")
    return max((abs(v) for v in coefficients), default=0) or 1.0


@dataclass(frozen=True)
class VariationalResult:
    """Best observed parameters and objective, plus optimizer diagnostics."""

    parameters: tuple
    objective: float
    evaluations: int
    success: bool
    message: str


def optimize_parameters(objective, initial, max_evaluations, *, minimizer=minimize):
    """Run COBYLA with a hard budget and return only an evaluated point."""
    evaluations = 0
    best = None

    class EvaluationLimitExhausted(Exception):
        pass

    def bounded_objective(values):
        nonlocal evaluations, best
        if evaluations >= max_evaluations:
            raise EvaluationLimitExhausted
        parameters = tuple(float(v) for v in values)
        evaluations += 1
        value = float(objective(parameters))
        if not np.isfinite(value):
            raise ValueError("evaluator must return a finite objective")
        if best is None or value < best[0]:
            best = (value, parameters)
        return value

    try:
        # COBYLA can raise MAXFUN to finish its initial simplex. The guard
        # remains authoritative; never launch another device evaluation.
        result = minimizer(
            bounded_objective, initial, method="COBYLA",
            options={"maxiter": max(max_evaluations, len(initial) + 2)},
        )
        success, message = bool(result.success), str(result.message)
    except EvaluationLimitExhausted:
        success, message = False, "Maximum evaluation count reached"
    if best is None:
        raise RuntimeError("COBYLA returned without evaluating the objective")
    return VariationalResult(best[1], best[0], evaluations, success, message)