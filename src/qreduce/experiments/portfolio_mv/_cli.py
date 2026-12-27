"""Portfolio MV options and dispatch for the shared experiment CLI."""

import argparse
import json
import math
import sys
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

from qreduce.experiments.ibm_options import (
    IBM_QPU_DEFAULT_WAIT_SECONDS,
)

_BRAKET = "aws_braket_hybrid"


def add_run_options(groups, solver: str | None) -> None:
    """Register family-specific inputs and context-sensitive backend options."""
    _add_portfolio_options(groups["input"], groups["model"], groups["graph"])
    mis = groups["mis"]
    if solver in (None, "ibm_local_simulator", "ibm_cloud_qpu"):
        mis.add_argument(
            "--ibm-shots", type=int, help="IBM shots (defaults: Aer 100, QPU 1024)."
        )
        mis.add_argument(
            "--ibm-qaoa-reps", type=int, help="IBM QAOA depth (default: 2)."
        )
        mis.add_argument(
            "--ibm-qaoa-maxiter",
            type=int,
            help="Positive optimizer iteration limit (explicit for QPU; Aer defaults to 100).",
        )
    if solver in (None, "ibm_local_simulator"):
        mis.add_argument(
            "--ibm-seed", type=int, help="IBM Aer simulator seed (default: 17)."
        )
    if solver in (None, "ibm_cloud_qpu"):
        mis.add_argument(
            "--ibm-device", help="Explicit IBM Runtime device (required for QPU)."
        )
        mis.add_argument(
            "--ibm-wait-timeout-seconds",
            type=float,
            help=f"Local IBM QPU timeout; 0 disables this limit, not the pipeline limit. "
            f"Default: {IBM_QPU_DEFAULT_WAIT_SECONDS:g}s. Does not cancel a remote job.",
        )
    if solver in (None, "pasqal_local", "pasqal_cloud_emulator"):
        mis.add_argument(
            "--pasqal-shots", type=int, help="Pasqal local/cloud shots (default: 100)."
        )
    if solver in (None, "pasqal_cloud_emulator"):
        mis.add_argument(
            "--pasqal-emulator-service",
            choices=("emu_free",),
            help="Required explicit cloud emulator service. No paid backend is selected automatically.",
        )
    if solver in (None, _BRAKET):
        _add_braket_options(groups["remote"], workload=True)
    if solver != _BRAKET and (cert := groups.get("certification")) is not None:
        _add_certification_options(cert)


def _add_portfolio_options(inputs, model, graph):
    inputs.add_argument(
        "--asset-count",
        type=int,
        help="Number of synthetic portfolio assets (at least 6). Default: 30; explicit for Braket.",
    )
    inputs.add_argument(
        "--generation-seed",
        type=int,
        default=42,
        help="Random seed for generation policy. Default: 42.",
    )
    inputs.add_argument(
        "--observation-count",
        type=int,
        help="Simulated trading sessions. Default: max(100, 10 * asset_count).",
    )

    model.add_argument(
        "--risk-aversion",
        type=float,
        default=1.0,
        help="Risk aversion coefficient for the mean-variance objective. "
        "Controls the trade-off between expected return and variance. "
        "Must be finite and strictly positive. Default: 1.0.",
    )
    model.add_argument(
        "--lower-bound",
        type=float,
        default=0.0,
        help="Minimum investment per selected asset (conditional on delta=1). Default: 0.0.",
    )
    model.add_argument(
        "--upper-bound",
        type=float,
        default=0.7,
        help="Maximum investment per selected asset (conditional on delta=1). Default: 0.7.",
    )
    model.add_argument(
        "--min-selected-assets",
        type=int,
        help="Minimum number of assets to select (cardinality constraint). Optional.",
    )
    model.add_argument(
        "--max-selected-assets",
        type=int,
        help="Maximum number of assets to select (cardinality constraint). Optional.",
    )

    graph.add_argument(
        "--graph-edge-mode",
        choices=("correlation_only", "near_duplicate"),
        default="near_duplicate",
        help="Graph edge semantics. Default: near_duplicate.",
    )
    graph.add_argument(
        "--correlation-threshold",
        type=float,
        default=0.90,
        help="Absolute correlation threshold for edges. Default: 0.90.",
    )
    graph.add_argument(
        "--near-duplicate-max-relative-return-difference",
        type=float,
        default=0.10,
        help="Max relative return difference for near_duplicate edges. Default: 0.10.",
    )
    graph.add_argument(
        "--near-duplicate-max-relative-variance-difference",
        type=float,
        default=0.10,
        help="Max relative variance difference for near_duplicate edges. Default: 0.10.",
    )


