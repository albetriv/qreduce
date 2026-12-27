"""Repository-internal mean-variance portfolio experiment domain.

The unified entry point for running experiments is `run_portfolio_experiment`.
The execution mode is controlled by the `reduction_policy` parameter:

- `max_reduction_rounds=0`: Classical-only baseline
- `max_reduction_rounds=1`: Single reduction round (default)
- `max_reduction_rounds>1`: Multi-round reduction
"""

from importlib import import_module

_EXPORTS = {
    "constants": ("DEFAULT_PORTFOLIO_OUTPUT_ROOT", "UNIFIED_EXPERIMENT_ID"),
    "adapter": ("MeanVariancePortfolioAdapter",),
    "analysis": (
        "PortfolioSolutionAnalysis",
        "SyntheticPortfolioAnalysis",
        "load_multi_round_correlation_data",
        "load_portfolio_solution_analysis",
        "load_synthetic_portfolio_analysis",
    ),
    "execution": ("run_portfolio_experiment",),
    "generator": ("default_generation_policy",),
    "inputs": (
        "SyntheticPortfolioInputs",
        "build_synthetic_portfolio_inputs",
        "default_graph_policy",
        "default_reduction_policy",
    ),
    "models": (
        "PortfolioGraphPolicy",
        "PortfolioProblem",
        "PortfolioResidualProblem",
        "PortfolioVariableMapping",
        "SyntheticPortfolioGenerationPolicy",
    ),
}
_MODULE_BY_NAME = {name: module for module, names in _EXPORTS.items() for name in names}
__all__ = [name for name in sorted(_MODULE_BY_NAME)]


def __getattr__(name: str):
    """Keep package imports lightweight until a domain feature is requested."""
    if name not in _MODULE_BY_NAME:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f".{_MODULE_BY_NAME[name]}", __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
