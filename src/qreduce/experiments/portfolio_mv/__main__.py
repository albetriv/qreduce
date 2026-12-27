"""Unified CLI for synthetic portfolio mean-variance experiments.

Usage:
    poetry run python -m qreduce.experiments.portfolio_mv --run-id <id> [options]

The execution mode is controlled by --max-reduction-rounds:
    0: Classical-only baseline (no MIS, no reduction)
    1: Single reduction round (default)
   >1: Iterative reduction with optional recovery
"""

import argparse
import json
import sys
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

from qreduce.config import validate_chain_strength, validate_timeout_value
from qreduce.experiments._cli_logging import log_run_command
from qreduce.experiments.configuration import ExperimentReductionPolicy
from qreduce.experiments.ibm_options import (
    IBM_QPU_DEFAULT_WAIT_SECONDS,
    validate_ibm_options,
)
from qreduce.experiments.portfolio_mv.certification.quality import QualityRequest
from qreduce.experiments.portfolio_mv.execution import (
    DEFAULT_PORTFOLIO_OUTPUT_ROOT,
    run_portfolio_experiment,
)
from qreduce.experiments.portfolio_mv.generator import default_generation_policy
from qreduce.experiments.portfolio_mv.inputs import (
    default_graph_policy,
    default_reduction_policy,
)
from qreduce.experiments.runner import ibm_qpu_journal_path
from qreduce.logging_config import (
    LoggingConfigError,
    configure_logging,
    get_default_config_path,
)
from qreduce.status import RunStatus

# Valid recovery policy values from the configuration validator
_VALID_RECOVERY_POLICIES = ("fail", "retry_with_larger_domain")