def _add_certification_options(cert):
    cert.add_argument(
        "--certification-mode",
        choices=("certified_bounded", "certified_exact"),
        help="Enable certification. Required for all other certification options. Incompatible with model export.",
    )
    cert.add_argument(
        "--certification-target",
        choices=("domain", "solution"),
        help="Guarantee target (default: domain).",
    )
    cert.add_argument(
        "--max-absolute-loss",
        metavar="DECIMAL",
        help="Absolute loss in MV objective units. Positive and required for bounded; zero or omitted for exact.",
    )
    cert.add_argument(
        "--certification-policy",
        choices=("strict", "best_effort"),
        help="Adoption policy (default: strict).",
    )
    cert.add_argument(
        "--uncertified-exclusion-policy",
        choices=("restore_uncertified", "fail", "allow_heuristic"),
        help="Default: restore_uncertified. fail requires the original candidate without reinsertion. Explicit allow_heuristic requires best_effort.",
    )
    cert.add_argument(
        "--certification-time-limit-seconds",
        type=float,
        help="Zero or omitted means no additional cap. Never extends the overall experiment limit.",
    )


def _add_braket_options(options, *, workload):
    options.add_argument(
        "--braket-device-arn", help="Explicit SV1 or Braket QPU ARN (required)."
    )
    options.add_argument("--braket-region", help="Explicit AWS region (required).")
    options.add_argument(
        "--braket-profile", help="AWS profile; defaults to the SDK credential chain."
    )
    options.add_argument(
        "--braket-instance-type",
        default="ml.m5.large",
        help="Hybrid Job instance (default: ml.m5.large).",
    )
    options.add_argument(
        "--braket-s3-prefix",
        default="qreduce/braket",
        help="S3 key prefix (default: qreduce/braket).",
    )
    options.add_argument(
        "--braket-remote-runtime-seconds",
        type=int,
        help="Positive remote job runtime cap (required).",
    )
    if workload:
        options.add_argument(
            "--braket-local-wait-seconds",
            type=float,
            help="Positive local wait per job (required).",
        )
        options.add_argument(
            "--braket-reps", type=int, help="Positive QAOA depth (required)."
        )
        options.add_argument(
            "--braket-max-evaluations",
            type=int,
            help="Optimizer budget (required; at least 2 * reps + 2).",
        )
        options.add_argument(
            "--braket-evaluation-shots",
            type=int,
            help="Positive shots per optimizer evaluation (required).",
        )
        options.add_argument(
            "--braket-final-shots",
            type=int,
            help="Positive shots for the final circuit (required).",
        )


