"""Build the Braket PTF12 instance and expose explicit Braket lifecycle commands."""

import argparse
import json
import sys
from dataclasses import asdict
from math import isfinite
from pathlib import Path

from qreduce.artifacts.metadata import sha256_hex
from qreduce.config import validate_resolved_run_config
from qreduce.experiments.artifacts import ExperimentArtifactError, load_experiment_run
from qreduce.experiments.portfolio_mv.adapter import MeanVariancePortfolioAdapter
from qreduce.experiments.portfolio_mv.execution import UNIFIED_EXPERIMENT_ID
from qreduce.experiments.portfolio_mv.identity import (
    PortfolioIdentity,
    loaded_portfolio_identity,
    portfolio_identity,
    require_matching_identity,
)
from qreduce.experiments.portfolio_mv.inputs import DEFAULT_PORTFOLIO_OUTPUT_ROOT
from qreduce.experiments.portfolio_mv.models import (
    PortfolioGraphPolicy,
    PortfolioProblem,
)
from qreduce.experiments.runner import _require_identifier, run_experiment
from qreduce.models import (
    ClassicalSolveOptions,
    LambdaEdgePolicy,
    MISExecutionOptions,
    PolicyProvenance,
    ReductionPolicy,
    ResolvedRunConfig,
    RunIdentity,
)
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
from qreduce.status import PolicySelectionStatus, PostcheckMode, RunStatus

PTF12_REDUCED_RUNS = ("ptf_12_reduce_aer", "ptf_12_reduce_qpu", "ptf_12_reduce_pulser")
PTF12_BASELINE = "ptf_12_classic"
PTF12_IDENTITY = PortfolioIdentity(
    "6b6809864511b4d5f562af9d0b0b4fbf124640243c2c36e663e50bf4c391df37",
    "cb5c00431e8c548ae77a97c3a6f8ec406bad6b2a67dba99026d95f93b4a2f530",
    "7ae0291ab3ea4678220b0fd2ef7cf9f06bd16f25b0fe0e29b58780218ef3c415",
)


def build_braket_ptf12_inputs(
    run_id, device_arn, config, local_wait_seconds, *,
    reference_root=DEFAULT_PORTFOLIO_OUTPUT_ROOT,
):
    """Replay the saved PTF12 problem and policy, failing closed before AWS."""
    _require_identifier(run_id, "run_id")
    root = Path(reference_root)
    reference, *peers = [load_experiment_run(root / name) for name in PTF12_REDUCED_RUNS]
    for saved in (reference, *peers):
        require_matching_identity(PTF12_IDENTITY, loaded_portfolio_identity(saved))
        for key in ("reduction", "classical_solve", "lambda_edge", "lambda_edge_policy", "allow_noncertifying_penalty"):
            if saved.config[key] != reference.config[key]:
                raise ValueError(f"PTF12 reference policy mismatch: {saved.run_directory.name}/{key}.")
    baseline = load_experiment_run(root / PTF12_BASELINE)
    if not baseline.is_classical_only or baseline.round_results or baseline.problem != reference.problem:
        raise ValueError("The PTF12 classical baseline must match the original problem.")
    saved_config = reference.config
    problem = PortfolioProblem(**reference.problem)
    graph_policy = PortfolioGraphPolicy(**reference.experiment_metadata["portfolio_graph_policy"])
    adapter = MeanVariancePortfolioAdapter(graph_policy)
    reduction = ReductionPolicy(**saved_config["reduction"])
    lambda_edge = saved_config["lambda_edge"]
    if reduction.max_reduction_rounds != 1 or lambda_edge != 2.0:
        raise ValueError("PTF12 requires one reduction round and lambda_edge = 2.0.")
    classical = dict(saved_config["classical_solve"])
    classical["postcheck_mode"] = PostcheckMode(classical["postcheck_mode"])
    provenance = dict(saved_config["policy_provenance"])
    if provenance.get("policy_selection_status") is not None:
        provenance["policy_selection_status"] = PolicySelectionStatus(provenance["policy_selection_status"])
    resolved = ResolvedRunConfig(
        schema_version=saved_config["schema_version"],
        reduction=reduction,
        lambda_edge=lambda_edge,
        lambda_edge_policy=LambdaEdgePolicy(**saved_config["lambda_edge_policy"]),
        allow_noncertifying_penalty=saved_config["allow_noncertifying_penalty"],
        mis_solver_id=SOLVER_ID,
        mis_execution=MISExecutionOptions(
            requested_solution_count=1,
            random_seed=None,
            max_distinct_samples=config["final_shots"],
            repair_enabled=False,
            repair_max_iterations=0,
            minimum_candidate_jaccard_distance=0.0,
            exact_solver_max_variables=20,
            requested_device_id=device_arn,
            provider_parameters={"qaoa": config, "local_wait_seconds": local_wait_seconds},
        ),
        classical_solve=ClassicalSolveOptions(**classical),
        run_identity=RunIdentity(run_id),
        policy_provenance=PolicyProvenance(**provenance),
    )
    validation = validate_resolved_run_config(resolved)
    if not validation.is_valid:
        raise ValueError("; ".join(issue.message for issue in validation.issues))
    canonical = build_canonical_mwis_problem(problem, adapter, resolved)
    if (
        len(canonical.graph.node_ids) != 12
        or len(canonical.graph.edges) != 2
    ):
        raise ValueError("Expected the Braket PTF12 case: 12 nodes and 2 edges.")
    identity = PortfolioIdentity(
        sha256_hex(problem),
        sha256_hex(canonical.graph.to_dict()),
        sha256_hex(canonical.qubo.to_dict()),
    )
    require_matching_identity(PTF12_IDENTITY, identity)
    metadata = {
        "execution_mode": "single_pass",
        "generation_policy": reference.experiment_metadata.get("generation_policy"),
        "portfolio_graph_policy": asdict(graph_policy),
        "braket_reference_runs": [*PTF12_REDUCED_RUNS, PTF12_BASELINE],
    }
    return problem, adapter, resolved, metadata, identity


