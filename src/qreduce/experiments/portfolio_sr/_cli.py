"""Family-specific options and execution for the shared Sharpe portfolio CLI."""

from __future__ import annotations

import argparse
import math
from dataclasses import replace
from datetime import date
from typing import TYPE_CHECKING

from qreduce.experiments.configuration import (
    ExperimentConfig,
    ExperimentReductionPolicy,
)
from qreduce.experiments.mis_options import DWAVE_OPTIONS
from qreduce.experiments.portfolio_sr.constants import DEFAULT_SP500_CSV

if TYPE_CHECKING:
    from qreduce.experiments.portfolio_sr.models import (
        SectorConstraints,
        SharpeGraphPolicy,
    )

_REDUCTION_OPTION_NAMES = (
    "candidate_domain_min_items", "candidate_domain_max_items", "num_source_mis_candidates",
    "min_reduction_ratio", "target_binary_variables", "max_end_to_end_runtime_seconds",
    "recovery_policy_on_domain_too_small", "recovery_policy_on_infeasible", "max_recovery_attempts",
)


def add_run_options(groups: dict[str, argparse._ArgumentGroup], solver: str | None = None) -> None:
    """Register SR's input, model, and graph options; all solvers share these."""
    # Data configuration
    data_group = groups["input"]
    data_group.add_argument(
        "--csv-path",
        default=str(DEFAULT_SP500_CSV),
        help=f"Path to S&P500 CSV file. Default: {DEFAULT_SP500_CSV}",
    )
    data_group.add_argument(
        "--asset-count",
        type=int,
        default=None,
        help="Number of assets to select. Default: 50 (when --explicit-tickers is not used).",
    )
    data_group.add_argument(
        "--explicit-tickers",
        help="Comma-separated list of specific tickers to include.",
    )
    data_group.add_argument(
        "--start-date",
        type=_parse_date,
        help="Start date (YYYY-MM-DD) for price data.",
    )
    data_group.add_argument(
        "--end-date",
        type=_parse_date,
        help="End date (YYYY-MM-DD) for price data.",
    )
    data_group.add_argument(
        "--return-convention",
        choices=("simple", "log"),
        default="log",
        help="Return calculation method. Default: log.",
    )
    data_group.add_argument(
        "--annualization-factor",
        type=int,
        default=252,
        help="Trading days per year for annualization. Default: 252.",
    )
    data_group.add_argument(
        "--selection-order",
        choices=("alphabetical", "sharpe_descending", "random"),
        default="alphabetical",
        help="Ticker selection order. Default: alphabetical.",
    )
    data_group.add_argument(
        "--random-seed",
        type=int,
        help="Random seed for reproducible random selection.",
    )

    # Problem configuration
    problem_group = groups["model"]
    problem_group.add_argument(
        "--lower-bound",
        type=float,
        default=0.0,
        help="Minimum weight per selected asset. Default: 0.0.",
    )
    problem_group.add_argument(
        "--upper-bound",
        type=float,
        default=1.0,
        help="Maximum weight per asset. Default: 1.0 (no additional cap).",
    )
    problem_group.add_argument(
        "--min-selected-assets",
        type=int,
        help="Minimum number of selected assets (0 disables the constraint).",
    )
    problem_group.add_argument(
        "--max-selected-assets",
        type=int,
        help="Maximum number of selected assets.",
    )
    problem_group.add_argument(
        "--risk-free-rate",
        type=float,
        default=0.0,
        help="Risk-free rate for Sharpe calculation (only 0.0 is supported).",
    )
    problem_group.add_argument(
        "--sector-min",
        help="Minimum sector exposures (e.g., 'Technology=0.10,Health Care=0.05').",
    )
    problem_group.add_argument(
        "--sector-max",
        help="Maximum sector exposures (e.g., 'Technology=0.30,Health Care=0.20').",
    )

    # Graph policy configuration
    graph_group = groups["graph"]
    graph_group.add_argument(
        "--edge-mode",
        choices=("correlation_only", "near_duplicate", "substitution_cliques"),
        default="near_duplicate",
        help="Edge semantics for MWIS graph. Default: near_duplicate.",
    )
    graph_group.add_argument(
        "--correlation-threshold",
        type=float,
        default=None,
        help="Minimum positive correlation for edges. Default: 0.80.",
    )
    graph_group.add_argument(
        "--near-duplicate-max-return-diff",
        type=float,
        default=None,
        help="Max relative return difference for near_duplicate edges. Default: 0.15.",
    )
    graph_group.add_argument(
        "--near-duplicate-max-variance-diff",
        type=float,
        default=None,
        help="Max relative variance difference for near_duplicate edges. Default: 0.15.",
    )
    graph_group.add_argument("--clique-max-distance", type=float, help="Clique distance in [0, 2]. Default: 0.48.")
    graph_group.add_argument("--clique-max-size", type=int, help="Maximum clique size (>= 2). Default: 8.")


