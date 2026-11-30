"""Tests for standalone canonical DMM compilation."""
import json

import pytest

from pulser import Register, Sequence
from pulser.devices import MockDevice, AnalogDevice
from qreduce.mwis import ReductionGraph, build_mwis_qubo, qubo_to_ising
from qreduce.mwis.graph import CanonicalMWISProblem
from qreduce.solving.mwis.dmm_compiler import compile_dmm, verify_fidelity, FidelityError
from qreduce.solving.mwis.geometry_diagnostics import verify_qubo_fidelity


def problem(weights):
    edges = (("a", "b"), ("b", "c"))
    graph = ReductionGraph(("a", "b", "c"), dict(zip(("a", "b", "c"), weights)), edges,
                           {edge: "conflict" for edge in edges}, "test", "1")
    qubo = build_mwis_qubo(graph, 6.)
    return CanonicalMWISProblem(graph, qubo, qubo_to_ising(qubo))


def test_weighted_path_and_roundtrip():
    distance = (MockDevice.interaction_coeff / 10.) ** (1 / 6)
    register = Register({"a": (0., 0.), "b": (distance, 0.), "c": (2 * distance, 0.)})
    first = compile_dmm(problem((2., 5., 2.)), register, MockDevice)
    second = compile_dmm(problem((5., 2., 5.)), register, MockDevice)
    assert first.detunings != second.detunings
    assert first.report.status == second.report.status == "faithful"
    assert first.report.physical_degeneracy == second.report.physical_degeneracy == 1
    assert first.report.canonical_degeneracy == second.report.canonical_degeneracy == 1
    restored = Sequence.from_abstract_repr(first.sequence.to_abstract_repr())
    assert restored.get_duration() == first.sequence.get_duration()


def test_programmed_map_rounding_is_checked_and_reported():
    distance = (MockDevice.interaction_coeff / 10.) ** (1 / 6)
    register = Register({"a": (0., 0.), "b": (distance, 0.), "c": (2 * distance, 0.)})
    p = problem((2., 5., 4.))  # Middle DMM weight is 1/3, rounded by Pulser.
    with pytest.raises(ValueError, match="precision"):
        compile_dmm(p, register, MockDevice)
    compiled = compile_dmm(p, register, MockDevice, tolerance=1e-5)
    assert compiled.detunings == pytest.approx((2., 5., 4.000001), abs=1e-9)
    assert compiled.report == verify_qubo_fidelity(
        p.qubo, register.qubits, dict(zip(p.qubo.node_order, compiled.detunings)),
        MockDevice.interaction_coeff, tolerance=1e-5,
    )
    restored = Sequence.from_abstract_repr(compiled.sequence.to_abstract_repr())
    assert json.loads(restored.to_abstract_repr()) == json.loads(compiled.sequence.to_abstract_repr())


def test_nonedge_interaction_can_break_fidelity():
    p = problem((5., 2., 5.))
    with pytest.raises(FidelityError):
        verify_fidelity(p, (5., 2., 5.), {"a": (0., 0.), "b": (1., 0.), "c": (0., 1.)}, 100.)


def test_limits_and_missing_dmm():
    distance = 10.
    register = Register({"a": (0., 0.), "b": (distance, 0.), "c": (2 * distance, 0.)})
    with pytest.raises(FidelityError, match="limit"):
        compile_dmm(problem((2., 5., 2.)), register, MockDevice, max_nodes=2)
    with pytest.raises(ValueError, match="DMM"):
        compile_dmm(problem((2., 5., 2.)), register, AnalogDevice)