def run_ptf12_braket(
    *,
    output_root,
    run_id,
    client,
    config,
    local_wait_seconds,
    resume=False,
    needs_sdk=True,
    sv1_run=None,
    qpu_budget_note=None,
    reference_root=DEFAULT_PORTFOLIO_OUTPUT_ROOT,
):
    """Run the fixed PTF12 pipeline, publishing results separately from the durable journal."""
    if (
        type(local_wait_seconds) not in (int, float)
        or not isfinite(local_wait_seconds)
        or local_wait_seconds <= 0
    ):
        raise ValueError("Local Braket wait must be finite and positive.")
    problem, adapter, resolved, metadata, identity = build_braket_ptf12_inputs(
        run_id,
        client.options.device_arn,
        config,
        local_wait_seconds,
        reference_root=reference_root,
    )
    _check_target(client.options.device_arn, config, identity, sv1_run, qpu_budget_note)
    identity_record = asdict(identity)
    return run_experiment(
        UNIFIED_EXPERIMENT_ID,
        problem,
        adapter,
        resolved,
        output_root=output_root,
        experiment_metadata={
            **metadata,
            "braket_sv1_reference": str(sv1_run) if sv1_run else None,
            "braket_qpu_budget_note": qpu_budget_note,
            "problem_identity": identity_record,
        },
        mis_solver_registry=MISSolverRegistry(
            braket_factory=lambda: AWSBraketHybridMISBackend(
                client=client,
                expected_identity=identity_record,
                needs_sdk=needs_sdk,
                resume=resume,
            )
        ),
    )


def _check_target(device, config, identity, sv1_run, qpu_budget_note):
    if device == SV1_ARN:
        if sv1_run or qpu_budget_note:
            raise ValueError(
                "SV1 does not accept a hardware comparison or budget note."
            )
        return
    if ":device/qpu/" not in device:
        raise ValueError(
            "Select SV1 or an explicit Braket QPU ARN; no fallback is permitted."
        )
    if not sv1_run:
        raise ValueError(
            "A validated completed PTF12 SV1 run is required before choosing a QPU."
        )
    from qreduce.notebooks.portfolio_mv_braket import load_braket_ptf12

    sv1_path = Path(sv1_run).resolve()
    validated = load_braket_ptf12(
        sv1_path.parent, sv1_path.name, device_type="SIMULATOR"
    )
    if validated.status != "validato":
        raise ValueError(
            f"SV1 has not passed the offline evidence gate: {validated.message}"
        )
    require_matching_identity(identity, portfolio_identity(sv1_path))
    qaoa = validated.metadata["qaoa"]
    if any(qaoa[key] != config[key] for key in ("reps", "initial_parameters")):
        raise ValueError(
            "QPU and SV1 must use the same logical circuit depth and initial parameters."
        )
    if qaoa != config and not (qpu_budget_note and qpu_budget_note.strip()):
        raise ValueError(
            "Explain any QPU evaluation or shot differences with --qpu-budget-note."
        )


