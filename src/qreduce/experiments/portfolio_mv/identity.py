"""Offline identity checks for saved portfolio and canonical MWIS artifacts.

Hashes identify canonical JSON contents, not provenance or authenticity. Reference
runs must be chosen by the caller and stored independently of the candidate.
"""

import ast
from dataclasses import dataclass
from pathlib import Path

from qreduce.artifacts.metadata import canonical_json, sha256_hex
from qreduce.experiments.artifacts import ExperimentRunArtifacts, load_experiment_run
from qreduce.mwis import ReductionGraph, build_mwis_qubo


@dataclass(frozen=True, slots=True)
class PortfolioIdentity:
    """Versioned digests of the original problem, weighted graph and QUBO."""

    problem_sha256: str
    graph_sha256: str
    qubo_sha256: str
    version: str = "1"


def _edge_mapping(raw: object) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("Expected a serialized edge mapping.")  # noqa: TRY004
    result = {}
    for key, value in raw.items():
        try:
            edge = ast.literal_eval(key)
        except (ValueError, SyntaxError, TypeError) as error:
            raise ValueError("Invalid serialized edge.") from error
        if not isinstance(edge, tuple) or len(edge) != 2 or not all(isinstance(n, str) for n in edge):
            raise ValueError("Invalid serialized edge.")
        if edge in result:
            raise ValueError("Duplicate serialized edge.")
        result[edge] = value
    return result


def portfolio_identity(run_directory: str | Path) -> PortfolioIdentity:
    """Load a hash-checked single-round run and validate its graph and MWIS QUBO.

    Identity includes the complete original problem, node order, edge reasons and
    graph policy, and every canonical QUBO field. It does not cover reduction
    configuration, residual solve policy, or prove that a run is PTF12.
    """
    return loaded_portfolio_identity(load_experiment_run(run_directory))


def loaded_portfolio_identity(run: ExperimentRunArtifacts) -> PortfolioIdentity:
    """Compute canonical identity from an already hash-checked artifact snapshot."""
    if len(run.round_results) != 1 or run.round_results[0].get("round_index") != 0:
        raise ValueError("Expected exactly one saved round, indexed zero.")
    try:
        job = run.round_results[0]["mis_compilation_result"]["compiled_job"]
        compiled = job["compiled_problem"]
        data = compiled["graph"]
        raw_qubo = compiled["qubo"]
        graph = ReductionGraph(tuple(data["node_ids"]), data["node_weights"],
                               tuple(tuple(edge) for edge in data["edges"]),
                               _edge_mapping(data["edge_reasons"]),
                               data["graph_policy_id"], data["graph_policy_version"])
        if not isinstance(run.problem, dict) or run.problem["asset_ids"] != list(graph.node_ids):
            raise ValueError("Original asset order differs from graph node order.")
        if job["node_order"] != list(graph.node_ids) or raw_qubo["node_order"] != list(graph.node_ids):
            raise ValueError("Compiled node order differs from graph node order.")
        expected = build_mwis_qubo(graph, raw_qubo["lambda_edge"], allow_noncertifying_penalty=True)
        # The saved dataclass representation encodes edge keys as tuple strings.
        actual = dict(raw_qubo)
        actual["quadratic"] = [
            {"edge": list(edge), "coefficient": coefficient}
            for edge, coefficient in sorted(_edge_mapping(raw_qubo["quadratic"]).items())
        ]
        actual["variable_domain"] = "binary"
        if canonical_json(actual) != canonical_json(expected.to_dict()):
            raise ValueError("Saved QUBO differs from the canonical MWIS QUBO.")
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("Incomplete or malformed round-zero identity artifacts.") from error
    return PortfolioIdentity(sha256_hex(run.problem), sha256_hex(graph.to_dict()),
                             sha256_hex(expected.to_dict()))


def require_matching_identity(reference: PortfolioIdentity, candidate: PortfolioIdentity) -> None:
    """Reject any identity component mismatch; no tolerance or fallback is used."""
    for field in ("version", "problem_sha256", "graph_sha256", "qubo_sha256"):
        if getattr(reference, field) != getattr(candidate, field):
            raise ValueError(f"Portfolio identity mismatch: {field}.")
