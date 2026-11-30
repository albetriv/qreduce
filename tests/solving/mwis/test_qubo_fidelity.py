"""Exact fidelity and bounded geometric search regression tests."""

from dataclasses import replace

import pytest

from qreduce.mwis import ReductionGraph
from qreduce.mwis.qubo import build_mwis_qubo
from qreduce.solving.mwis.geometry_diagnostics import verify_qubo_fidelity
from qreduce.solving.mwis.pasqal_mapping import LayoutSearchExhausted, search_layout


def graph(weights, edges):
    return ReductionGraph(tuple(weights), weights, tuple(edges),
                          {edge: "conflict" for edge in edges}, "test", "1")


@pytest.mark.parametrize("weights", [{"a": 2, "b": 5, "c": 2},
                                    {"a": 5, "b": 2, "c": 5}])
def test_weighted_chain(weights):
    qubo = build_mwis_qubo(graph(weights, [("a", "b"), ("b", "c")]), 6)
    result = verify_qubo_fidelity(qubo, {"a": (0, 0), "b": (1, 0), "c": (2, 0)}, weights, 6)
    assert result.status == "faithful"
    assert result.canonical_degeneracy == 1
    assert result.gap > 0
    assert result.max_quadratic_distortion > 0  # residual non-edge


def test_residual_interaction_and_tolerance_reject():
    qubo = build_mwis_qubo(graph({"a": 1, "b": 1}, []), 2)
    coords = {"a": (0, 0), "b": (1, 0)}
    assert verify_qubo_fidelity(qubo, coords, {"a": 1, "b": 1}, 2).status == "unfaithful"
    assert verify_qubo_fidelity(qubo, coords, {"a": 1, "b": 1}, 0, tolerance=1).status == "unfaithful"
    assert verify_qubo_fidelity(qubo, coords, {"a": 1, "b": 1}, 0, max_enumeration_size=1).status == "unverifiable"


def test_large_offset_does_not_hide_nonoptimal_physical_ground_state():
    qubo = build_mwis_qubo(graph({"a": 1, "b": 1}, []), 2)
    qubo = replace(qubo, offset=1e20)
    result = verify_qubo_fidelity(
        qubo, {"a": (0, 0), "b": (1, 0)}, {"a": 1, "b": 1}, 2
    )
    assert result.status == "unfaithful"
    assert result.canonical_degeneracy == 1


def test_physical_energy_cancellation_cannot_certify_wrong_ground_state():
    qubo = build_mwis_qubo(graph({"a": 1, "b": 1, "c": 1}, []), 2)
    result = verify_qubo_fidelity(
        qubo, {"a": (0, 0), "b": (1, 0), "c": (2, 1)},
        {"a": 1e16 + 2, "b": 2, "c": 3}, 2, tolerance=0,
    )
    assert result.status == "unfaithful"
    assert result.gap < 0
    assert result.admitted_canonical_optima == 0


def test_degeneracy_and_search_rejection():
    g = graph({"a": 1, "b": 1}, [("a", "b")])
    result = verify_qubo_fidelity(build_mwis_qubo(g, 2), {"a": (0, 0), "b": (1, 0)},
                                  {"a": 1, "b": 1}, 2)
    assert (result.canonical_degeneracy, result.physical_degeneracy) == (2, 2)
    with pytest.raises(LayoutSearchExhausted) as exc:
        search_layout(g, 10, 1, attempts=3, accept=lambda _: False)
    assert exc.value.geometric_candidates > 0
    assert str(exc.value) == "layout_search_exhausted"
