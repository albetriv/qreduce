"""Domain and CLI checks for the substitution-cliques policy."""

from dataclasses import replace

import pytest

from qreduce.experiments.cli import parse_args
from qreduce.experiments.portfolio_sr._cli import _graph_policy_from_args
from qreduce.experiments.portfolio_sr.graph_policy import (
    build_sharpe_reduction_graph,
    default_sharpe_graph_policy,
)
from qreduce.experiments.portfolio_sr.inputs import default_graph_policy_for_sharpe
from qreduce.experiments.portfolio_sr.models import (
    SectorConstraints,
    SharpePortfolioProblem,
)


@pytest.fixture
def chain():
    tickers = ("C", "B", "A")
    return SharpePortfolioProblem(
        tickers=tickers, mean_returns=dict.fromkeys(tickers, .1),
        covariance=((.01, .006, .001), (.006, .01, .006), (.001, .006, .01)),
        sectors={"A": "X", "B": "X", "C": "Y"}, upper_bounds=dict.fromkeys(tickers, 1.),
    )


def make_policy(**kwargs):
    return default_graph_policy_for_sharpe(edge_mode="substitution_cliques", **kwargs)


def test_complete_linkage_and_stable_weights(chain):
    weights = dict.fromkeys(chain.tickers, .3)
    graph = build_sharpe_reduction_graph(chain, make_policy(), x_ref=weights)
    assert graph.node_ids == chain.tickers
    assert graph.edges == (("A", "B"),)
    assert "distance=0.4" in graph.edge_reasons[("A", "B")]
    bounded = build_sharpe_reduction_graph(chain, make_policy(clique_max_distance=1, clique_max_size=2), x_ref=weights)
    assert bounded.edges == graph.edges
    full = build_sharpe_reduction_graph(chain, make_policy(clique_max_distance=1), x_ref=weights)
    assert full.edges == (("A", "B"), ("A", "C"), ("B", "C"))
    subset = build_sharpe_reduction_graph(chain, make_policy(), available_tickers=("A", "C"), x_ref=weights)
    legacy = build_sharpe_reduction_graph(chain, default_sharpe_graph_policy())
    assert subset.node_ids == ("C", "A") and not subset.edges
    assert subset.node_weights == {t: legacy.node_weights[t] for t in subset.node_ids}


def test_sector_and_bidirectional_capacity(chain):
    weights = dict.fromkeys(chain.tickers, .3)
    sector = SectorConstraints({"X": 0, "Y": 0}, {"X": 1, "Y": .8})
    constrained = replace(chain, sector_constraints=sector)
    assert build_sharpe_reduction_graph(constrained, make_policy(clique_max_distance=2), x_ref=weights).edges == (("A", "B"),)
    capacity = replace(chain, upper_bounds={"A": 1., "B": .5, "C": 1.})
    assert build_sharpe_reduction_graph(capacity, make_policy(), x_ref=weights).edges == ()


@pytest.mark.parametrize("value", [-.1, 2.01, float("nan"), float("inf"), True])
def test_bad_distance(value):
    with pytest.raises(ValueError, match="clique_max_distance"):
        make_policy(clique_max_distance=value)


@pytest.mark.parametrize("value", [1, 2.5, True])
def test_bad_size(value):
    with pytest.raises(ValueError, match="clique_max_size"):
        make_policy(clique_max_size=value)


def test_cli_policy_defaults_and_legacy_serialization():
    args = parse_args("portfolio_sr", [
        "--run-id", "test", "--max-reduction-rounds", "1", "--mis-solver-id", "dwave_simulated_annealing", "--edge-mode", "substitution_cliques",
    ])
    assert _graph_policy_from_args(args) == make_policy()
    assert _graph_policy_from_args(args).clique_max_distance == .48
    assert _graph_policy_from_args(args).clique_max_size == 8
    assert "clique_max_size" not in default_sharpe_graph_policy().to_dict()


@pytest.mark.parametrize("flags", [
    ["--clique-max-size", "2"],
    ["--edge-mode", "substitution_cliques", "--max-reduction-rounds", "0", "--clique-max-size", "2"],
    ["--edge-mode", "substitution_cliques", "--correlation-threshold", "0.80"],
])
def test_cli_incompatible_flags(flags, capsys):
    solver_args = [] if "--max-reduction-rounds" in flags else ["--max-reduction-rounds", "1", "--mis-solver-id", "dwave_simulated_annealing"]
    with pytest.raises(SystemExit) as exc:
        parse_args("portfolio_sr", ["--run-id", "test", *solver_args, *flags])
    assert exc.value.code == 2
    assert "substitution_cliques" in capsys.readouterr().err