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
from qreduce.experiments._cli_logging import log_run_command
from qreduce.experiments.configuration import validate_experiment_config
from qreduce.experiments.portfolio_mv.braket_ptf12 import _check_target
from qreduce.experiments.portfolio_mv.execution import (
    UNIFIED_EXPERIMENT_ID,
    configure_portfolio_inputs,
)
from qreduce.experiments.portfolio_mv.identity import PortfolioIdentity
from qreduce.experiments.portfolio_mv.inputs import build_synthetic_portfolio_inputs
from qreduce.experiments.runner import _require_identifier, run_experiment
from qreduce.reduction import build_canonical_mwis_problem
from qreduce.solving.mwis.aws_braket_backend import (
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


def _client_options(args, journal_dir, round_index, *, run_id=None):
    run_id = args.run_id if run_id is None else run_id
    suffix = f"-r{round_index}-{sha256(run_id.encode()).hexdigest()[:12]}"
    name = run_id.replace("_", "-")[: 50 - len(suffix)].rstrip("-") + suffix
    return BraketJobOptions(
        device_arn=args.braket_device_arn,
        role_arn=None,
        bucket=None,
        job_name=name,
        journal_path=journal_dir / f"round-{round_index}.sqlite3",
        region=args.braket_region,
        profile=args.braket_profile,
        instance_type=args.braket_instance_type,
        s3_prefix=args.braket_s3_prefix,
        max_runtime_seconds=args.braket_remote_runtime_seconds,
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
                db.execute(
                    "CREATE TABLE IF NOT EXISTS braket_run "
                    "(id INTEGER PRIMARY KEY CHECK(id = 1), fingerprint TEXT NOT NULL)"
                )
                db.execute(
                    "INSERT OR IGNORE INTO braket_run VALUES (1, ?)", (fingerprint,)
                )
            row = db.execute(
                "SELECT fingerprint FROM braket_run WHERE id = 1"
            ).fetchone()
            if row != (fingerprint,):
                raise ValueError(
                    "Braket run ID is bound to a different configuration; "
                    "use the original settings or a new ID for submission."
                )
    finally:
        db.close()


def validate_braket_options(args):
    """Fail closed before creating clients or looking up existing AWS jobs."""
    if args.action != "preflight":
        if args.run_id is None:
            raise ValueError("AWS Braket requires --run-id for this action")
        _require_identifier(args.run_id, "run_id")
        if not re.fullmatch(
            r"[A-Za-z0-9](?:[A-Za-z0-9_-]{0,48}[A-Za-z0-9])?", args.run_id
        ):
            raise ValueError(
                "Braket run ID must have 1-50 ASCII letters, digits, underscores or "
                "hyphens, beginning and ending with a letter or digit."
            )
    for name in ("device_arn", "region", "remote_runtime_seconds"):
        if getattr(args, f"braket_{name}") is None:
            raise ValueError(f"AWS Braket requires --braket-{name.replace('_', '-')}")
    _check_target(args.braket_device_arn)
    if args.action == "cancel":
        if args.braket_round_index is None or args.braket_round_index < 0:
            raise ValueError(
                "Cancellation requires an explicit non-negative --braket-round-index"
            )
        return
    if getattr(args, "max_reduction_rounds", 1) == 0:
        raise ValueError(
            "AWS Braket requires active reduction (--max-reduction-rounds > 0)"
        )
    for name in ("reps", "max_evaluations", "evaluation_shots", "final_shots"):
        if getattr(args, f"braket_{name}") is None:
            raise ValueError(f"AWS Braket requires --braket-{name.replace('_', '-')}")
    wait = args.braket_local_wait_seconds
    if wait is None or not isfinite(wait) or wait <= 0:
        raise ValueError(
            "--braket-local-wait-seconds is required and must be finite and positive"
        )


def execute_braket(args, kwargs=None):
    """Perform read-only preflight, confirmed execution, recovery, or cancellation."""
    if args.action not in ("run", "preflight", "recover", "cancel"):
        raise ValueError("Unsupported Braket action")
    if args.action == "run" and not getattr(args, "confirm_remote_submit", False):
        raise ValueError("Review the AWS budget, then pass --confirm-remote-submit")
    try:
        # Preflight uses a synthetic name to validate job options without needing a journal ID.
        run_id = "preflight" if args.action == "preflight" else args.run_id
        root = Path(args.output_root)
        journals = root / ".braket-jobs"
        journal_dir = journals / run_id
        if args.action != "preflight" and (journals / f"{run_id}.sqlite3").exists():
            raise ValueError(
                "This ID belongs to a historical Braket run; use the PTF12 Python API."
            )

        def client_for_round(round_index):
            return BraketJobClient(
                _client_options(args, journal_dir, round_index, run_id=run_id)
            )

        if args.action == "cancel":
            client = client_for_round(args.braket_round_index)
            arn = client.recover()
            if not arn:
                raise ValueError(
                    "No correlated job available to cancel for that round."
                )
            print(client.cancel(arn))
            return 0

        qaoa = qaoa_config(
            args.braket_reps,
            args.braket_max_evaluations,
            args.braket_evaluation_shots,
            args.braket_final_shots,
        )
        wait = args.braket_local_wait_seconds
        kwargs = dict(kwargs)
        reduction_policy = kwargs["reduction_policy"]
        export_enabled = kwargs.pop("model_export_enabled")
        export_path = kwargs.pop("model_export_path")
        inputs = build_synthetic_portfolio_inputs(run_id, **kwargs)
        resolved, metadata = configure_portfolio_inputs(
            inputs, reduction_policy, export_enabled, export_path
        )
        max_rounds = resolved.reduction.max_reduction_rounds
        if max_rounds <= 0:
            raise ValueError(
                "AWS Braket requires active reduction (--max-reduction-rounds > 0)."
            )
        execution = replace(
            resolved.mis_execution,
            random_seed=None,
            requested_device_id=args.braket_device_arn,
            provider_parameters={"qaoa": qaoa, "local_wait_seconds": wait},
        )
        resolved = replace(resolved, mis_execution=execution)
        # The runner supplies the actual path (and stages the write); validate
        # the logical default here without changing the saved run fingerprint.
        validation_config = resolved
        if export_enabled and export_path is None:
            validation_config = replace(
                resolved,
                classical_solve=replace(
                    resolved.classical_solve,
                    model_export_path="residual_model.lp",
                ),
            )
        validation = validate_experiment_config(validation_config)
        if not validation.is_valid:
            raise ValueError("; ".join(issue.message for issue in validation.issues))
        canonical = build_canonical_mwis_problem(
            inputs.problem, inputs.adapter, resolved.for_round(0)
        )
        identity = asdict(
            PortfolioIdentity(
                sha256_hex(inputs.problem),
                sha256_hex(canonical.graph.to_dict()),
                sha256_hex(canonical.qubo.to_dict()),
            )
        )
        if args.action == "preflight":
            client = client_for_round(0)
            estimate = resource_estimate(client.options, qaoa)
            report = client.preflight(
                qubit_count=len(canonical.qubo.node_order),
                shots=(qaoa["evaluation_shots"], qaoa["final_shots"]),
            )
            if report["device_type"] != (
                "SIMULATOR" if args.braket_device_arn == SV1_ARN else "QPU"
            ):
                raise BraketClientError(
                    "Device type reported by Braket does not match the requested target."
                )
            print(
                json.dumps(
                    {
                        "aws": report,
                        "problem_identity": identity,
                        "qaoa": qaoa,
                        "asset_count": args.asset_count,
                        "first_round_qubit_count": len(canonical.qubo.node_order),
                        "max_reduction_rounds": max_rounds,
                        "classical_solver_id": resolved.classical_solve.classical_solver_id,
                        "resource_estimate_per_job": estimate,
                        "max_jobs": max_rounds,
                        "max_total_shots": max_rounds
                        * estimate["device"]["max_total_shots"],
                    },
                    indent=2,
                )
            )
            return 0

        resume = args.action == "recover"
        publish_override = getattr(args, "braket_publish_run_id", None)
        publish = publish_override or run_id
        if resume and not publish_override and (root / publish).exists():
            publish = f"{publish}_recovered"
        _require_identifier(publish, "publish_run_id")
        if (root / publish).exists():
            raise ValueError(f"Run directory already exists: {root / publish}")
        client = client_for_round(0)
        binding_config = replace(
            resolved,
            mis_execution=replace(execution, provider_parameters={"qaoa": qaoa}),
        )
        binding_options = asdict(client.options)
        del binding_options["journal_path"]
        _bind_run(
            journal_dir,
            sha256_hex(
                {
                    "identity": identity,
                    "config": binding_config,
                    "options": binding_options,
                    "metadata": metadata,
                }
            ),
            recover=resume,
        )
        command_line = log_run_command(publish) if resume else args.command_line
        run = run_experiment(
            UNIFIED_EXPERIMENT_ID,
            inputs.problem,
            inputs.adapter,
            replace(
                resolved, run_identity=replace(resolved.run_identity, run_id=publish)
            ),
            output_root=root,
            command_line=command_line,
            experiment_metadata={
                **metadata,
                "problem_identity": identity,
                "braket_run_id": run_id,
            },
            mis_solver_registry=MISSolverRegistry(
                braket_factory=lambda: AWSBraketHybridMISBackend(
                    client=client,
                    round_client_factory=client_for_round,
                    resume=resume,
                )
            ),
        )
        print(f"{run.result.run_result.run_status.value}: {run.run_directory}")
        return 0 if run.result.run_result.run_status is RunStatus.SUCCESS else 1
    except (
        KeyError,
        TypeError,
        OSError,
        ImportError,
        sqlite3.Error,
        BraketClientError,
    ) as error:
        print(f"Braket: {error}", file=sys.stderr)
        return 1