def _build_parser(*, braket: bool = False) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="portfolio_mv braket" if braket else None,
        description="Run a synthetic portfolio QReduce experiment.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
        epilog="""
Examples:
  # Single-pass (default)
  python -m qreduce.experiments.portfolio_mv --run-id run001

  # Classical-only baseline
  python -m qreduce.experiments.portfolio_mv --run-id baseline001 --max-reduction-rounds 0

  # Multi-round with 3 rounds
  python -m qreduce.experiments.portfolio_mv --run-id multi001 --max-reduction-rounds 3

  # With custom risk aversion coefficient
  python -m qreduce.experiments.portfolio_mv --run-id ra_high \\
      --risk-aversion 2.5

  # Multi-round with recovery on infeasibility
  python -m qreduce.experiments.portfolio_mv --run-id recovery001 \\
      --max-reduction-rounds 3 \\
      --recovery-policy-on-infeasible retry_with_larger_domain \\
      --max-recovery-attempts 2

  # With positive minimum investment and cardinality constraints
  python -m qreduce.experiments.portfolio_mv --run-id cardinality001 \\
      --lower-bound 0.05 --upper-bound 0.30 \\
      --min-selected-assets 5 --max-selected-assets 10

  # Exact cardinality (select exactly 8 assets)
  python -m qreduce.experiments.portfolio_mv --run-id exact001 \\
      --min-selected-assets 8 --max-selected-assets 8

  # Read the result of a previously submitted IBM QPU job (no submission)
  python -m qreduce.experiments.portfolio_mv recover-ibm --run-id ibm001
""",
    )

    # Required arguments
    parser.add_argument(
        "--run-id",
        required=True,
        help="Unique run identifier used under the experiment output directory.",
    )

    # Logging configuration
    parser.add_argument(
        "--log-config",
        metavar="PATH",
        help="Path to YAML logging configuration file. "
        "Overrides QREDUCE_LOG_CONFIG environment variable. "
        "If not specified and env var is unset, uses repository default if available.",
    )

    # Output and export
    parser.add_argument(
        "--output-root",
        default=DEFAULT_PORTFOLIO_OUTPUT_ROOT,
        help=f"Root directory for experiment artifacts. Default: {DEFAULT_PORTFOLIO_OUTPUT_ROOT}",
    )
    parser.add_argument(
        "--model-export",
        action="store_true",
        help="Export the residual model.",
    )
    parser.add_argument(
        "--model-export-path",
        help="Optional .lp or .mps export file path.",
    )

    # Generation options
    gen_group = parser.add_argument_group("Generation options")
    gen_group.add_argument(
        "--asset-count",
        type=int,
        default=None if braket else 30,
        help="Number of synthetic portfolio assets (at least 6). "
        + ("Required for Braket preflight, submit and recover." if braket else "Default: 30."),
    )
    gen_group.add_argument(
        "--risk-aversion",
        type=float,
        default=1.0,
        help="Risk aversion coefficient for the mean-variance objective. "
        "Controls the trade-off between expected return and variance. "
        "Must be finite and strictly positive. Default: 1.0.",
    )
    gen_group.add_argument(
        "--generation-seed",
        type=int,
        default=42,
        help="Random seed for generation policy. Default: 42.",
    )
    gen_group.add_argument(
        "--observation-count",
        type=int,
        help="Simulated trading sessions. Default: max(100, 10 * asset_count).",
    )

    # Investment bounds and cardinality options
    bounds_group = parser.add_argument_group("Investment bounds and cardinality options")
    bounds_group.add_argument(
        "--lower-bound",
        type=float,
        default=0.0,
        help="Minimum investment per selected asset (conditional on delta=1). Default: 0.0.",
    )
    bounds_group.add_argument(
        "--upper-bound",
        type=float,
        default=0.7,
        help="Maximum investment per selected asset (conditional on delta=1). Default: 0.7.",
    )
    bounds_group.add_argument(
        "--min-selected-assets",
        type=int,
        help="Minimum number of assets to select (cardinality constraint). Optional.",
    )
    bounds_group.add_argument(
        "--max-selected-assets",
        type=int,
        help="Maximum number of assets to select (cardinality constraint). Optional.",
    )

    # Graph options
    graph_group = parser.add_argument_group("Graph options")
    graph_group.add_argument(
        "--graph-edge-mode",
        choices=("correlation_only", "near_duplicate"),
        default="near_duplicate",
        help="Graph edge semantics. Default: near_duplicate.",
    )
    graph_group.add_argument(
        "--correlation-threshold",
        type=float,
        default=0.90,
        help="Absolute correlation threshold for edges. Default: 0.90.",
    )
    graph_group.add_argument(
        "--near-duplicate-max-relative-return-difference",
        type=float,
        default=0.10,
        help="Max relative return difference for near_duplicate edges. Default: 0.10.",
    )
    graph_group.add_argument(
        "--near-duplicate-max-relative-variance-difference",
        type=float,
        default=0.10,
        help="Max relative variance difference for near_duplicate edges. Default: 0.10.",
    )

    # Solver options
    solver_group = parser.add_argument_group("Solver options")
    solver_group.add_argument(
        "--mis-solver-id",
        choices=(
            "dwave_simulated_annealing", "pasqal_local", "pasqal_cloud_emulator",
            "ibm_local_simulator", "ibm_cloud_qpu", "aws_braket_hybrid",
        ),
        default="aws_braket_hybrid" if braket else None,
        help="Required for active reduction. For AWS Braket use the 'braket' subcommand.",
    )
    solver_group.add_argument(
        "--classical-solver-id",
        choices=("cplex", "scip"),
        default="scip",
        help="Classical solver ID. Default: scip.",
    )
    solver_group.add_argument(
        "--classical-time-limit-seconds",
        type=float,
        help="Maximum time per classical solve invocation in seconds. "
        "A value of 0 means no per-solve limit (solver runs until completion "
        "or exhaustion of the pipeline time limit). Default: 60.0.",
    )
    solver_group.add_argument("--ibm-shots", type=int, help="IBM shots (default: Aer 100, QPU 1024).")
    solver_group.add_argument("--ibm-seed", type=int, help="IBM Aer simulator seed (default: 17).")
    solver_group.add_argument("--ibm-qaoa-reps", type=int, help="IBM QAOA depth (default: 2).")
    solver_group.add_argument("--ibm-qaoa-maxiter", type=int, help="Positive IBM optimizer iteration limit (required for QPU; Aer default: 100).")
    solver_group.add_argument("--ibm-device", help="Explicit IBM Runtime device (required for ibm_cloud_qpu).")
    solver_group.add_argument(
        "--ibm-wait-timeout-seconds", type=float,
        help=f"Local IBM QPU execution timeout; 0 disables this limit but not the pipeline time limit. "
             f"Default: {IBM_QPU_DEFAULT_WAIT_SECONDS:g}s. Timeout does not cancel a remote job.",
    )
    solver_group.add_argument("--pasqal-shots", type=int, help="Pasqal local/cloud shots (default: 100).")
    solver_group.add_argument(
        "--pasqal-emulator-service",
        choices=("emu_free",),
        default=None,
        help=(
            "Cloud emulator service for pasqal_cloud_emulator. "
            "Currently only 'emu_free' is supported. "
            "Requires --mis-solver-id=pasqal_cloud_emulator. "
            "EMU_FREE does not require credits. No paid backend is selected automatically."
        ),
    )
    solver_group.add_argument(
        "--mis-num-reads",
        type=int,
        help="D-Wave simulated-annealing num_reads parameter.",
    )
    solver_group.add_argument(
        "--mis-num-sweeps",
        type=int,
        help="D-Wave simulated-annealing num_sweeps parameter.",
    )
    solver_group.add_argument(
        "--mis-embedding-profile",
        choices=("none", "pegasus_p16", "zephyr_z12"),
        default=None,
        help=(
            "Local embedding profile for D-Wave simulated annealing. "
            "Constrains sampling to hardware-like topology without QPU access. "
            "none = direct logical BQM sampling (default), "
            "pegasus_p16 = Pegasus m=16 topology, "
            "zephyr_z12 = Zephyr m=12 topology. "
            "Requires --mis-solver-id=dwave_simulated_annealing and reduction active."
        ),
    )

    solver_group.add_argument(
        "--mis-chain-strength",
        type=float,
        help=("Positive finite chain strength for local Pegasus/Zephyr embedding with reduction active. "
              "If omitted: 0.375 * effective lambda_edge."),
    )

    # Reduction policy options
    reduction_group = parser.add_argument_group("Reduction policy options")
    reduction_group.add_argument(
        "--max-reduction-rounds",
        type=int,
        help="Maximum reduction rounds: 0=baseline, 1=single-pass (default), >1=multi-round.",
    )
    reduction_group.add_argument(
        "--candidate-domain-min-items",
        type=int,
        help="Minimum items in candidate domain. Default: 1.",
    )
    reduction_group.add_argument(
        "--candidate-domain-max-items",
        type=int,
        help="Maximum items in candidate domain. Default: 60%% of asset_count.",
    )
    reduction_group.add_argument(
        "--num-source-mis-candidates",
        type=int,
        help="Number of MIS candidates. Default: 1.",
    )
    reduction_group.add_argument(
        "--min-reduction-ratio",
        type=float,
        help="Minimum reduction ratio. Default: 0.1.",
    )
    reduction_group.add_argument(
        "--target-binary-variables",
        type=int,
        help="Target binary variables. Default: 3.",
    )
    reduction_group.add_argument(
        "--max-end-to-end-runtime-seconds",
        type=float,
        help="Maximum end-to-end runtime in seconds. A value of 0 means no "
        "global time limit. Default: 60.0.",
    )
    reduction_group.add_argument(
        "--recovery-policy-on-domain-too-small",
        choices=_VALID_RECOVERY_POLICIES,
        help="Recovery policy when domain is too small. Default: fail.",
    )
    reduction_group.add_argument(
        "--recovery-policy-on-infeasible",
        choices=_VALID_RECOVERY_POLICIES,
        help="Recovery policy when problem is infeasible. Default: fail.",
    )
    reduction_group.add_argument(
        "--max-recovery-attempts",
        type=int,
        help="Maximum recovery attempts. Default: 0.",
    )

    if not braket:
        cert = parser.add_argument_group("Lean certification (single round only)")
        cert.add_argument(
            "--certification-mode", choices=("certified_bounded", "certified_exact"),
            help="Enable certification. Required for all other certification options. Incompatible with model export.",
        )
        cert.add_argument("--certification-target", choices=("domain", "solution"),
                          help="Guarantee target (default: domain).")
        cert.add_argument(
            "--max-absolute-loss", metavar="DECIMAL",
            help="Absolute loss in MV objective units. Positive and required for bounded; zero or omitted for exact.",
        )
        cert.add_argument("--certification-policy", choices=("strict", "best_effort"),
                          help="Adoption policy (default: strict).")
        cert.add_argument(
            "--uncertified-exclusion-policy", choices=("restore_uncertified", "fail", "allow_heuristic"),
            help="Default: restore_uncertified. fail requires the original candidate without reinsertion. Explicit allow_heuristic requires best_effort.",
        )
        cert.add_argument(
            "--certification-time-limit-seconds", type=float,
            help="Zero or omitted means no additional cap. Never extends the overall experiment limit.",
        )

    return parser


