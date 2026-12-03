"""Run the configured Portfolio MV problem with AWS Braket Hybrid Jobs."""

import json
import re
import sqlite3
import sys
from dataclasses import asdict, replace
from hashlib import sha256
from math import isfinite
from pathlib import Path

from qreduce.artifacts.metadata import sha256_hex
from qreduce.config import validate_resolved_run_config
from qreduce.experiments.portfolio_mv.braket_ptf12 import _check_target
from qreduce.experiments.portfolio_mv.execution import (
    UNIFIED_EXPERIMENT_ID,
    configure_portfolio_inputs,
)
from qreduce.experiments.portfolio_mv.identity import PortfolioIdentity
from qreduce.experiments.portfolio_mv.inputs import build_synthetic_portfolio_inputs
from qreduce.experiments.runner import _require_identifier, run_experiment
from qreduce.logging_config import LoggingConfigError
from qreduce.pipeline.single_pass import build_canonical_mwis_problem
from qreduce.solving.mwis.aws_braket_backend import (
    SOLVER_ID,
    SV1_ARN,
    AWSBraketHybridMISBackend,
    qaoa_config,
    resource_estimate,
)
from qreduce.solving.mwis.aws_braket_client import (
    BraketClientError,
    BraketJobClient,
    BraketJobOptions,
)
from qreduce.solving.mwis.registry import MISSolverRegistry
from qreduce.status import RunStatus


def _client_options(args, journal_dir, round_index):
    suffix = f"-r{round_index}-{sha256(args.run_id.encode()).hexdigest()[:12]}"
    name = args.run_id.replace("_", "-")[:50 - len(suffix)].rstrip("-") + suffix
    return BraketJobOptions(
        device_arn=args.device_arn, role_arn=None, bucket=None,
        job_name=name, journal_path=journal_dir / f"round-{round_index}.sqlite3",
        region=args.region, profile=args.profile, instance_type=args.instance_type,
        s3_prefix=args.s3_prefix, max_runtime_seconds=args.remote_runtime_seconds,
    )


def _bind_run(journal_dir, fingerprint, *, recover):
    """Bind the full run, not just each round's QUBO, before contacting AWS."""
    path = journal_dir / "run.sqlite3"
    if recover and not path.is_file():
        raise ValueError("No generic Braket run journal found for this run ID.")
    if not recover:
        journal_dir.mkdir(parents=True, exist_ok=True)
    uri = path.resolve().as_uri() + ("?mode=ro" if recover else "?mode=rwc")
    db = sqlite3.connect(uri, uri=True)
    try:
        with db:
            if not recover:
                db.execute("CREATE TABLE IF NOT EXISTS braket_run "
                           "(id INTEGER PRIMARY KEY CHECK(id = 1), fingerprint TEXT NOT NULL)")
                db.execute("INSERT OR IGNORE INTO braket_run VALUES (1, ?)", (fingerprint,))
            row = db.execute("SELECT fingerprint FROM braket_run WHERE id = 1").fetchone()
            if row != (fingerprint,):
                raise ValueError("Braket run ID is bound to a different configuration; "
                                 "use the original settings or a new ID for submission.")
    finally:
        db.close()