def _parse_date(date_string: str) -> date:
    """Parse ISO date string."""
    try:
        return date.fromisoformat(date_string)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"Invalid date format: {date_string}") from e


def _parse_sector_constraints(
    min_str: str | None,
    max_str: str | None,
) -> SectorConstraints | None:
    """Parse sector constraint strings."""
    if min_str is None and max_str is None:
        return None

    def parse_constraints(s: str) -> dict[str, float]:
        result = {}
        for pair in s.split(","):
            pair = pair.strip()
            if not pair:
                continue
            if "=" not in pair:
                raise ValueError(f"Invalid sector constraint format: {pair}")
            sector, value = pair.split("=", 1)
            result[sector.strip()] = float(value.strip())
        return result

    sector_min = parse_constraints(min_str) if min_str else {}
    sector_max = parse_constraints(max_str) if max_str else {}

    # Ensure both have same sectors
    all_sectors = set(sector_min.keys()) | set(sector_max.keys())
    for sector in all_sectors:
        if sector not in sector_min:
            sector_min[sector] = 0.0
        if sector not in sector_max:
            sector_max[sector] = 1.0

    from .models import SectorConstraints

    return SectorConstraints(sector_min=sector_min, sector_max=sector_max)


def validate(args: argparse.Namespace) -> None:
    """Validate relationships that are specific to Sharpe inputs and policies."""
    if args.asset_count is not None and args.explicit_tickers is not None:
        raise ValueError("--asset-count and --explicit-tickers are mutually exclusive")
    if args.asset_count is not None and args.asset_count < 1:
        raise ValueError("--asset-count must be at least 1")
    if args.start_date is not None and args.end_date is not None and args.start_date > args.end_date:
        raise ValueError("--start-date must not follow --end-date")
    if args.annualization_factor < 1:
        raise ValueError("--annualization-factor must be at least 1")
    if args.explicit_tickers is not None and any(not ticker.strip() for ticker in args.explicit_tickers.split(",")):
        raise ValueError("--explicit-tickers must be a comma-separated list of non-empty tickers")

    edge_mode = args.edge_mode
    clique_options = (args.clique_max_distance, args.clique_max_size)
    near_duplicate_options = (args.near_duplicate_max_return_diff, args.near_duplicate_max_variance_diff)
    if any(value is not None for value in clique_options) and (
        edge_mode != "substitution_cliques" or not args.max_reduction_rounds
    ):
        raise ValueError("--clique-max-distance and --clique-max-size require substitution_cliques and active reduction")
    if edge_mode != "near_duplicate" and any(value is not None for value in near_duplicate_options):
        raise ValueError("Near-duplicate thresholds require --edge-mode near_duplicate")
    if edge_mode == "substitution_cliques" and args.correlation_threshold is not None:
        raise ValueError("--correlation-threshold cannot be used with substitution_cliques")
    _graph_policy_from_args(args)

    if args.max_selected_assets is not None and args.max_selected_assets < 1:
        raise ValueError("--max-selected-assets must be at least 1")
    if args.min_selected_assets is not None and args.min_selected_assets < 0:
        raise ValueError("--min-selected-assets must be non-negative")
    if args.max_selected_assets is not None and (args.min_selected_assets or 0) > args.max_selected_assets:
        raise ValueError("--min-selected-assets must not exceed --max-selected-assets")
    if (args.max_reduction_rounds > 0 and args.candidate_domain_max_items is not None
            and args.candidate_domain_max_items < (args.min_selected_assets or 0)):
        raise ValueError("--candidate-domain-max-items must be at least --min-selected-assets")

    if not math.isfinite(args.lower_bound) or not 0 <= args.lower_bound <= 1:
        raise ValueError("--lower-bound must be finite and between 0 and 1")
    if not math.isfinite(args.upper_bound) or args.upper_bound <= 0:
        raise ValueError("--upper-bound must be finite and positive")
    if args.lower_bound > args.upper_bound:
        raise ValueError("--lower-bound must not exceed --upper-bound")
    if args.risk_free_rate != 0.0:
        raise ValueError("--risk-free-rate must be 0.0")
    _parse_sector_constraints(args.sector_min, args.sector_max)