def _certification_request(parser: argparse.ArgumentParser, args: argparse.Namespace) -> QualityRequest | None:
    if args.certification_mode is None:
        if any(value is not None for value in (
            args.certification_target, args.max_absolute_loss, args.certification_policy,
            args.uncertified_exclusion_policy, args.certification_time_limit_seconds,
        )):
            parser.error("Certification options require --certification-mode")
        return None

    if args.model_export or args.model_export_path is not None:
        parser.error("--certification-mode is incompatible with --model-export and --model-export-path")
    try:
        return QualityRequest(
            mode=args.certification_mode,
            target=args.certification_target or "domain",
            max_absolute_loss=args.max_absolute_loss,
            policy=args.certification_policy or "strict",
            uncertified_exclusion_policy=args.uncertified_exclusion_policy or "restore_uncertified",
            time_limit_seconds=args.certification_time_limit_seconds,
            max_reduction_rounds=1 if args.max_reduction_rounds is None else args.max_reduction_rounds,
        )
    except ValueError as exc:
        parser.error(str(exc))


def _validate_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Validate argument combinations."""
    try:
        from qreduce.experiments.portfolio_mv.inputs import validate_ibm_qaoa_options

        validate_ibm_options(
            args.mis_solver_id, args.ibm_shots, args.ibm_seed,
            device=args.ibm_device, wait_timeout_seconds=args.ibm_wait_timeout_seconds,
        )
        validate_ibm_qaoa_options(args.mis_solver_id, args.ibm_qaoa_reps, args.ibm_qaoa_maxiter)
    except ValueError as exc:
        parser.error(str(exc))
    if args.mis_solver_id == "ibm_cloud_qpu" and args.max_reduction_rounds == 0:
        parser.error("ibm_cloud_qpu requires reduction to be enabled (--max-reduction-rounds > 0)")
    # Pasqal local validation
    if args.pasqal_shots is not None and args.mis_solver_id not in ("pasqal_local", "pasqal_cloud_emulator"):
        parser.error("--pasqal-shots requires pasqal_local or pasqal_cloud_emulator")
    if args.pasqal_shots is not None and args.pasqal_shots < 1:
        parser.error("--pasqal-shots must be a positive integer")
    if (args.mis_solver_id == "pasqal_local" and args.max_reduction_rounds != 0
            and args.max_end_to_end_runtime_seconds != 0):
        parser.error("pasqal_local requires --max-end-to-end-runtime-seconds=0; "
                     "the local emulator cannot enforce a deadline")

    # Pasqal cloud emulator validation
    if args.pasqal_emulator_service is not None and args.mis_solver_id != "pasqal_cloud_emulator":
        parser.error("--pasqal-emulator-service requires --mis-solver-id=pasqal_cloud_emulator")
    if args.mis_solver_id == "pasqal_cloud_emulator" and args.pasqal_emulator_service is None:
        parser.error("--mis-solver-id=pasqal_cloud_emulator requires explicit --pasqal-emulator-service selection")
    if args.mis_solver_id == "pasqal_cloud_emulator" and args.max_reduction_rounds == 0:
        parser.error("pasqal_cloud_emulator requires reduction to be enabled (--max-reduction-rounds > 0)")

    if args.model_export_path and not args.model_export:
        parser.error("--model-export-path requires --model-export")

    if args.asset_count < 6:
        parser.error("--asset-count must be at least 6")

    # risk_aversion validation - must be finite and strictly positive
    import math
    if not math.isfinite(args.risk_aversion):
        parser.error("--risk-aversion must be finite (not NaN or infinity)")
    if args.risk_aversion <= 0:
        parser.error("--risk-aversion must be strictly positive")

    if args.max_reduction_rounds is not None and args.max_reduction_rounds < 0:
        parser.error("--max-reduction-rounds must be non-negative")
    if args.mis_solver_id is None and args.max_reduction_rounds != 0:
        parser.error("--mis-solver-id is required when reduction is active")

    # D-Wave parameters require D-Wave solver
    if (args.mis_num_reads is not None or args.mis_num_sweeps is not None) and args.mis_solver_id != "dwave_simulated_annealing":
        parser.error("--mis-num-reads and --mis-num-sweeps require --mis-solver-id=dwave_simulated_annealing")

    if args.mis_chain_strength is not None:
        error = validate_chain_strength(
            args.mis_chain_strength,
            embedding_profile=args.mis_embedding_profile,
            solver_id=args.mis_solver_id,
            reduction_active=args.max_reduction_rounds is None or args.max_reduction_rounds > 0,
        )
        if error:
            parser.error(f"--mis-chain-strength: {error}")

    # Embedding profile validation
    if args.mis_embedding_profile is not None and args.mis_embedding_profile != "none":
        if args.mis_solver_id != "dwave_simulated_annealing":
            parser.error(
                f"--mis-embedding-profile={args.mis_embedding_profile} requires "
                "--mis-solver-id=dwave_simulated_annealing"
            )
        if args.max_reduction_rounds is not None and args.max_reduction_rounds == 0:
            parser.error(
                f"--mis-embedding-profile={args.mis_embedding_profile} requires "
                "reduction to be enabled (--max-reduction-rounds > 0)"
            )

    # Time limit validation - reject booleans, NaN, infinity
    if args.classical_time_limit_seconds is not None:
        error = validate_timeout_value(args.classical_time_limit_seconds, "--classical-time-limit-seconds")
        if error:
            parser.error(error)

    if args.max_end_to_end_runtime_seconds is not None:
        error = validate_timeout_value(args.max_end_to_end_runtime_seconds, "--max-end-to-end-runtime-seconds")
        if error:
            parser.error(error)

    # Investment bounds validation
    if args.lower_bound < 0:
        parser.error("--lower-bound must be non-negative")
    if args.upper_bound < args.lower_bound:
        parser.error("--upper-bound must be at least equal to --lower-bound")

    # Cardinality validation
    if args.min_selected_assets is not None:
        if args.min_selected_assets < 0:
            parser.error("--min-selected-assets must be non-negative")
        if args.min_selected_assets > args.asset_count:
            parser.error("--min-selected-assets cannot exceed --asset-count")

    if args.max_selected_assets is not None:
        if args.max_selected_assets < 1:
            parser.error("--max-selected-assets must be at least 1")
        if args.max_selected_assets > args.asset_count:
            parser.error("--max-selected-assets cannot exceed --asset-count")

    if args.min_selected_assets is not None and args.max_selected_assets is not None and args.min_selected_assets > args.max_selected_assets:
        parser.error("--min-selected-assets cannot exceed --max-selected-assets")


def _build_reduction_policy(args: argparse.Namespace) -> ExperimentReductionPolicy | None:
    """Build reduction policy from CLI arguments, or None to use defaults.

    Uses the shared factory's default policy as base, applying only the
    explicitly provided CLI arguments as overrides.
    """
    # Check if any reduction policy option was explicitly provided
    has_explicit_policy = any([
        args.max_reduction_rounds is not None,
        args.candidate_domain_min_items is not None,
        args.candidate_domain_max_items is not None,
        args.num_source_mis_candidates is not None,
        args.min_reduction_ratio is not None,
        args.target_binary_variables is not None,
        args.max_end_to_end_runtime_seconds is not None,
        args.recovery_policy_on_domain_too_small is not None,
        args.recovery_policy_on_infeasible is not None,
        args.max_recovery_attempts is not None,
    ])

    if not has_explicit_policy:
        # Use default policy from inputs builder
        return None

    # Get the default policy from the shared lightweight factory
    base_policy = default_reduction_policy(args.asset_count)

    # Build overrides dict with only explicitly provided values
    overrides: dict[str, object] = {}

    if args.max_reduction_rounds is not None:
        overrides["max_reduction_rounds"] = args.max_reduction_rounds
    if args.candidate_domain_min_items is not None:
        overrides["candidate_domain_min_items"] = args.candidate_domain_min_items
    if args.candidate_domain_max_items is not None:
        overrides["candidate_domain_max_items"] = args.candidate_domain_max_items
    if args.num_source_mis_candidates is not None:
        overrides["num_source_mis_candidates"] = args.num_source_mis_candidates
    if args.min_reduction_ratio is not None:
        overrides["min_reduction_ratio"] = args.min_reduction_ratio
    if args.target_binary_variables is not None:
        overrides["target_binary_variables"] = args.target_binary_variables
    if args.max_end_to_end_runtime_seconds is not None:
        overrides["max_end_to_end_runtime_seconds"] = args.max_end_to_end_runtime_seconds
    if args.recovery_policy_on_domain_too_small is not None:
        overrides["recovery_policy_on_domain_too_small"] = args.recovery_policy_on_domain_too_small
    if args.recovery_policy_on_infeasible is not None:
        overrides["recovery_policy_on_infeasible"] = args.recovery_policy_on_infeasible
    if args.max_recovery_attempts is not None:
        overrides["max_recovery_attempts"] = args.max_recovery_attempts

    return replace(base_policy, **overrides)


def _recover_pasqal_main(argv: list[str]) -> int:
    from qreduce.solving.mwis.pasqal_cloud_persistence import (
        PasqalCloudJobPersistenceError,
        PasqalCloudJobRecoveryError,
        load_job_reference,
        recover_batch_counts,
        recover_job_to_samples,
    )

    parser = argparse.ArgumentParser(prog="portfolio_mv recover-pasqal", description="Read an existing Pasqal batch without submitting jobs.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference", type=Path)
    source.add_argument("--batch-id")
    parser.add_argument("--project-id", help="Original project; required with --batch-id.")
    parser.add_argument("--profile")
    parser.add_argument("--timeout-seconds", type=float, default=0.0, help="Wait timeout (0: check once).")
    args = parser.parse_args(argv)
    if bool(args.batch_id) != bool(args.project_id):
        parser.error("--batch-id and --project-id must be supplied together")
    try:
        if args.reference is not None:
            reference = load_job_reference(args.reference)
            samples, recovery = recover_job_to_samples(
                reference, compiled_job_id=reference.compiled_job_id, compilation_params={},
                weight_encoding_mode=("physically_encoded" if reference.binding is not None else "classical_ranking"),
                profile=args.profile, timeout_seconds=args.timeout_seconds,
            )
        else:
            samples = []
            recovery = recover_batch_counts(
                args.batch_id, project_id=args.project_id, profile=args.profile or "default",
                timeout_seconds=args.timeout_seconds,
            )
    except (PasqalCloudJobPersistenceError, PasqalCloudJobRecoveryError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(json.dumps({
        "batch_id": recovery.batch_id,
        "status": recovery.status,
        "shots_requested": recovery.shots_requested,
        "shots_received": recovery.shots_received,
        "atom_order": recovery.atom_order,
        "counts": recovery.results,
        "node_order": recovery.node_order,
        "samples": [{"delta": sample.delta, "occurrence_count": sample.occurrence_count} for sample in samples],
        "error": recovery.error_message,
    }))
    return 0 if recovery.is_success else (1 if recovery.is_terminal or recovery.error_message else 2)


def _recover_ibm_main(argv: list[str]) -> int:
    """Recover or reconcile a journaled round without submitting remote work."""
    from qreduce.solving.mwis.ibm_cloud_qpu_backend import IBMCloudQPUMISBackend
    from qreduce.solving.mwis.ibm_qpu_journal import JournalError

    parser = argparse.ArgumentParser(
        prog=f"{__package__} recover-ibm", description="Recover an existing IBM QPU result without submitting a job.",
    )
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--round-index", type=int, default=0, help="Zero-based round index (default: 0).")
    submissions = parser.add_mutually_exclusive_group()
    submissions.add_argument("--evaluation-index", type=int, help="Zero-based variational evaluation index.")
    submissions.add_argument("--final", action="store_true", help="Select the final variational submission.")
    paths = parser.add_mutually_exclusive_group()
    paths.add_argument("--output-root", default=DEFAULT_PORTFOLIO_OUTPUT_ROOT)
    paths.add_argument("--journal", type=Path, help="Explicit SQLite journal path instead of looking under --output-root.")
    parser.add_argument(
        "--reconcile-job-id", metavar="JOB_ID",
        help="Verify and record a candidate job ID for an uncertain send, without waiting for results.",
    )
    parser.add_argument(
        "--ibm-wait-timeout-seconds", type=float, default=IBM_QPU_DEFAULT_WAIT_SECONDS,
        help="Local recovery wait in seconds (default: 60; 0 means unlimited).",
    )
    args = parser.parse_args(argv)
    if args.round_index < 0:
        parser.error("--round-index must be nonnegative")
    if args.evaluation_index is not None and args.evaluation_index < 0:
        parser.error("--evaluation-index must be nonnegative")
    submission_options = {}
    if args.evaluation_index is not None:
        submission_options["submission_id"] = f"eval:{args.evaluation_index}"
    elif args.final:
        submission_options["submission_id"] = "final"
    if args.reconcile_job_id is not None and (
        not args.reconcile_job_id or args.reconcile_job_id != args.reconcile_job_id.strip()
    ):
        parser.error("--reconcile-job-id must be a nonblank job ID without surrounding whitespace")
    timeout = args.ibm_wait_timeout_seconds
    error = validate_timeout_value(timeout, "--ibm-wait-timeout-seconds")
    if error:
        parser.error(error)
    try:
        journal = ibm_qpu_journal_path(args.output_root, args.run_id)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        backend = IBMCloudQPUMISBackend(journal_path=args.journal or journal)
        if args.reconcile_job_id is None:
            result = backend.recover(args.run_id, args.round_index, timeout=timeout or None, **submission_options)
        else:
            result = backend.reconcile(
                args.run_id, args.round_index, args.reconcile_job_id, timeout=timeout or None,
                **submission_options,
            )
    except (JournalError, TimeoutError) as exc:
        details = {key: value for key in ("job_id", "correlation_id") if (value := getattr(exc, key, None))}
        print(json.dumps({"error": str(exc), **details}), file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 - Do not echo provider diagnostics or credentials.
        print("Error: IBM recovery failed. No job was submitted or cancelled.", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


def main() -> int:
    """CLI entry point."""
    if sys.argv[1:2] == ["braket"]:
        if sys.argv[2:3] == ["ptf12"]:
            from qreduce.experiments.portfolio_mv.braket_ptf12 import braket_main

            return braket_main(sys.argv[3:])
        from qreduce.experiments.portfolio_mv.braket import braket_main
        return braket_main(
            sys.argv[2:], build_parser=_build_parser, validate_args=_validate_args,
            portfolio_run_kwargs=_portfolio_run_kwargs, configure_logging=_configure_logging,
        )
    if sys.argv[1:2] == ["recover-pasqal"]:
        return _recover_pasqal_main(sys.argv[2:])
    if sys.argv[1:2] == ["recover-ibm"]:
        return _recover_ibm_main(sys.argv[2:])
    parser = _build_parser()
    if sys.argv[1:2] in (["preflight"], ["submit-preflight"]):
        parser.error(
            f"{sys.argv[1]} is no longer supported; Pasqal QPU submission has been removed. "
            "Use recover-pasqal to read an existing batch."
        )
    args = parser.parse_args()
    if args.mis_solver_id == "aws_braket_hybrid":
        parser.error("Use 'braket preflight' or 'braket submit' for AWS Braket.")
    _validate_args(parser, args)
    certification = _certification_request(parser, args)

    try:
        _configure_logging(args.log_config)
    except (FileNotFoundError, LoggingConfigError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    command_line = log_run_command(args.run_id) if __name__ == "__main__" else None

    kwargs = _portfolio_run_kwargs(args)
    if certification is not None:
        kwargs["certification"] = certification
    run = run_portfolio_experiment(
        args.run_id, output_root=args.output_root, command_line=command_line,
        **kwargs,
    )
    print(run.run_directory)
    if certification is not None:
        report = run.result.metrics.get("certification")
        if not isinstance(report, Mapping):
            print("Error: missing certification result.", file=sys.stderr)
            return 1
        action = report.get("adoption_action")
        print(f"Certification: verification_status={report.get('verification_status')} "
              f"adoption_action={action}", file=sys.stderr)
        if action == "fail" or run.result.run_result.run_status == RunStatus.FAILED:
            return 1
    return 0


def _configure_logging(log_config):
    if configure_logging(log_config) is None and not log_config:
        default_config_path = get_default_config_path()
        if default_config_path:
            configure_logging(default_config_path)


def _portfolio_run_kwargs(args):
    """Resolve portfolio arguments identically for local and Braket commands."""
    generation_policy = default_generation_policy(
        args.asset_count,
        random_seed=args.generation_seed,
        observation_count=args.observation_count,
    )

    # Build graph policy
    graph_policy = default_graph_policy(
        edge_mode=args.graph_edge_mode,
        correlation_threshold=args.correlation_threshold,
        near_duplicate_max_relative_return_difference=args.near_duplicate_max_relative_return_difference,
        near_duplicate_max_relative_variance_difference=args.near_duplicate_max_relative_variance_difference,
    )

    return {
        "asset_count": args.asset_count,
        "risk_aversion": args.risk_aversion,
        "generation_policy": generation_policy,
        "graph_policy": graph_policy,
        "reduction_policy": _build_reduction_policy(args),
        "mis_solver_id": args.mis_solver_id,
        "classical_solver_id": args.classical_solver_id,
        "classical_time_limit_seconds": args.classical_time_limit_seconds,
        "mis_num_reads": args.mis_num_reads,
        "pasqal_shots": args.pasqal_shots,
        "ibm_shots": args.ibm_shots,
        "ibm_seed": args.ibm_seed,
        "ibm_qaoa_reps": args.ibm_qaoa_reps,
        "ibm_qaoa_maxiter": args.ibm_qaoa_maxiter,
        "ibm_device": args.ibm_device,
        "ibm_wait_timeout_seconds": args.ibm_wait_timeout_seconds,
        "pasqal_emulator_service": args.pasqal_emulator_service,
        "mis_num_sweeps": args.mis_num_sweeps,
        "mis_embedding_profile": args.mis_embedding_profile,
        "mis_chain_strength": args.mis_chain_strength,
        "model_export_enabled": args.model_export,
        "model_export_path": args.model_export_path,
        "lower_bound": args.lower_bound,
        "upper_bound": args.upper_bound,
        "min_selected_assets": args.min_selected_assets,
        "max_selected_assets": args.max_selected_assets,
    }


if __name__ == "__main__":
    sys.exit(main())
