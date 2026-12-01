"""Offline tests of the standalone canonical variational QAOA module."""

from itertools import product
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("qiskit")
from qiskit.quantum_info import Statevector

from qreduce.solving.mwis.ibm_local_backend import build_qaoa_circuit as local_circuit
from qreduce.solving.mwis.ibm_qaoa_variational import build_qaoa_circuit, optimize_qaoa


@pytest.fixture
def qubo():
    return SimpleNamespace(node_order=("a", "b"), linear={"a": -2.0, "b": 1.0},
                           quadratic={("a", "b"): 4.0}, offset=3.0)


def test_single_layer_matches_existing_circuit(qubo):
    old, gamma, beta = local_circuit(qubo)
    new, gammas, betas = build_qaoa_circuit(qubo)
    old.remove_final_measurements()
    new.remove_final_measurements()
    old_state = Statevector.from_instruction(old.assign_parameters({gamma: 0.7, beta: 0.3}))
    new_state = Statevector.from_instruction(new.assign_parameters({gammas[0]: 0.7, betas[0]: 0.3}))
    np.testing.assert_allclose(new_state.data, old_state.data)


def test_multilevel_phases_and_mixer(qubo):
    from qiskit import QuantumCircuit

    circuit, gammas, betas = build_qaoa_circuit(qubo, 2)
    circuit.remove_final_measurements()
    values = {gammas[0]: 0.2, gammas[1]: 0.9, betas[0]: 0.4, betas[1]: -0.3}
    actual = Statevector.from_instruction(circuit.assign_parameters(values)).data
    reference = QuantumCircuit(2)
    reference.h(range(2))
    for gamma, beta in [(0.2, 0.4), (0.9, -0.3)]:
        reference.p(gamma * 0.5, 0)
        reference.p(-gamma * 0.25, 1)
        reference.cp(-gamma, 0, 1)
        reference.rx(2 * beta, range(2))
    np.testing.assert_allclose(actual, Statevector.from_instruction(reference).data)


def test_optimizer_offline_statevector_and_evaluation_limit(qubo):
    calls = []

    def evaluate(circuit):
        assert not circuit.parameters
        calls.append(1)
        circuit.remove_final_measurements()
        probabilities = Statevector.from_instruction(circuit).probabilities()
        return sum(probabilities[a + 2 * b] * (3 - 2*a + b + 4*a*b)
                   for a, b in product((0, 1), repeat=2))

    result = optimize_qaoa(qubo, evaluate, reps=2, max_evaluations=12)
    assert 1 <= result.evaluations == len(calls) <= 12
    assert len(result.parameters) == 4
    assert np.isfinite(result.objective)


def test_hard_evaluation_limit_even_if_optimizer_exceeds_it(qubo, monkeypatch):
    def overrun(fun, initial, **kwargs):
        for _ in range(10):
            fun(initial)
    monkeypatch.setattr("qreduce.solving.mwis.ibm_qaoa_variational.minimize", overrun)
    calls = []
    result = optimize_qaoa(qubo, lambda circuit: calls.append(circuit) or 2, max_evaluations=2)
    assert result.evaluations == len(calls) == 2
    assert not result.success


@pytest.mark.parametrize("kwargs", [{"reps": 0}, {"max_evaluations": 0},
                                    {"initial_parameters": [1]}, {"reps": True}])
def test_invalid_options(qubo, kwargs):
    kwargs.setdefault("max_evaluations", 3)
    with pytest.raises(ValueError):
        optimize_qaoa(qubo, lambda circuit: 0, **kwargs)


def test_nonfinite_and_evaluator_exception(qubo):
    with pytest.raises(ValueError, match="finite objective"):
        optimize_qaoa(qubo, lambda circuit: float("nan"), max_evaluations=2)
    def fail(circuit):
        raise RuntimeError("offline failure")
    with pytest.raises(RuntimeError, match="offline failure"):
        optimize_qaoa(qubo, fail, max_evaluations=2)