def add_remote_options(
    parser: argparse.ArgumentParser, action: str, provider: str | None
) -> None:
    """Register recovery or cancellation options for the selected provider."""
    if provider == "braket":
        if action == "cancel":
            _add_remote_run_locator(parser)
            _add_braket_options(parser.add_argument_group("AWS Braket"), workload=False)
            parser.add_argument(
                "--braket-round-index",
                required=True,
                type=int,
                help="Zero-based round to cancel (required).",
            )
        else:
            parser.add_argument(
                "--braket-publish-run-id", help="Separate artifact ID on recovery."
            )
    elif provider == "ibm" and action == "recover":
        _add_remote_run_locator(parser)
        parser.add_argument(
            "--ibm-round-index",
            type=int,
            default=0,
            help="Zero-based round index (default: 0).",
        )
        submissions = parser.add_mutually_exclusive_group()
        submissions.add_argument(
            "--ibm-evaluation-index",
            type=int,
            help="Zero-based variational evaluation index.",
        )
        submissions.add_argument(
            "--ibm-final",
            action="store_true",
            help="Select the final variational submission.",
        )
        parser.add_argument(
            "--ibm-journal",
            type=Path,
            help="Explicit SQLite journal instead of looking under --output-root.",
        )
        parser.add_argument(
            "--ibm-reconcile-job-id",
            help="Verify and record a job ID for an uncertain send without waiting.",
        )
        parser.add_argument(
            "--ibm-wait-timeout-seconds",
            type=float,
            default=IBM_QPU_DEFAULT_WAIT_SECONDS,
            help=f"Local recovery wait in seconds (default: {IBM_QPU_DEFAULT_WAIT_SECONDS:g}; 0 means unlimited).",
        )
    elif provider == "pasqal" and action == "recover":
        source = parser.add_mutually_exclusive_group(required=True)
        source.add_argument(
            "--pasqal-reference",
            type=Path,
            help="Path to a saved Pasqal batch reference.",
        )
        source.add_argument(
            "--pasqal-batch-id", help="Existing batch ID; requires --pasqal-project-id."
        )
        parser.add_argument(
            "--pasqal-project-id",
            help="Original project; required with --pasqal-batch-id.",
        )
        parser.add_argument(
            "--pasqal-profile", help="Pasqal profile (default: default)."
        )
        parser.add_argument(
            "--pasqal-timeout-seconds",
            type=float,
            default=0.0,
            help="Wait timeout in seconds (0: check once).",
        )


def _add_remote_run_locator(parser):
    from .constants import DEFAULT_PORTFOLIO_OUTPUT_ROOT

    parser.add_argument("--run-id", required=True, help="Original run ID (required).")
    parser.add_argument(
        "--output-root",
        type=Path,
        default=Path(DEFAULT_PORTFOLIO_OUTPUT_ROOT),
        help=f"Root containing the original run journal (default: {DEFAULT_PORTFOLIO_OUTPUT_ROOT}).",
    )


def _certification_request(args):
    mode = getattr(args, "certification_mode", None)
    options = {
        name: getattr(args, name, None)
        for name in (
            "certification_target",
            "max_absolute_loss",
            "certification_policy",
            "uncertified_exclusion_policy",
            "certification_time_limit_seconds",
        )
    }
    if mode is None:
        if any(value is not None for value in options.values()):
            raise ValueError("Certification options require --certification-mode")
        return None
    if args.mis_solver_id == _BRAKET:
        raise ValueError("Certification is not supported with AWS Braket")
    if args.model_export or args.model_export_path is not None:
        raise ValueError(
            "--certification-mode is incompatible with --model-export and --model-export-path"
        )
    from .certification.quality import QualityRequest

    return QualityRequest(
        mode=mode,
        target=options["certification_target"] or "domain",
        max_absolute_loss=options["max_absolute_loss"],
        policy=options["certification_policy"] or "strict",
        uncertified_exclusion_policy=options["uncertified_exclusion_policy"]
        or "restore_uncertified",
        time_limit_seconds=options["certification_time_limit_seconds"],
        max_reduction_rounds=args.max_reduction_rounds,
    )


