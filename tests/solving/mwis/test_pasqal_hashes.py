"""Security and reproducibility checks for Pasqal compilation hashes."""

from types import SimpleNamespace

import pytest

from qreduce.artifacts.metadata import sha256_hex
from qreduce.solving.mwis.pasqal_cloud_emulator_backend import _binding, _digest


def test_digest_matches_project_canonical_hash_with_unicode():
    value = {"node": "nodo-δ", "nested": {"b": 2, "a": [1, 3]}}
    assert _digest(value) == sha256_hex(value)
    assert _digest(value) == _digest({"nested": {"a": [1, 3], "b": 2}, "node": "nodo-δ"})
    assert _digest(value) != _digest({**value, "node": "nodo-z"})


@pytest.mark.parametrize("value", [{1: "a"}, {"nested": [{None: 1}]}, {"x": float("nan")}, {"x": float("inf")}])
def test_digest_rejects_ambiguous_or_nonfinite_values(value):
    with pytest.raises((TypeError, ValueError)):
        _digest(value)


def test_binding_rejects_duplicate_abstract_json_keys():
    problem = SimpleNamespace(qubo=SimpleNamespace(to_dict=dict))
    good = SimpleNamespace(to_abstract_repr=lambda: '{"a": 1}')
    bad = SimpleNamespace(to_abstract_repr=lambda: '{"nested": {"a": 1, "a": 2}}')
    with pytest.raises(ValueError, match="Duplicate key"):
        _binding(problem, bad, good)
    with pytest.raises(ValueError, match="Duplicate key"):
        _binding(problem, good, bad)
