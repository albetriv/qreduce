"""Shared, action-scoped CLI for the repository experiments."""

import argparse
import sys
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path

from qreduce.experiments.mis_options import (
    DWAVE,
    DWAVE_OPTIONS,
    EMBEDDING_PROFILES,
    validate_local_mis,
)
from qreduce.solving.solver_ids import BuiltinMISSolverId

_ACTIONS = ("run", "catalog-runs")
_REMOTE_ACTIONS = ("preflight", "recover", "cancel")
_REMOTE_SOLVERS = ("ibm_cloud_qpu", "pasqal_cloud_emulator", "aws_braket_hybrid")
_PROVIDERS = {"recover": ("braket", "ibm", "pasqal"), "cancel": ("braket",)}
_RECOVERY_POLICIES = ("fail", "retry_with_larger_domain")
_ACTION_HELP = {
    "run": "Run the experiment, including classical solve, post-check and publication.",
    "catalog-runs": "Read existing runs and publish the UIX run catalog.",
    "catalog-instances": "Index local instance files for UIX.",
    "preflight": "Validate a Braket configuration without submitting a job.",
    "recover": "Read or reconcile an existing remote job; never submit one.",
    "cancel": "Cancel an identified Braket job.",
}


@dataclass(frozen=True)
class Family:
    """Capabilities and model-specific defaults used by the shared command."""

    description: str
    instances: bool = False
    remote: bool = False
    domain_minimum: str = "1"
    domain_maximum: str = "the instance size"
    runtime: int = 60
    example_input: str = ""

    @property
    def actions(self) -> tuple[str, ...]:
        """List available actions."""
        return (
            _ACTIONS
            + (("catalog-instances",) if self.instances else ())
            + (_REMOTE_ACTIONS if self.remote else ())
        )

    @property
    def solvers(self) -> tuple[str, ...]:
        """List supported MIS backends."""
        return tuple(s.value for s in BuiltinMISSolverId) if self.remote else (DWAVE,)


FAMILIES = {
    "portfolio_mv": Family(
        "Synthetic mean-variance portfolio",
        remote=True,
        domain_maximum="60% of assets (at least 3)",
        example_input="--asset-count 12",
    ),
    "portfolio_sr": Family(
        "Maximum Sharpe-ratio portfolio",
        domain_minimum="the greater of 1 and the minimum selection",
        domain_maximum="60% of assets (at least the domain minimum)",
        runtime=120,
        example_input="--asset-count 12",
    ),
    "facility_location": Family(
        "Capacitated facility location",
        instances=True,
        example_input="--instance data/benchmarks/or_library/capacitated_facility_location/cap41.txt",
    ),
    "internal_audit": Family(
        "Internal audit planning",
        instances=True,
        example_input="--instance data/benchmarks/or_library/set_covering/scp41.txt",
    ),
}


class _HiddenOptions:
    """Keep namespace defaults without exposing or accepting unavailable options."""

    def __init__(self, parser):
        self.parser = parser

    def add_argument(self, flag, **kwargs):
        dest = kwargs.get("dest", flag[2:].replace("-", "_"))
        default = kwargs.get(
            "default",
            kwargs.get("action") == "store_false"
            if kwargs.get("action") in {"store_true", "store_false"}
            else None,
        )
        self.parser.set_defaults(**{dest: default})


def _action_option(parser, family):
    parser.add_argument(
        "--action",
        choices=family.actions,
        default="run",
        help="Operation to perform (default: run).",
    )