def braket_main(argv):
    """Handle read-only preflight, explicit submission, recovery, or cancellation."""
    parser = argparse.ArgumentParser(prog="portfolio_mv braket", description=__doc__)
    parser.add_argument("action", choices=("preflight", "submit", "recover", "cancel"))
    parser.add_argument("--mis-solver-id", choices=(SOLVER_ID,), default=SOLVER_ID)
    parser.add_argument(
        "--run-id", required=True, help="Stable submission/journal identifier."
    )
    parser.add_argument(
        "--publish-run-id",
        help="Artifact ID on recovery, if the first attempt was published.",
    )
    parser.add_argument("--output-root", default=DEFAULT_PORTFOLIO_OUTPUT_ROOT)
    parser.add_argument("--reference-root", default=DEFAULT_PORTFOLIO_OUTPUT_ROOT,
                        help="Local directory containing the four canonical PTF12 reference runs.")
    for name in ("device-arn", "region"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--profile")
    parser.add_argument("--instance-type", default="ml.m5.large")
    parser.add_argument("--s3-prefix", default="qreduce/braket")
    parser.add_argument("--remote-runtime-seconds", type=int, required=True)
    parser.add_argument("--local-wait-seconds", type=float)
    for name in ("reps", "max-evaluations", "evaluation-shots", "final-shots"):
        parser.add_argument(f"--{name}", type=int)
    parser.add_argument(
        "--confirm-budget",
        action="store_true",
        help="Confirm the separately reviewed AWS budget.",
    )
    parser.add_argument(
        "--sv1-run", help="Local verified SV1 artifact directory required for hardware."
    )
    parser.add_argument(
        "--qpu-budget-note",
        help="Explain changes in shots or evaluation limit versus SV1.",
    )
    args = parser.parse_args(argv)
    try:
        _require_identifier(args.run_id, "run_id")
        if args.publish_run_id and args.action != "recover":
            raise ValueError("--publish-run-id is valid only on recovery.")
        root = Path(args.output_root)
        client = BraketJobClient(
            BraketJobOptions(
                device_arn=args.device_arn,
                role_arn=None,
                bucket=None,
                job_name=args.run_id.replace("_", "-"),
                journal_path=root / ".braket-jobs" / f"{args.run_id}.sqlite3",
                region=args.region,
                profile=args.profile,
                s3_prefix=args.s3_prefix,
                instance_type=args.instance_type,
                max_runtime_seconds=args.remote_runtime_seconds,
            )
        )
        if args.action == "cancel":
            arn = client.recover()
            if not arn:
                raise ValueError("No correlated job available to cancel.")
            print(client.cancel(arn))
            return 0
        config = qaoa_config(
            args.reps, args.max_evaluations, args.evaluation_shots, args.final_shots
        )
        wait = args.local_wait_seconds
        if wait is None or not isfinite(wait) or wait <= 0:
            raise ValueError("--local-wait-seconds must be finite and positive.")
        if args.action == "preflight":
            *_, identity = build_braket_ptf12_inputs(
                args.run_id, args.device_arn, config, wait, reference_root=args.reference_root
            )
            _check_target(
                args.device_arn,
                config,
                identity,
                args.sv1_run,
                args.qpu_budget_note,
            )
            report = client.preflight(
                qubit_count=12, shots=(args.evaluation_shots, args.final_shots)
            )
            print(
                json.dumps(
                    {
                        "aws": report,
                        "problem_identity": asdict(identity),
                        "qaoa": config,
                        "resource_estimate": resource_estimate(client.options, config),
                    },
                    indent=2,
                )
            )
            return 0
        if args.action == "submit" and not args.confirm_budget:
            raise ValueError(
                "Review the preflight and current AWS pricing, then pass --confirm-budget explicitly."
            )
        publish = args.publish_run_id or args.run_id
        if (
            args.action == "recover"
            and not args.publish_run_id
            and (root / publish).exists()
        ):
            publish = f"{publish}_recovered"
        run = run_ptf12_braket(
            output_root=root,
            run_id=publish,
            client=client,
            config=config,
            local_wait_seconds=wait,
            resume=args.action == "recover",
            sv1_run=args.sv1_run,
            qpu_budget_note=args.qpu_budget_note,
            reference_root=args.reference_root,
        )
        print(f"{run.result.run_result.run_status.value}: {run.run_directory}")
        return 0 if run.result.run_result.run_status is RunStatus.SUCCESS else 1
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        ImportError,
        BraketClientError,
        ExperimentArtifactError,
    ) as error:
        print(f"Braket: {error}", file=sys.stderr)
        return 1