def _validate_portfolio(args, solver):
    if args.asset_count is None:
        if solver == _BRAKET:
            raise ValueError("AWS Braket requires explicit --asset-count")
        args.asset_count = 30
    if args.asset_count < 6:
        raise ValueError("--asset-count must be at least 6")
    if not math.isfinite(args.risk_aversion) or args.risk_aversion <= 0:
        raise ValueError("--risk-aversion must be finite and strictly positive")
    if not math.isfinite(args.lower_bound) or args.lower_bound < 0:
        raise ValueError("--lower-bound must be finite and non-negative")
    if not math.isfinite(args.upper_bound) or args.upper_bound < args.lower_bound:
        raise ValueError(
            "--upper-bound must be finite and at least equal to --lower-bound"
        )
    if (
        args.min_selected_assets is not None
        and not 0 <= args.min_selected_assets <= args.asset_count
    ):
        raise ValueError(
            "--min-selected-assets must be non-negative and cannot exceed --asset-count"
        )
    if (
        args.max_selected_assets is not None
        and not 1 <= args.max_selected_assets <= args.asset_count
    ):
        raise ValueError(
            "--max-selected-assets must be at least 1 and cannot exceed --asset-count"
        )
    if (
        args.min_selected_assets is not None
        and args.max_selected_assets is not None
        and args.min_selected_assets > args.max_selected_assets
    ):
        raise ValueError("--min-selected-assets cannot exceed --max-selected-assets")


def validate(args: argparse.Namespace) -> None:
    """Validate family-specific run and preflight options before execution."""
    if args.action in ("recover", "cancel"):
        if args.provider == "braket":
            from .braket import validate_braket_options

            validate_braket_options(args)
            if args.action == "recover":
                _validate_portfolio(args, _BRAKET)
        elif args.provider == "ibm":
            _validate_ibm_recovery(args)
        elif args.provider == "pasqal":
            _validate_pasqal_recovery(args)
        return
    solver = args.mis_solver_id
    if args.action == "preflight" and solver != _BRAKET:
        raise ValueError("Preflight requires --mis-solver-id=aws_braket_hybrid")
    _validate_portfolio(args, solver)
    if solver in ("ibm_local_simulator", "ibm_cloud_qpu"):
        from qreduce.experiments.ibm_options import validate_ibm_options

        from .inputs import validate_ibm_qaoa_options

        validate_ibm_options(
            solver,
            getattr(args, "ibm_shots", None),
            getattr(args, "ibm_seed", None),
            device=getattr(args, "ibm_device", None),
            wait_timeout_seconds=getattr(args, "ibm_wait_timeout_seconds", None),
        )
        validate_ibm_qaoa_options(solver, args.ibm_qaoa_reps, args.ibm_qaoa_maxiter)
    if solver in ("pasqal_local", "pasqal_cloud_emulator"):
        if args.pasqal_shots is not None and args.pasqal_shots < 1:
            raise ValueError("--pasqal-shots must be a positive integer")
        if solver == "pasqal_local" and args.max_end_to_end_runtime_seconds != 0:
            raise ValueError(
                "pasqal_local requires --max-end-to-end-runtime-seconds=0; "
                "the local emulator cannot enforce a deadline"
            )
        if solver == "pasqal_cloud_emulator" and args.pasqal_emulator_service is None:
            raise ValueError(
                "pasqal_cloud_emulator requires explicit --pasqal-emulator-service selection"
            )
    if solver == _BRAKET:
        from .braket import validate_braket_options

        validate_braket_options(args)
    args.certification_request = _certification_request(args)


