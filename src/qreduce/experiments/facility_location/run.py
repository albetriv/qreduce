"""Command-line entry point for facility location experiments."""

import argparse
import sys
from hashlib import sha256
from pathlib import Path
from time import perf_counter

from qreduce.config import (
    DEFAULT_CLASSICAL_TIME_LIMIT_SECONDS,
    DEFAULT_END_TO_END_RUNTIME_SECONDS,
    validate_timeout_value,
)
from qreduce.experiments._cli_logging import log_run_command
from qreduce.experiments.ibm_options import validate_ibm_options
from qreduce.experiments.mis_options import validate_mis_selection
from qreduce.experiments.runner import run_experiment
from qreduce.logging_config import (
    LoggingConfigError,
    configure_logging,
    get_default_config_path,
)
from qreduce.models import (
    ClassicalSolveOptions,
    LambdaEdgePolicy,
    MISExecutionOptions,
    ReductionPolicy,
    ResolvedRunConfig,
    RunIdentity,
)
from qreduce.status import PostcheckMode

from .adapter import FacilityLocationAdapter
from .datasets import identify_reference, parse_or_library
from .graph_policy import FacilityLocationGraphPolicy


def _validate_dwave_reads(rounds, mis_solver, mis_num_reads):
    if mis_num_reads is None:
        return
    if rounds <= 0 or mis_solver != "dwave_simulated_annealing":
        raise ValueError("--mis-num-reads requires active reduction with --mis-solver dwave_simulated_annealing.")
    if type(mis_num_reads) is not int or mis_num_reads < 1:
        raise ValueError("--mis-num-reads must be a positive integer.")


