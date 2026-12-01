"""Standalone canonical QUBO QAOA circuit and offline-friendly optimization.

The evaluator receives a bound, measured circuit and returns its estimated
QUBO objective (including the offset). It may use any execution mechanism.
"""

from dataclasses import dataclass
from numbers import Integral

import numpy as np
from scipy.optimize import minimize


def _positive_integer(value, name):
    if isinstance(value, bool) or not isinstance(value, Integral) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return int(value)


def build_qaoa_circuit(qubo, reps=1):
    """Return (measured circuit, gammas, betas), ordered by layer.

    Qubit i represents binary delta_i in node_order. The QUBO offset is
    omitted as a global phase; coefficients use the local backend's scale.
    """
    from qiskit import QuantumCircuit
    from qiskit.circuit import ParameterVector

    reps = _positive_integer(reps, "reps")
    n = len(qubo.node_order)
    if not n:
        raise ValueError("qubo must contain at least one variable")
    indices = {node: i for i, node in enumerate(qubo.node_order)}
    if len(indices) != n:
        raise ValueError("node_order must contain unique nodes")
    coefficients = list(qubo.linear.values()) + list(qubo.quadratic.values())
    if not all(np.isfinite(v) for v in coefficients):
        raise ValueError("qubo coefficients must be finite")
    scale = max((abs(v) for v in coefficients), default=0) or 1.0
    circuit = QuantumCircuit(n, n)
    gammas = ParameterVector("gamma", reps)
    betas = ParameterVector("beta", reps)
    circuit.h(range(n))
    for layer in range(reps):
        for node, coefficient in qubo.linear.items():
            circuit.p(-gammas[layer] * coefficient / scale, indices[node])
        for (left, right), coefficient in qubo.quadratic.items():
            circuit.cp(-gammas[layer] * coefficient / scale, indices[left], indices[right])
        for i in range(n):
            circuit.rx(2 * betas[layer], i)
    circuit.measure(range(n), range(n))
    return circuit, gammas, betas


@dataclass(frozen=True)
class VariationalResult:
    """Best observed parameters and objective, plus optimizer diagnostics."""

    parameters: tuple
    objective: float
    evaluations: int
    success: bool
    message: str


def optimize_qaoa(qubo, evaluator, *, reps=1, max_evaluations, initial_parameters=None):
    """Minimize evaluator(bound_circuit) with COBYLA and a maximum call count.

    Parameters are ordered as all gammas followed by all betas. The returned
    point is the best actually evaluated, not an unevaluated optimizer point.
    Exceptions from the evaluator propagate unchanged.
    """
    reps = _positive_integer(reps, "reps")
    max_evaluations = _positive_integer(max_evaluations, "max_evaluations")
    initial = np.asarray(initial_parameters if initial_parameters is not None else [0.8] * reps + [0.4] * reps, dtype=float)
    if initial.shape != (2 * reps,) or not np.all(np.isfinite(initial)):
        raise ValueError("initial_parameters must contain 2 * reps finite values")
    if not callable(evaluator):
        raise TypeError("evaluator must be callable")
    circuit, gammas, betas = build_qaoa_circuit(qubo, reps)
    parameters = list(gammas) + list(betas)
    evaluations = 0
    best = None

    class EvaluationLimitExhausted(Exception):
        pass

    def objective(values):
        nonlocal evaluations, best
        if evaluations >= max_evaluations:
            raise EvaluationLimitExhausted
        bound = circuit.assign_parameters(dict(zip(parameters, values)), strict=False)
        bound.metadata = {"qaoa_parameters": [float(v) for v in values]}
        evaluations += 1
        value = float(evaluator(bound))
        if not np.isfinite(value):
            raise ValueError("evaluator must return a finite objective")
        if best is None or value < best[0]:
            best = (value, tuple(float(v) for v in values))
        return value

    try:
        # SciPy may raise its minimum MAXFUN; the objective guard remains the
        # authoritative remote-call limit, even during the initial simplex.
        result = minimize(objective, initial, method="COBYLA",
                          options={"maxiter": max(max_evaluations, 2 * reps + 2)})
        success, message = bool(result.success), str(result.message)
    except EvaluationLimitExhausted:
        success, message = False, "Maximum evaluation count reached"
    return VariationalResult(best[1], best[0], evaluations, success, message)
