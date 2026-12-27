"""Internal Audit's instance and graph controls."""

from qreduce.experiments._instance_cli import add_instance_options, execute_instance


def add_run_options(groups, solver):
    """Register Internal Audit's options."""
    add_instance_options(groups)
    groups["graph"].add_argument(
        "--overlap-threshold",
        type=float,
        default=0.5,
        help="Minimum Jaccard overlap for redundant interventions (fraction in (0, 1]; default: 0.5).",
    )


def validate(args):
    """Resolve the graph policy before opening the input file."""
    from .graph_policy import InternalAuditGraphPolicy

    args.policy = InternalAuditGraphPolicy(args.overlap_threshold)


def run(args):
    """Execute the selected Internal Audit instance."""
    from .run import run as execute

    del args.overlap_threshold
    return execute_instance(execute, args)
