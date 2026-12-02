"""Standalone canonical QUBO QAOA circuit and offline-friendly optimization.

The evaluator receives a bound, measured circuit and returns its estimated
QUBO objective (including the offset). It may use any execution mechanism.
"""

from scipy.optimize import minimize

from qreduce.solving.mwis.qaoa_core import (
    VariationalResult,
    coefficient_scale,
    initial_point,
    optimize_parameters,
    positive_integer,
)

__all__ = ["VariationalResult", "build_qaoa_circuit", "optimize_qaoa"]


def build_qaoa_circuit(qubo, reps=1):
    """Return (measured circuit, gammas, betas), ordered by layer.

    Qubit i represents binary delta_i in node_order. The QUBO offset is
    omitted as a global phase; coefficients use the local backend's scale.
    """
    from qiskit import QuantumCircuit
    from qiskit.circuit import ParameterVector

    reps = positive_integer(reps, "reps")
    n = len(qubo.node_order)
    if not n:
        raise ValueError("qubo must contain at least one variable")
    indices = {node: i for i, node in enumerate(qubo.node_order)}
    if len(indices) != n:
        raise ValueError("node_order must contain unique nodes")
    scale = coefficient_scale((*qubo.linear.values(), *qubo.quadratic.values()))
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


def optimize_qaoa(qubo, evaluator, *, reps=1, max_evaluations, initial_parameters=None):
    """Minimize evaluator(bound_circuit) with COBYLA and a maximum call count.

    Parameters are ordered as all gammas followed by all betas. The returned
    point is the best actually evaluated, not an unevaluated optimizer point.
    Exceptions from the evaluator propagate unchanged.
    """
    reps = positive_integer(reps, "reps")
    max_evaluations = positive_integer(max_evaluations, "max_evaluations")
    initial = initial_point(reps, initial_parameters)
    if not callable(evaluator):
        raise TypeError("evaluator must be callable")
    circuit, gammas, betas = build_qaoa_circuit(qubo, reps)
    parameters = list(gammas) + list(betas)

    def objective(values):
        bound = circuit.assign_parameters(dict(zip(parameters, values)), strict=False)
        bound.metadata = {"qaoa_parameters": list(values)}
        return evaluator(bound)

    return optimize_parameters(objective, initial, max_evaluations, minimizer=minimize)
