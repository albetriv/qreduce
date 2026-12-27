"""Facility Location's instance and graph controls."""

from qreduce.experiments._instance_cli import add_instance_options, execute_instance

_GRAPH_OPTIONS = {
    "alpha": (0.5, "Weight on facility usefulness versus cost (fraction in [0, 1])"),
    "epsilon": (0.01, "Positive graph-weight floor (fraction in (0, 1])"),
    "profile_fraction": (
        0.5,
        "Customer fraction used to build facility profiles (in (0, 1])",
    ),
    "overlap_threshold": (0.5, "Minimum profile overlap (fraction in [0, 1])"),
    "capacity_difference": (
        0.25,
        "Maximum relative capacity difference (fraction in [0, 1])",
    ),
}


def add_run_options(groups, solver):
    """Register Facility Location's options."""
    add_instance_options(groups)
    for name, (default, description) in _GRAPH_OPTIONS.items():
        groups["graph"].add_argument(
            f"--{name.replace('_', '-')}",
            type=float,
            default=default,
            help=f"{description}; default: {default}.",
        )


def validate(args):
    """Resolve the graph policy before opening the input file."""
    from .graph_policy import FacilityLocationGraphPolicy

    args.policy = FacilityLocationGraphPolicy(
        **{name: getattr(args, name) for name in _GRAPH_OPTIONS}
    )


def run(args):
    """Execute the selected Facility Location instance."""
    from .run import run as execute

    for name in _GRAPH_OPTIONS:
        delattr(args, name)
    return execute_instance(execute, args)