def _build_reduction_policy(args: argparse.Namespace, asset_count: int) -> ExperimentReductionPolicy:
    from .inputs import default_reduction_policy

    base = default_reduction_policy(
        asset_count,
        max_reduction_rounds=args.max_reduction_rounds,
        min_selected_assets=args.min_selected_assets if args.max_reduction_rounds else None,
    )
    overrides = {name: getattr(args, name) for name in _REDUCTION_OPTION_NAMES if getattr(args, name) is not None}
    return replace(base, **overrides)


def _asset_selection_from_args(args: argparse.Namespace) -> tuple[list[str] | None, int | None]:
    if args.explicit_tickers is not None:
        return [ticker.strip() for ticker in args.explicit_tickers.split(",")], None
    return None, args.asset_count if args.asset_count is not None else 50


def _mis_kwargs(args: argparse.Namespace) -> dict:
    return {name: getattr(args, name, None) for name in ("mis_solver_id", *DWAVE_OPTIONS)}


def _resolved_config_from_args(args: argparse.Namespace) -> ExperimentConfig:
    """Resolve replay settings without loading the input dataset or running solvers."""
    tickers, count = _asset_selection_from_args(args)
    policy = _build_reduction_policy(args, len(tickers) if tickers is not None else count)
    from .execution import (
        _build_classical_solve_options,
        _build_mis_execution_options,
        _build_resolved_run_config,
    )

    mis = _build_mis_execution_options(rounds=policy.max_reduction_rounds, **_mis_kwargs(args))
    classical = _build_classical_solve_options(
        classical_solver_id=args.classical_solver_id,
        classical_time_limit_seconds=args.classical_time_limit_seconds,
        model_export_enabled=args.model_export, model_export_path=args.model_export_path,
    )
    return _build_resolved_run_config(
        args.run_id, reduction_policy=policy, mis_solver_id=args.mis_solver_id,
        mis_execution=mis, classical_solve=classical,
    )


def _graph_policy_from_args(args: argparse.Namespace) -> SharpeGraphPolicy:
    from .graph_policy import default_sharpe_graph_policy

    return default_sharpe_graph_policy(
        edge_mode=args.edge_mode,
        correlation_threshold=0.80 if args.correlation_threshold is None else args.correlation_threshold,
        near_duplicate_max_return_diff=(
            0.15 if args.near_duplicate_max_return_diff is None else args.near_duplicate_max_return_diff
        ),
        near_duplicate_max_variance_diff=(
            0.15 if args.near_duplicate_max_variance_diff is None else args.near_duplicate_max_variance_diff
        ),
        clique_max_distance=args.clique_max_distance,
        clique_max_size=args.clique_max_size,
    )


def run(args: argparse.Namespace) -> int:
    """Execute a validated Sharpe run and print the artifact directory."""
    explicit_tickers, effective_asset_count = _asset_selection_from_args(args)
    sector_constraints = _parse_sector_constraints(args.sector_min, args.sector_max)
    graph_policy = _graph_policy_from_args(args)
    reduction_policy = _build_reduction_policy(
        args, len(explicit_tickers) if explicit_tickers is not None else effective_asset_count,
    )

    from .execution import run_sharpe_portfolio_experiment

    run = run_sharpe_portfolio_experiment(
        args.run_id,
        csv_path=args.csv_path,
        asset_count=effective_asset_count,
        explicit_tickers=explicit_tickers,
        start_date=args.start_date,
        end_date=args.end_date,
        return_convention=args.return_convention,
        annualization_factor=args.annualization_factor,
        risk_free_rate=args.risk_free_rate,
        upper_bound=args.upper_bound,
        lower_bound=args.lower_bound,
        sector_constraints=sector_constraints,
        max_positions=args.max_selected_assets,
        min_selected_assets=args.min_selected_assets,
        graph_policy=graph_policy,
        classical_solver_id=args.classical_solver_id,
        classical_time_limit_seconds=args.classical_time_limit_seconds,
        **_mis_kwargs(args),
        reduction_policy=reduction_policy,
        model_export_enabled=args.model_export,
        model_export_path=args.model_export_path,
        output_root=args.output_root,
        selection_order=args.selection_order,
        random_seed=args.random_seed,
        command_line=args.command_line,
    )
    print(run.run_directory)
    return 0