def run(
    instance,
    run_id,
    *,
    output_root="outputs/facility_location",
    rounds=0,
    solver="scip",
    mis_solver=None,
    max_distinct_samples=None,
    mis_num_reads=None,
    seed=7,
    ibm_shots=None,
    ibm_seed=None,
    max_end_to_end_runtime_seconds=None,
    classical_time_limit=None,
    cap=None,
    protect_all=False,
    recovery_attempts=0,
    min_reduction_ratio=0.1,
    policy=None,
    model_export=False,
    command_line: str | None = None,
):
    """Run a facility location experiment.

    Args:
        instance: Path to the OR-Library instance file.
        run_id: Unique run identifier.
        output_root: Root directory for experiment artifacts.
        rounds: Maximum reduction rounds (0=baseline).
        solver: Classical solver ID ('scip' or 'cplex').
        mis_solver: Explicit MIS solver ID when reduction is active.
        max_distinct_samples: Optional positive limit on distinct samples processed.
        mis_num_reads: Optional positive D-Wave read count (default: 1).
        seed: Random seed.
        max_end_to_end_runtime_seconds: Pipeline time limit in seconds. 0 means no global limit.
            If None, uses the default of 60 seconds.
        classical_time_limit: Per-solve time limit in seconds. 0 means no limit.
            If None, uses the default of 60 seconds.
        cap: Maximum items in candidate domain.
        protect_all: Protect all facilities from exclusion.
        recovery_attempts: Maximum recovery attempts.
        min_reduction_ratio: Minimum reduction ratio.
        policy: Graph policy.
        model_export: Whether to export the residual model.
        command_line: Optional invocation to persist alongside the run artifacts.

    Returns:
        ExperimentRun with the run directory and result.
    """
    validate_mis_selection(rounds, mis_solver, max_distinct_samples)
    _validate_dwave_reads(rounds, mis_solver, mis_num_reads)
    validate_ibm_options(mis_solver, ibm_shots, ibm_seed)
    if mis_solver == "ibm_local_simulator":
        validate_ibm_options(mis_solver, None, ibm_seed if ibm_seed is not None else seed)
    provider_parameters = {}
    if mis_solver == "ibm_local_simulator":
        provider_parameters["shots"] = 100 if ibm_shots is None else ibm_shots
    if mis_num_reads is not None:
        provider_parameters["num_reads"] = mis_num_reads
    started = perf_counter()
    data = Path(instance).read_bytes()
    problem = parse_or_library(data.decode("ascii"))
    parse_seconds = perf_counter() - started

    # Resolve defaults
    resolved_runtime = DEFAULT_END_TO_END_RUNTIME_SECONDS if max_end_to_end_runtime_seconds is None else max_end_to_end_runtime_seconds
    resolved_time_limit = DEFAULT_CLASSICAL_TIME_LIMIT_SECONDS if classical_time_limit is None else classical_time_limit

    policy = policy or FacilityLocationGraphPolicy()
    config = ResolvedRunConfig(
        schema_version="1.0",
        reduction=ReductionPolicy(
            max_reduction_rounds=rounds,
            candidate_domain_min_items=1,
            candidate_domain_max_items=cap if cap is not None else len(problem.capacities),
            num_source_mis_candidates=1,
            min_reduction_ratio=min_reduction_ratio,
            target_binary_variables=1,
            max_end_to_end_runtime_seconds=resolved_runtime,
            recovery_policy_on_domain_too_small="retry_with_larger_domain" if recovery_attempts else "fail",
            recovery_policy_on_infeasible="retry_with_larger_domain" if recovery_attempts else "fail",
            max_recovery_attempts=recovery_attempts,
        ),
        lambda_edge=2.0,
        lambda_edge_policy=LambdaEdgePolicy("standard", "1", 2.0),
        allow_noncertifying_penalty=False,
        mis_solver_id=mis_solver if rounds else None,
        mis_execution=MISExecutionOptions(
            random_seed=ibm_seed if mis_solver == "ibm_local_simulator" and ibm_seed is not None else seed,
            max_distinct_samples=max_distinct_samples,
            repair_enabled=False,
            repair_max_iterations=0,
            minimum_candidate_jaccard_distance=0.0,
            exact_solver_max_variables=20,
            provider_parameters=provider_parameters,
        ) if rounds else None,
        classical_solve=ClassicalSolveOptions(
            classical_solver_id=solver,
            time_limit_seconds=resolved_time_limit,
            mip_gap_tolerance=None,
            threads=1,
            model_export_enabled=model_export,
            primal_feasibility_tolerance=1e-6,
            integrality_tolerance=1e-6,
            objective_recomputation_absolute_tolerance=1e-6,
            objective_recomputation_relative_tolerance=1e-6,
            postcheck_mode=PostcheckMode.STRICT,
            random_seed=seed,
        ),
        run_identity=RunIdentity(run_id),
    )
    metadata = {
        "input_path": str(Path(instance).resolve()),
        "sha256": sha256(data).hexdigest(),
        "reference": identify_reference(data),
        "parse_seconds": parse_seconds,
        "graph_policy": policy,
        "formulation": "fractional-capacitated-v1",
        "graph_build_seconds": 0.0,
    }
    adapter = FacilityLocationAdapter(policy, protect_all=protect_all, timing_metadata=metadata)
    return run_experiment(
        "facility-location",
        problem,
        adapter,
        config,
        output_root=output_root,
        experiment_metadata=metadata,
        command_line=command_line,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("instance")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output-root", default="outputs/facility_location")
    parser.add_argument("--log-config", metavar="PATH",
                        help="Path to YAML logging configuration file.")
    parser.add_argument("--rounds", type=int, default=0)
    parser.add_argument("--solver", default="scip")
    parser.add_argument("--mis-solver", help="MIS solver ID (required when reduction is active).")
    parser.add_argument("--max-distinct-samples", type=int, help="Positive MIS processing limit (defaults to the final sampling budget).")
    parser.add_argument("--mis-num-reads", type=int, help="D-Wave reads with active reduction (default: 1).")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--ibm-shots", type=int, help="IBM Aer shots (default: 100).")
    parser.add_argument("--ibm-seed", type=int, help="IBM Aer simulator seed (default: --seed).")
    parser.add_argument(
        "--max-end-to-end-runtime-seconds",
        dest="max_end_to_end_runtime_seconds",
        type=float,
        default=None,
        help="Pipeline time limit in seconds. 0 means no global limit. Default: 60.0.",
    )
    parser.add_argument(
        "--classical-time-limit-seconds",
        type=float,
        default=None,
        help="Per-solve time limit in seconds. 0 means no limit. Default: 60.0.",
    )
    parser.add_argument("--cap", type=int)
    parser.add_argument("--protect-all", action="store_true")
    parser.add_argument("--recovery-attempts", type=int, default=0)
    parser.add_argument("--min-reduction-ratio", type=float, default=0.1)
    parser.add_argument("--model-export", action="store_true")
    parser.add_argument("--alpha", type=float, default=0.5)
    parser.add_argument("--epsilon", type=float, default=0.01)
    parser.add_argument("--profile-fraction", type=float, default=0.5)
    parser.add_argument("--overlap-threshold", type=float, default=0.5)
    parser.add_argument("--capacity-difference", type=float, default=0.25)
    args = parser.parse_args()
    try:
        validate_mis_selection(args.rounds, args.mis_solver, args.max_distinct_samples)
        _validate_dwave_reads(args.rounds, args.mis_solver, args.mis_num_reads)
        validate_ibm_options(args.mis_solver, args.ibm_shots, args.ibm_seed)
        if args.mis_solver == "ibm_local_simulator":
            validate_ibm_options(
                args.mis_solver, None, args.ibm_seed if args.ibm_seed is not None else args.seed
            )
    except ValueError as exc:
        parser.error(str(exc))

    # Validate time parameters - reject booleans, NaN, infinity
    if args.max_end_to_end_runtime_seconds is not None:
        error = validate_timeout_value(args.max_end_to_end_runtime_seconds, "--max-end-to-end-runtime-seconds")
        if error:
            print(f"Error: {error}", file=sys.stderr)
            raise SystemExit(1)
    if args.classical_time_limit_seconds is not None:
        error = validate_timeout_value(args.classical_time_limit_seconds, "--classical-time-limit-seconds")
        if error:
            print(f"Error: {error}", file=sys.stderr)
            raise SystemExit(1)

    # Configure logging
    # Precedence: 1) --log-config, 2) QREDUCE_LOG_CONFIG env var, 3) repository default
    try:
        if args.log_config:
            # Explicit CLI argument takes precedence
            configure_logging(args.log_config)
        else:
            # Let configure_logging handle env var and default
            config_path = configure_logging()
            if config_path is None:
                # No env var set; try repository default
                default_path = get_default_config_path()
                if default_path:
                    configure_logging(default_path)
    except (FileNotFoundError, LoggingConfigError) as e:
        print(f"Error: {e}", file=sys.stderr)
        raise SystemExit(1) from None

    command_line = log_run_command(args.run_id) if __name__ == "__main__" else None

    policy = FacilityLocationGraphPolicy(
        args.alpha,
        args.epsilon,
        args.profile_fraction,
        args.overlap_threshold,
        args.capacity_difference,
    )
    result = run(
        args.instance,
        args.run_id,
        output_root=args.output_root,
        rounds=args.rounds,
        solver=args.solver,
        mis_solver=args.mis_solver,
        max_distinct_samples=args.max_distinct_samples,
        mis_num_reads=args.mis_num_reads,
        seed=args.seed,
        ibm_shots=args.ibm_shots,
        ibm_seed=args.ibm_seed,
        max_end_to_end_runtime_seconds=args.max_end_to_end_runtime_seconds,
        classical_time_limit=args.classical_time_limit_seconds,
        cap=args.cap,
        protect_all=args.protect_all,
        recovery_attempts=args.recovery_attempts,
        min_reduction_ratio=args.min_reduction_ratio,
        model_export=args.model_export,
        command_line=command_line,
        policy=policy,
    )
    print(result.run_directory)
    print(result.result.run_result.run_status.value)
    if result.result.run_result.run_status.value not in {"success", "partial_success"}:
        raise SystemExit(1)


if __name__ == "__main__":
    main()