def _portfolio_run_kwargs(args, *, solver):
    """Resolve portfolio settings identically for local execution and Braket replay."""
    from .generator import default_generation_policy
    from .inputs import default_graph_policy, default_reduction_policy

    overrides = {
        name: value
        for name in (
            "max_reduction_rounds",
            "candidate_domain_min_items",
            "candidate_domain_max_items",
            "num_source_mis_candidates",
            "min_reduction_ratio",
            "target_binary_variables",
            "max_end_to_end_runtime_seconds",
            "recovery_policy_on_domain_too_small",
            "recovery_policy_on_infeasible",
            "max_recovery_attempts",
        )
        if (value := getattr(args, name, None)) is not None
    }
    return {
        "asset_count": args.asset_count,
        "risk_aversion": args.risk_aversion,
        "generation_policy": default_generation_policy(
            args.asset_count,
            random_seed=args.generation_seed,
            observation_count=args.observation_count,
        ),
        "graph_policy": default_graph_policy(
            edge_mode=args.graph_edge_mode,
            correlation_threshold=args.correlation_threshold,
            near_duplicate_max_relative_return_difference=args.near_duplicate_max_relative_return_difference,
            near_duplicate_max_relative_variance_difference=args.near_duplicate_max_relative_variance_difference,
        ),
        "reduction_policy": replace(
            default_reduction_policy(args.asset_count), **overrides
        ),
        "mis_solver_id": solver,
        "model_export_enabled": getattr(args, "model_export", False),
        "model_export_path": getattr(args, "model_export_path", None),
        **{
            name: getattr(args, name, None)
            for name in (
                "classical_solver_id",
                "classical_time_limit_seconds",
                "lower_bound",
                "upper_bound",
                "min_selected_assets",
                "max_selected_assets",
                "mis_num_reads",
                "mis_num_sweeps",
                "mis_embedding_profile",
                "mis_chain_strength",
                "ibm_shots",
                "ibm_seed",
                "ibm_qaoa_reps",
                "ibm_qaoa_maxiter",
                "ibm_device",
                "ibm_wait_timeout_seconds",
                "pasqal_shots",
                "pasqal_emulator_service",
            )
        },
    }


def run(args: argparse.Namespace) -> int:
    """Execute a run, or perform the read-only Braket preflight."""
    kwargs = _portfolio_run_kwargs(args, solver=args.mis_solver_id)
    if args.mis_solver_id == _BRAKET:
        from .braket import execute_braket

        return execute_braket(args, kwargs)

    from qreduce.status import RunStatus

    from .execution import run_portfolio_experiment

    certification = args.certification_request
    if certification is not None:
        kwargs["certification"] = certification
    completed = run_portfolio_experiment(
        args.run_id,
        output_root=args.output_root,
        command_line=args.command_line,
        **kwargs,
    )
    print(completed.run_directory)
    if certification is not None:
        report = completed.result.metrics.get("certification")
        if not isinstance(report, Mapping):
            print("Error: missing certification result.", file=sys.stderr)
            return 1
        action = report.get("adoption_action")
        print(
            f"Certification: verification_status={report.get('verification_status')} "
            f"adoption_action={action}",
            file=sys.stderr,
        )
        if (
            action == "fail"
            or completed.result.run_result.run_status == RunStatus.FAILED
        ):
            return 1
    return 0


def _validate_timeout(value, option):
    from qreduce.config import validate_timeout_value

    if error := validate_timeout_value(value, option):
        raise ValueError(error)


def _validate_pasqal_recovery(args):
    _validate_timeout(args.pasqal_timeout_seconds, "--pasqal-timeout-seconds")
    if args.pasqal_reference is not None:
        if args.pasqal_project_id is not None:
            raise ValueError("--pasqal-project-id is only used with --pasqal-batch-id")
    elif not (args.pasqal_batch_id.strip() and (args.pasqal_project_id or "").strip()):
        raise ValueError(
            "--pasqal-batch-id and --pasqal-project-id must be supplied together"
        )