def _parser(name, family, *, overview=False):
    prog = f"python -m qreduce.experiments.{name}"
    epilog = None
    if overview:
        sample = f"{prog} --action run --run-id example {family.example_input}"
        lines = [
            *(f"  {key}: {_ACTION_HELP[key]}" for key in family.actions),
            "",
            f"MIS solvers: {', '.join(family.solvers)} (explicit selection for reduction).",
            "Classical solvers: scip (default), cplex.",
            "Default: classical baseline. Reduction requires --max-reduction-rounds > 0 and --mis-solver-id.",
            "",
            "Examples:",
            f"  {sample}",
            f"  {sample} --max-reduction-rounds 1 --mis-solver-id {DWAVE}",
            f"  {prog} --action catalog-runs",
            "",
            "Contextual help:",
            f"  {prog} --action catalog-runs --help",
            f"  {prog} --action run --mis-solver-id {DWAVE} --help",
        ]
        if family.remote:
            lines.append(f"  {prog} --action recover --provider ibm --help")
        epilog = "\n".join(lines)
    parser = argparse.ArgumentParser(
        prog=prog,
        usage=f"%(prog)s [--action {{{','.join(family.actions)}}}] [options]"
        if overview
        else None,
        description=family.description,
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    _action_option(parser.add_argument_group("Operation"), family)
    return parser


def _output_option(group, root):
    group.add_argument(
        "--output-root",
        default=root,
        metavar="DIR",
        help=f"Root directory for run artifacts (default: {root}).",
    )


def _logging_option(group):
    group.add_argument(
        "--log-config",
        metavar="YAML",
        help="Logging configuration path; otherwise QREDUCE_LOG_CONFIG, then the repository default.",
    )


def _catalog_options(parser, name, family, action, root):
    group = parser.add_argument_group("Catalog")
    instances = action == "catalog-instances"
    if instances:
        group.add_argument(
            "--repository-root",
            type=Path,
            default=Path("."),
            metavar="DIR",
            help="Root containing the local instance data (default: current directory).",
        )
    else:
        _output_option(group, root)
    filename = (
        f"{name}_{'instances' if instances else 'runs'}.js"
        if family.instances
        else "run_catalog.js"
    )
    group.add_argument(
        "--catalog",
        type=Path,
        metavar="PATH",
        help=f"Destination UIX catalog (default: {root}/{filename}).",
    )
    parser.set_defaults(catalog_filename=filename, catalog_root=root)


def _run_options(parser, family, root, action, solver):
    general = parser.add_argument_group("General")
    if action == "preflight":
        parser.set_defaults(run_id=None, output_root=root)
    else:
        general.add_argument(
            "--run-id",
            required=True,
            help="Unique run identifier (one path component).",
        )
        _output_option(general, root)
    _logging_option(general)
    groups = {
        key: parser.add_argument_group(title)
        for key, title in (
            ("input", "Input data"),
            ("model", "Model"),
            ("graph", "Graph"),
            ("reduction", "Reduction"),
            ("mis", "MIS solver"),
            ("classical", "Classical solver"),
            ("recovery", "Internal reduction recovery"),
            ("certification", "Lean certification"),
            ("export", "Model export"),
            ("remote", "Remote operations"),
        )
    }
    if action != "run":
        groups["certification"] = _HiddenOptions(parser)
    if action == "preflight":
        groups["export"] = _HiddenOptions(parser)
    red = groups["reduction"]
    red.add_argument(
        "--max-reduction-rounds",
        type=int,
        default=0,
        help="Maximum rounds (integer >= 0; default: 0, classical baseline). Use 1 or more with --mis-solver-id.",
    )
    red.add_argument(
        "--candidate-domain-min-items",
        type=int,
        help=f"Minimum candidate-domain size (integer >= 0; default: {family.domain_minimum}).",
    )
    red.add_argument(
        "--candidate-domain-max-items",
        type=int,
        help=f"Maximum candidate-domain size (integer >= minimum; default: {family.domain_maximum.replace('%', '%%')}).",
    )
    red.add_argument(
        "--num-source-mis-candidates",
        type=int,
        help="Number of source MIS candidates considered (positive integer; default: 1).",
    )
    red.add_argument(
        "--min-reduction-ratio",
        type=float,
        help="Minimum reduction as a fraction in [0, 1] (default: 0.1).",
    )
    red.add_argument(
        "--target-binary-variables",
        type=int,
        help=f"Target residual binary count (integer >= 0; default: {1 if family.instances else 3}).",
    )
    red.add_argument(
        "--max-end-to-end-runtime-seconds",
        type=float,
        help=f"Pipeline limit in seconds (finite, >= 0; 0 is unlimited; default: {family.runtime}).",
    )
    if action == "recover":
        parser.set_defaults(mis_solver_id="aws_braket_hybrid")
    else:
        groups["mis"].add_argument(
            "--mis-solver-id",
            choices=("aws_braket_hybrid",) if action == "preflight" else family.solvers,
            required=action == "preflight",
            help="Explicit MIS backend; required with reduction, not allowed in a baseline.",
        )
    if action == "run" and solver in (None, DWAVE):
        mis = groups["mis"]
        mis.add_argument(
            "--mis-num-reads",
            type=int,
            help="D-Wave reads (positive integer; default: 1).",
        )
        mis.add_argument(
            "--mis-num-sweeps",
            type=int,
            help="D-Wave sweeps (positive integer; default: sampler default).",
        )
        mis.add_argument(
            "--mis-embedding-profile",
            choices=EMBEDDING_PROFILES,
            help="D-Wave local topology (default: none).",
        )
        mis.add_argument(
            "--mis-chain-strength",
            type=float,
            help="Positive finite D-Wave chain strength; requires Pegasus/Zephyr embedding. Defaults to 0.375 times the effective edge penalty.",
        )
    else:
        parser.set_defaults(**dict.fromkeys(DWAVE_OPTIONS))
    classical = groups["classical"]
    classical.add_argument(
        "--classical-solver-id",
        choices=("scip", "cplex"),
        default="scip",
        help="Classical backend (default: scip).",
    )
    classical.add_argument(
        "--classical-time-limit-seconds",
        type=float,
        help="Time limit per classical solve in seconds (finite, >= 0; 0 is unlimited; default: 60).",
    )
    recovery = groups["recovery"]
    for reason in ("domain-too-small", "infeasible"):
        recovery.add_argument(
            f"--recovery-policy-on-{reason}",
            choices=_RECOVERY_POLICIES,
            help=f"Policy when reduction yields {reason.replace('-', ' ')} (default: fail; retry requires active reduction).",
        )
    recovery.add_argument(
        "--max-recovery-attempts",
        type=int,
        help="Maximum retries (integer >= 0; default: 0; positive requires a retry policy).",
    )
    groups["export"].add_argument(
        "--model-export",
        action="store_true",
        help="Write the classical model (default: disabled).",
    )
    groups["export"].add_argument(
        "--model-export-path",
        metavar="PATH",
        help="New .lp or .mps path; requires --model-export. Default: residual_model.lp in the run directory.",
    )
    if (
        family.remote
        and action == "run"
        and (solver is None or solver in _REMOTE_SOLVERS)
    ):
        groups["remote"].add_argument(
            "--confirm-remote-submit",
            action="store_true",
            help="Authorize a new remote submission (including Braket budget). Required for remote runs only; never saved in a favorite.",
        )
    else:
        parser.set_defaults(confirm_remote_submit=False)
    return groups


def _validate_run(args, family):
    from qreduce.config import validate_timeout_value

    values = vars(args)
    for name, minimum in (
        ("max_reduction_rounds", 0),
        ("candidate_domain_min_items", 0),
        ("candidate_domain_max_items", 0),
        ("num_source_mis_candidates", 1),
        ("target_binary_variables", 0),
        ("max_recovery_attempts", 0),
    ):
        if values[name] is not None and values[name] < minimum:
            raise ValueError(
                f"--{name.replace('_', '-')} must be an integer >= {minimum}."
            )
    validate_local_mis(
        args.max_reduction_rounds,
        args.mis_solver_id,
        supported=family.solvers,
        **{name: values[name] for name in DWAVE_OPTIONS},
    )
    for name in ("max_end_to_end_runtime_seconds", "classical_time_limit_seconds"):
        if values[name] is not None and (
            error := validate_timeout_value(values[name], f"--{name.replace('_', '-')}")
        ):
            raise ValueError(error)
    low, high = args.candidate_domain_min_items, args.candidate_domain_max_items
    if low is not None and high is not None and low > high:
        raise ValueError(
            "--candidate-domain-min-items cannot exceed --candidate-domain-max-items."
        )
    if args.min_reduction_ratio is not None and not 0 <= args.min_reduction_ratio <= 1:
        raise ValueError("--min-reduction-ratio must be in [0, 1].")
    retry = "retry_with_larger_domain" in (
        args.recovery_policy_on_domain_too_small,
        args.recovery_policy_on_infeasible,
    )
    if (retry or args.max_recovery_attempts) and not args.max_reduction_rounds:
        raise ValueError("Internal recovery requires active reduction.")
    if args.max_recovery_attempts and not retry:
        raise ValueError(
            "--max-recovery-attempts > 0 requires at least one retry policy."
        )
    if args.model_export_path is not None:
        if not args.model_export:
            raise ValueError("--model-export-path requires --model-export.")
        if Path(args.model_export_path).suffix.lower() not in {".lp", ".mps"}:
            raise ValueError("--model-export-path must name an .lp or .mps file.")
    remote = args.mis_solver_id in _REMOTE_SOLVERS
    if args.action != "run" and args.max_reduction_rounds == 0:
        raise ValueError(f"--action {args.action} requires active reduction.")
    if args.action == "run" and remote and not args.confirm_remote_submit:
        raise ValueError("A remote run requires --confirm-remote-submit.")
    if args.confirm_remote_submit and not remote:
        raise ValueError("--confirm-remote-submit is only allowed in a remote run.")


def _catalog(name, args):
    family = FAMILIES[name]
    module = import_module(
        f"qreduce.experiments.{name}.{'catalog' if family.instances else 'run_catalog'}"
    )
    destination = args.catalog or Path(args.catalog_root) / args.catalog_filename
    if args.action == "catalog-instances":
        count = module.write_instance_catalog(args.repository_root, destination)
    else:
        writer = module.write_run_catalog if family.instances else module.write_catalog
        count, skipped = writer(Path(args.output_root), destination)
        for message in skipped:
            print(f"Skipped {message}", file=sys.stderr)
    print(f"{destination}: {count} entries")
    return 0


def _usage(family, action, solver, provider):
    """Show mandatory arguments for the selected operation, not all optional flags."""
    lines = ["%(prog)s", "[--action run]" if action == "run" else f"--action {action}"]
    if action in _PROVIDERS:
        choices = _PROVIDERS[action]
        if provider not in choices:
            return f"%(prog)s --action {action} --provider {{{','.join(choices)}}} [options]"
        lines[-1] += f" --provider {provider}"
    if action == "run" or (action in _PROVIDERS and provider in ("ibm", "braket")):
        lines[-1] += " --run-id RUN_ID"
    if action == "run" and family.instances:
        lines[-1] += " --instance PATH"
    if action == "preflight":
        solver = "aws_braket_hybrid"
    if action == "preflight" or (action == "run" and solver in family.solvers):
        lines.append(f"--max-reduction-rounds N --mis-solver-id {solver}")
    if action == "run" and solver in _REMOTE_SOLVERS:
        lines.append("--confirm-remote-submit")
    if action == "run" and solver == "ibm_cloud_qpu":
        lines.append("--ibm-device DEVICE --ibm-qaoa-maxiter N")
    if action == "run" and solver == "pasqal_cloud_emulator":
        lines.append("--pasqal-emulator-service emu_free")
    if action == "run" and solver == "pasqal_local":
        lines.append("--max-end-to-end-runtime-seconds 0")
    if action == "recover" and provider == "pasqal":
        lines.append(
            "(--pasqal-reference PATH | --pasqal-batch-id ID --pasqal-project-id ID)"
        )
    if (action in _PROVIDERS and provider == "braket") or (
        action in ("run", "preflight") and solver == "aws_braket_hybrid"
    ):
        lines.extend(
            [
                "--braket-device-arn ARN --braket-region REGION",
                "--braket-remote-runtime-seconds SECONDS",
            ]
        )
        if action == "cancel":
            lines.append("--braket-round-index INDEX")
        else:
            if action == "recover":
                lines.append("--max-reduction-rounds N")
            lines.extend(
                [
                    "--asset-count N --braket-local-wait-seconds SECONDS",
                    "--braket-reps N --braket-max-evaluations N",
                    "--braket-evaluation-shots N --braket-final-shots N",
                ]
            )
    return "\n  ".join(lines) + " [options]"


def _parse(name, argv):
    family = FAMILIES[name]
    root = f"outputs/{name}"
    probe = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    _action_option(probe, family)
    probe.add_argument("--mis-solver-id")
    probe.add_argument("--provider")
    selectors, _ = probe.parse_known_args(argv)
    action, solver, provider = (
        selectors.action,
        selectors.mis_solver_id,
        selectors.provider,
    )
    help_requested = any(arg in ("-h", "--help") for arg in argv)
    overview = bool(argv) and set(argv) <= {"-h", "--help"}
    parser = _parser(name, family, overview=overview)
    handler = None
    if not overview:
        if action.startswith("catalog-"):
            _catalog_options(parser, name, family, action, root)
        else:
            handler = import_module(f"qreduce.experiments.{name}._cli")
            if action in _PROVIDERS:
                parser.add_argument(
                    "--provider",
                    choices=_PROVIDERS[action],
                    required=True,
                    help="Remote provider owning the existing job.",
                )
                if action == "recover" and provider == "braket":
                    groups = _run_options(
                        parser, family, root, action, "aws_braket_hybrid"
                    )
                    handler.add_run_options(groups, "aws_braket_hybrid")
                else:
                    _logging_option(parser)
                handler.add_remote_options(parser, action, provider)
            else:
                # Show all backends for generic help, but reject unselected backend flags.
                if (
                    family.remote
                    and action == "run"
                    and solver is None
                    and not help_requested
                ):
                    solver = ""
                groups = _run_options(parser, family, root, action, solver)
                handler.add_run_options(
                    groups, "aws_braket_hybrid" if action == "preflight" else solver
                )
        parser.usage = _usage(family, action, solver, provider)
    args = parser.parse_args(argv)
    try:
        if getattr(args, "run_id", None) is not None and (
            not args.run_id.strip()
            or args.run_id in (".", "..")
            or Path(args.run_id).name != args.run_id
        ):
            raise ValueError("--run-id must be a nonblank single path component.")
        if action in ("run", "preflight") or (
            action == "recover" and provider == "braket"
        ):
            _validate_run(args, family)
        if handler and hasattr(handler, "validate"):
            handler.validate(args)
    except ValueError as exc:
        parser.error(str(exc))
    return args, handler


def parse_args(name: str, argv: list[str] | None = None) -> argparse.Namespace:
    """Validate command arguments without executing the selected action."""
    return _parse(name, sys.argv[1:] if argv is None else argv)[0]


def main(name: str, argv: list[str] | None = None) -> int:
    """Dispatch a validated action; help and catalogs never initialize backends."""
    args, handler = _parse(name, sys.argv[1:] if argv is None else argv)
    try:
        if handler is None:
            return _catalog(name, args)
        from qreduce.experiments._cli_logging import log_run_command
        from qreduce.logging_config import configure_logging, get_default_config_path

        if configure_logging(args.log_config) is None and (
            default := get_default_config_path()
        ):
            configure_logging(default)
        args.command_line = (
            log_run_command(args.run_id)
            if args.action == "run" and argv is None
            else None
        )
        if args.action in _PROVIDERS:
            return handler.remote(args)
        return handler.run(args)
    except Exception as exc:  # noqa: BLE001 - command boundary for runtime/IO errors.
        print(f"Error: {exc}", file=sys.stderr)
        return 1
