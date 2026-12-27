"""Shared options and execution bridge for local instance experiments."""

import sys


def add_instance_options(groups):
    """Register the input and controls common to both instance families."""
    groups["input"].add_argument(
        "--instance",
        required=True,
        metavar="PATH",
        help="Local OR-Library instance file (required).",
    )
    groups["model"].add_argument(
        "--seed",
        type=int,
        default=7,
        help="Integer seed shared by MIS and classical solving (default: 7).",
    )
    groups["reduction"].add_argument(
        "--protect-all",
        action="store_true",
        help="Protect every item from exclusion (default: disabled).",
    )


def execute_instance(execute, args):
    """Run with a validated graph policy and translate the persisted status."""
    options = vars(args).copy()
    for name in ("action", "log_config", "confirm_remote_submit"):
        options.pop(name)
    for name in (
        "candidate_domain_min_items",
        "num_source_mis_candidates",
        "min_reduction_ratio",
        "target_binary_variables",
        "recovery_policy_on_domain_too_small",
        "recovery_policy_on_infeasible",
        "max_recovery_attempts",
    ):
        if options[name] is None:
            del options[name]
    result = execute(**options)
    record = result.result.run_result
    print(result.run_directory)
    print(record.run_status.value)
    if record.run_status.value not in {"success", "partial_success"}:
        if record.diagnostic_message:
            print(record.diagnostic_message, file=sys.stderr)
        return 1
    return 0