def _recover_pasqal(args: argparse.Namespace) -> int:
    from qreduce.solving.mwis.pasqal_cloud_persistence import (
        PasqalCloudJobPersistenceError,
        PasqalCloudJobRecoveryError,
        load_job_reference,
        recover_batch_counts,
        recover_job_to_samples,
    )

    try:
        if args.pasqal_reference is not None:
            reference = load_job_reference(args.pasqal_reference)
            samples, recovery = recover_job_to_samples(
                reference,
                compiled_job_id=reference.compiled_job_id,
                compilation_params={},
                weight_encoding_mode=(
                    "physically_encoded"
                    if reference.binding is not None
                    else "classical_ranking"
                ),
                profile=args.pasqal_profile,
                timeout_seconds=args.pasqal_timeout_seconds,
            )
        else:
            samples = []
            recovery = recover_batch_counts(
                args.pasqal_batch_id,
                project_id=args.pasqal_project_id,
                profile=args.pasqal_profile or "default",
                timeout_seconds=args.pasqal_timeout_seconds,
            )
    except (PasqalCloudJobPersistenceError, PasqalCloudJobRecoveryError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "batch_id": recovery.batch_id,
                "status": recovery.status,
                "shots_requested": recovery.shots_requested,
                "shots_received": recovery.shots_received,
                "atom_order": recovery.atom_order,
                "counts": recovery.results,
                "node_order": recovery.node_order,
                "samples": [
                    {"delta": sample.delta, "occurrence_count": sample.occurrence_count}
                    for sample in samples
                ],
                "error": recovery.error_message,
            }
        )
    )
    return (
        0
        if recovery.is_success
        else (1 if recovery.is_terminal or recovery.error_message else 2)
    )


def _validate_ibm_recovery(args):
    if not args.run_id:
        raise ValueError("IBM recovery requires --run-id")
    if args.ibm_round_index < 0:
        raise ValueError("--ibm-round-index must be nonnegative")
    if args.ibm_evaluation_index is not None and args.ibm_evaluation_index < 0:
        raise ValueError("--ibm-evaluation-index must be nonnegative")
    if args.ibm_reconcile_job_id is not None and (
        not args.ibm_reconcile_job_id
        or args.ibm_reconcile_job_id != args.ibm_reconcile_job_id.strip()
    ):
        raise ValueError(
            "--ibm-reconcile-job-id must be a nonblank job ID without surrounding whitespace"
        )
    timeout = args.ibm_wait_timeout_seconds
    _validate_timeout(timeout, "--ibm-wait-timeout-seconds")


def _recover_ibm(args: argparse.Namespace) -> int:
    """Recover or reconcile a journaled round without submitting remote work."""
    from qreduce.experiments.runner import ibm_qpu_journal_path
    from qreduce.solving.mwis.ibm_cloud_qpu_backend import IBMCloudQPUMISBackend
    from qreduce.solving.mwis.ibm_qpu_journal import JournalError

    submission_options = {}
    if args.ibm_evaluation_index is not None:
        submission_options["submission_id"] = f"eval:{args.ibm_evaluation_index}"
    elif args.ibm_final:
        submission_options["submission_id"] = "final"
    timeout = args.ibm_wait_timeout_seconds
    journal = args.ibm_journal or ibm_qpu_journal_path(args.output_root, args.run_id)
    try:
        backend = IBMCloudQPUMISBackend(journal_path=journal)
        if args.ibm_reconcile_job_id is None:
            result = backend.recover(
                args.run_id,
                args.ibm_round_index,
                timeout=timeout or None,
                **submission_options,
            )
        else:
            result = backend.reconcile(
                args.run_id,
                args.ibm_round_index,
                args.ibm_reconcile_job_id,
                timeout=timeout or None,
                **submission_options,
            )
    except (JournalError, TimeoutError) as exc:
        details = {
            key: value
            for key in ("job_id", "correlation_id")
            if (value := getattr(exc, key, None))
        }
        print(json.dumps({"error": str(exc), **details}), file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 - Do not echo provider diagnostics or credentials.
        print(
            "Error: IBM recovery failed. No job was submitted or cancelled.",
            file=sys.stderr,
        )
        return 1
    print(json.dumps(result))
    return 0


def remote(args: argparse.Namespace) -> int:
    """Recover existing jobs, or cancel one explicitly identified Braket job."""
    if args.provider == "braket":
        from .braket import execute_braket

        if args.action == "cancel":
            return execute_braket(args)
        return execute_braket(args, _portfolio_run_kwargs(args, solver=_BRAKET))
    if args.action == "recover" and args.provider == "ibm":
        return _recover_ibm(args)
    if args.action == "recover" and args.provider == "pasqal":
        return _recover_pasqal(args)
    raise ValueError("Unsupported remote action/provider combination")
