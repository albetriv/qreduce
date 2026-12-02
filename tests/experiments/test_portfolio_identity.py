"""Offline identity validation of saved portfolio round-zero artifacts."""

from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from qreduce.experiments.artifacts import ExperimentArtifactError
from qreduce.experiments.portfolio_mv.identity import (
    portfolio_identity,
    require_matching_identity,
)


@pytest.fixture
def saved_run(monkeypatch):
    graph = {"node_ids": ["a", "b"], "node_weights": {"a": 1.0, "b": 0.5},
             "edges": [["a", "b"]], "edge_reasons": {"('a', 'b')": "conflict"},
             "graph_policy_id": "test", "graph_policy_version": "1"}
    qubo = {"node_order": ["a", "b"], "linear": {"a": -1.0, "b": -0.5},
            "quadratic": {"('a', 'b')": 2.0}, "offset": 0.0,
            "lambda_edge": 2.0, "proof_condition_satisfied": True}
    job = {"node_order": ["a", "b"], "compiled_problem": {"graph": graph, "qubo": qubo}}
    run = SimpleNamespace(problem={"asset_ids": ["a", "b"], "risk_aversion": 1.0},
                          round_results=({"round_index": 0, "mis_compilation_result":
                                          {"compiled_job": job}},))
    monkeypatch.setattr("qreduce.experiments.portfolio_mv.identity.load_experiment_run", lambda _: run)
    return run


def test_identity_and_component_mismatches(saved_run):
    original = portfolio_identity("unused")
    require_matching_identity(original, portfolio_identity("unused"))
    for field in ("version", "problem_sha256", "graph_sha256", "qubo_sha256"):
        with pytest.raises(ValueError, match=field):
            require_matching_identity(original, replace(original, **{field: "different"}))
    saved_run.problem["risk_aversion"] = 2.0
    with pytest.raises(ValueError, match="problem_sha256"):
        require_matching_identity(original, portfolio_identity("unused"))


def test_graph_change_detected(saved_run):
    original = portfolio_identity("unused")
    graph = saved_run.round_results[0]["mis_compilation_result"]["compiled_job"]["compiled_problem"]["graph"]
    graph["edge_reasons"]["('a', 'b')"] = "other"
    with pytest.raises(ValueError, match="graph_sha256"):
        require_matching_identity(original, portfolio_identity("unused"))


@pytest.mark.parametrize("mutation", ["order", "coefficient", "edge", "missing", "round"])
def test_reject_inconsistent_artifacts(saved_run, mutation):
    job = saved_run.round_results[0]["mis_compilation_result"]["compiled_job"]
    if mutation == "order":
        job["node_order"] = ["b", "a"]
    elif mutation == "coefficient":
        job["compiled_problem"]["qubo"]["linear"]["a"] = -0.9
    elif mutation == "edge":
        job["compiled_problem"]["qubo"]["quadratic"] = {"not an edge": 2.0}
    elif mutation == "missing":
        del job["compiled_problem"]["qubo"]
    else:
        saved_run.round_results = (*saved_run.round_results, deepcopy(saved_run.round_results[0]))
    with pytest.raises(ValueError):
        portfolio_identity("unused")


def test_missing_run_fails_closed(tmp_path):
    with pytest.raises(ExperimentArtifactError):
        portfolio_identity(tmp_path / "absent")


def test_local_ptf12_reference_artifacts_if_available():
    root = Path(__file__).resolve().parents[2] / "outputs/portfolio_mv"
    paths = [root / f"ptf_12_reduce_{suffix}" for suffix in ("aer", "qpu", "pulser")]
    if not all(path.is_dir() for path in paths):
        pytest.skip("Local PTF12 reference runs are not available")
    reference = portfolio_identity(paths[0])
    for path in paths[1:]:
        require_matching_identity(reference, portfolio_identity(path))
