"""Portfolio Sharpe Ratio experiment with real S&P500 data.

This experiment demonstrates QReduce domain reduction on a maximum Sharpe ratio
portfolio optimization problem using real market data from the S&P500 index.

Key features:
- Real historical price data from S&P500 components
- Continuous weights calculated by classical solver (no binary allocation encoding)
- Sharpe ratio as the single financial objective
- Sector diversification via hard constraints (not MWIS penalties)
- Optional cardinality constraint (maximum number of positions)
- MWIS auxiliary problem for domain reduction (distinct from financial objective)

The experiment follows the transformation approach:
    maximize SR(x) = (mu^T * x) / sqrt(x^T * Sigma * x)

Transformed to a convex QP:
    minimize x_scaled^T * Sigma * x_scaled
    subject to mu^T * x_scaled = 1
"""

from importlib import import_module

_EXPORTS = {
    "adapter": ("SharpePortfolioAdapter",),
    "datasets": ("SP500Dataset", "load_sp500_prices"),
    "execution": (
        "run_sharpe_portfolio_experiment",
        "run_sharpe_portfolio_from_inputs",
    ),
    "inputs": (
        "SharpePortfolioInputs",
        "build_sharpe_portfolio_inputs",
        "default_graph_policy_for_sharpe",
    ),
    "models": (
        "ReturnConvention",
        "SectorConstraints",
        "SharpeGraphPolicy",
        "SharpePortfolioProblem",
        "TransformedSharpeProblem",
    ),
}
_MODULE_BY_NAME = {name: module for module, names in _EXPORTS.items() for name in names}
__all__ = [name for name in sorted(_MODULE_BY_NAME)]


def __getattr__(name: str):
    """Load domain exports on demand, leaving CLI help independent of solvers and NumPy."""
    if name not in _MODULE_BY_NAME:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f".{_MODULE_BY_NAME[name]}", __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