def braket_main(argv, *, build_parser, validate_args, portfolio_run_kwargs, configure_logging):
    """Handle read-only checks, budget-confirmed submission and explicit recovery."""
    parser = build_parser(braket=True)
    parser.add_argument("action", choices=("preflight", "submit", "recover", "cancel"))
    parser.add_argument("--publish-run-id", help="Separate artifact ID on recovery.")
    parser.add_argument("--round-index", type=int, help="Zero-based round to cancel.")
    for name in ("device-arn", "region"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--profile")
    parser.add_argument("--instance-type", default="ml.m5.large")
    parser.add_argument("--s3-prefix", default="qreduce/braket")
    parser.add_argument("--remote-runtime-seconds", type=int, required=True)
    parser.add_argument("--local-wait-seconds", type=float)
    for name in ("reps", "max-evaluations", "evaluation-shots", "final-shots"):
        parser.add_argument(f"--{name}", type=int)
    parser.add_argument("--confirm-budget", action="store_true")
    args = parser.parse_args(argv)
    try:
        _require_identifier(args.run_id, "run_id")
        if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9_-]{0,48}[A-Za-z0-9])?", args.run_id):
            raise ValueError("Braket run ID must have 1–50 ASCII letters, digits, underscores or "
                             "hyphens, beginning and ending with a letter or digit.")
        if args.publish_run_id and args.action != "recover":
            raise ValueError("--publish-run-id is valid only on recovery.")
        if args.round_index is not None and args.action != "cancel":
            raise ValueError("--round-index is valid only on cancellation.")
        if args.confirm_budget and args.action != "submit":
            raise ValueError("--confirm-budget is valid only on submission.")
        if args.mis_solver_id != SOLVER_ID:
            raise ValueError(f"This command requires --mis-solver-id={SOLVER_ID}.")
        root = Path(args.output_root)
        journals = root / ".braket-jobs"
        journal_dir = journals / args.run_id
        if (journals / f"{args.run_id}.sqlite3").exists():
            raise ValueError("This ID belongs to a historical run; use 'braket ptf12' to recover or cancel it.")
        _check_target(args.device_arn)

        def client_for_round(round_index):
            return BraketJobClient(_client_options(args, journal_dir, round_index))

        if args.action == "cancel":
            if args.round_index is None or args.round_index < 0:
                raise ValueError("Cancellation requires an explicit non-negative --round-index.")
            client = client_for_round(args.round_index)
            arn = client.recover()
            if not arn:
                raise ValueError("No correlated job available to cancel for that round.")
            print(client.cancel(arn))
            return 0

        if args.asset_count is None:
            raise ValueError("Pass --asset-count for the configured portfolio, or use 'braket ptf12' "
                             "for the historical benchmark.")
        validate_args(parser, args)
        if args.action == "submit" and not args.confirm_budget:
            raise ValueError("Review the preflight and AWS budget, then pass --confirm-budget.")
        qaoa = qaoa_config(args.reps, args.max_evaluations, args.evaluation_shots, args.final_shots)
        wait = args.local_wait_seconds
        if wait is None or not isfinite(wait) or wait <= 0:
            raise ValueError("--local-wait-seconds must be finite and positive.")

        kwargs = portfolio_run_kwargs(args)
        reduction_policy = kwargs.pop("reduction_policy")
        export_enabled = kwargs.pop("model_export_enabled")
        export_path = kwargs.pop("model_export_path")
        inputs = build_synthetic_portfolio_inputs(args.run_id, **kwargs)
        resolved, metadata = configure_portfolio_inputs(inputs, reduction_policy, export_enabled, export_path)
        max_rounds = resolved.reduction.max_reduction_rounds
        if max_rounds <= 0:
            raise ValueError("AWS Braket requires active reduction (--max-reduction-rounds > 0).")
        if resolved.reduction.num_source_mis_candidates > qaoa["final_shots"]:
            raise ValueError("The number of source MIS candidates cannot exceed the final shots.")
        execution = replace(
            resolved.mis_execution, random_seed=None, max_distinct_samples=qaoa["final_shots"],
            requested_solution_count=resolved.reduction.num_source_mis_candidates,
            requested_device_id=args.device_arn,
            provider_parameters={"qaoa": qaoa, "local_wait_seconds": wait},
        )
        resolved = replace(resolved, mis_execution=execution)
        validation = validate_resolved_run_config(resolved)
        if not validation.is_valid:
            raise ValueError("; ".join(issue.message for issue in validation.issues))
        canonical = build_canonical_mwis_problem(inputs.problem, inputs.adapter, resolved)
        identity = asdict(PortfolioIdentity(
            sha256_hex(inputs.problem), sha256_hex(canonical.graph.to_dict()),
            sha256_hex(canonical.qubo.to_dict()),
        ))
        client = client_for_round(0)
        if args.action == "preflight":
            estimate = resource_estimate(client.options, qaoa)
            report = client.preflight(
                qubit_count=len(canonical.qubo.node_order),
                shots=(qaoa["evaluation_shots"], qaoa["final_shots"]),
            )
            if report["device_type"] != ("SIMULATOR" if args.device_arn == SV1_ARN else "QPU"):
                raise BraketClientError("Device type reported by Braket does not match the requested target.")
            print(json.dumps({
                "aws": report, "problem_identity": identity, "qaoa": qaoa,
                "asset_count": args.asset_count, "first_round_qubit_count": len(canonical.qubo.node_order),
                "max_reduction_rounds": max_rounds,
                "classical_solver_id": resolved.classical_solve.classical_solver_id,
                "resource_estimate_per_job": estimate,
                "max_jobs": max_rounds,
                "max_total_shots": max_rounds * estimate["device"]["max_total_shots"],
            }, indent=2))
            return 0

        resume = args.action == "recover"
        publish = args.publish_run_id or args.run_id
        if resume and not args.publish_run_id and (root / publish).exists():
            publish = f"{publish}_recovered"
        _require_identifier(publish, "publish_run_id")
        if (root / publish).exists():
            raise ValueError(f"Run directory already exists: {root / publish}")
        configure_logging(args.log_config)
        binding_config = replace(resolved, mis_execution=replace(execution, provider_parameters={"qaoa": qaoa}))
        binding_options = asdict(client.options)
        del binding_options["journal_path"]
        _bind_run(journal_dir, sha256_hex({
            "identity": identity, "config": binding_config, "options": binding_options,
            "metadata": metadata,
        }), recover=resume)
        run = run_experiment(
            UNIFIED_EXPERIMENT_ID, inputs.problem, inputs.adapter,
            replace(resolved, run_identity=replace(resolved.run_identity, run_id=publish)),
            output_root=root,
            experiment_metadata={**metadata, "problem_identity": identity, "braket_run_id": args.run_id},
            mis_solver_registry=MISSolverRegistry(braket_factory=lambda: AWSBraketHybridMISBackend(
                client=client, round_client_factory=client_for_round, resume=resume,
            )),
        )
        print(f"{run.result.run_result.run_status.value}: {run.run_directory}")
        return 0 if run.result.run_result.run_status is RunStatus.SUCCESS else 1
    except (ValueError, KeyError, TypeError, OSError, ImportError, sqlite3.Error,
            BraketClientError, LoggingConfigError) as error:
        print(f"Braket: {error}", file=sys.stderr)
        return 1