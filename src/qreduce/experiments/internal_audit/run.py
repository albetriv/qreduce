"""Command-line entry point for internal audit experiments."""

import argparse
import sys
from hashlib import sha256
from pathlib import Path
from time import perf_counter

from qreduce.config import validate_chain_strength, validate_timeout_value
from qreduce.experiments._cli_logging import log_run_command
from qreduce.experiments.configuration import (
    DEFAULT_CLASSICAL_TIME_LIMIT_SECONDS,
    DEFAULT_END_TO_END_RUNTIME_SECONDS,
    ExperimentConfig,
    ExperimentReductionPolicy,
)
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
    RunIdentity,
)
from qreduce.status import PostcheckMode

from .adapter import InternalAuditAdapter
from .datasets import parse_or_library
from .formulation import FORMULATION
from .graph_policy import InternalAuditGraphPolicy

_MIS_SOLVER_ID = "dwave_simulated_annealing"
_CLASSICAL_SOLVER_IDS = ("scip", "cplex")
_EMBEDDING_PROFILES = ("none", "pegasus_p16", "zephyr_z12")
_RECOVERY_POLICIES = ("fail", "retry_with_larger_domain")
_INTEGER_MINIMUMS = {
    "max_reduction_rounds": 0,
    "candidate_domain_min_items": 0,
    "candidate_domain_max_items": 0,
    "num_source_mis_candidates": 1,
    "target_binary_variables": 0,
    "max_recovery_attempts": 0,
    "mis_num_reads": 1,
    "mis_num_sweeps": 1,
}
_MIS_OPTIONS = ("mis_solver_id", "mis_num_reads", "mis_num_sweeps", "mis_embedding_profile", "mis_chain_strength")
_RECOVERY_OPTIONS = ("recovery_policy_on_domain_too_small", "recovery_policy_on_infeasible")


def _validate_options(options):
    for name, minimum in _INTEGER_MINIMUMS.items():
        value = options[name]
        if value is None and name in ("candidate_domain_max_items", "mis_num_reads", "mis_num_sweeps"):
            continue
        if type(value) is not int or value < minimum:
            raise ValueError(f"--{name.replace('_', '-')} must be an integer >= {minimum}.")
    rounds = options["max_reduction_rounds"]
    solver_id = options["mis_solver_id"]
    if solver_id is not None and solver_id != _MIS_SOLVER_ID:
        raise ValueError(f"Unsupported MIS solver: {solver_id!r}. Only {_MIS_SOLVER_ID} is supported.")
    if rounds and solver_id is None:
        raise ValueError("An explicit MIS solver (--mis-solver-id) is required when reduction is active.")
    if not rounds:
        for name in _MIS_OPTIONS:
            if options[name] is not None:
                raise ValueError(f"--{name.replace('_', '-')} requires active reduction (--max-reduction-rounds > 0).")
    profile = options["mis_embedding_profile"]
    if profile is not None and profile not in _EMBEDDING_PROFILES:
        raise ValueError(f"--mis-embedding-profile must be one of {', '.join(_EMBEDDING_PROFILES)}.")
    if options["mis_chain_strength"] is not None:
        error = validate_chain_strength(options["mis_chain_strength"], embedding_profile=profile, solver_id=solver_id)
        if error:
            raise ValueError(f"--mis-chain-strength: {error}")
    if options["classical_solver_id"] not in _CLASSICAL_SOLVER_IDS:
        raise ValueError(f"--classical-solver-id must be one of {', '.join(_CLASSICAL_SOLVER_IDS)}.")
    maximum = options["candidate_domain_max_items"]
    if maximum is not None and options["candidate_domain_min_items"] > maximum:
        raise ValueError("--candidate-domain-min-items cannot exceed --candidate-domain-max-items.")
    ratio = options["min_reduction_ratio"]
    if type(ratio) not in (int, float) or not 0 <= ratio <= 1:
        raise ValueError("--min-reduction-ratio must be a number in [0, 1].")
    for name in _RECOVERY_OPTIONS:
        if options[name] not in _RECOVERY_POLICIES:
            raise ValueError(f"--{name.replace('_', '-')} must be one of {', '.join(_RECOVERY_POLICIES)}.")
    retry = any(options[name] != "fail" for name in _RECOVERY_OPTIONS)
    if not rounds and (retry or options["max_recovery_attempts"]):
        raise ValueError("Recovery requires active reduction (--max-reduction-rounds > 0).")
    if options["max_recovery_attempts"] and not retry:
        raise ValueError("--max-recovery-attempts > 0 requires at least one recovery policy other than fail.")
    if retry and not options["max_recovery_attempts"]:
        raise ValueError("A retry policy requires --max-recovery-attempts >= 1.")
    for name in ("max_end_to_end_runtime_seconds", "classical_time_limit_seconds"):
        if options[name] is not None:
            error = validate_timeout_value(options[name], f"--{name.replace('_', '-')}")
            if error:
                raise ValueError(error)


def run(
    instance,
    run_id,
    *,
    output_root="outputs/internal_audit",
    max_reduction_rounds=0,
    classical_solver_id="scip",
    mis_solver_id=None,
    mis_num_reads=None,
    mis_num_sweeps=None,
    mis_embedding_profile=None,
    mis_chain_strength=None,
    seed=7,
    max_end_to_end_runtime_seconds=None,
    classical_time_limit_seconds=None,
    candidate_domain_min_items=1,
    candidate_domain_max_items=None,
    num_source_mis_candidates=1,
    target_binary_variables=1,
    protect_all=False,
    recovery_policy_on_domain_too_small="fail",
    recovery_policy_on_infeasible="fail",
    max_recovery_attempts=0,
    min_reduction_ratio=0.1,
    policy=None,
    model_export=False,
    command_line: str | None = None,
):
    """Run a internal audit experiment.

    Args:
        instance: Path to the OR-Library instance file.
        run_id: Unique run identifier.
        output_root: Root directory for experiment artifacts.
        max_reduction_rounds: Maximum reduction rounds (0=baseline).
        classical_solver_id: Classical solver ID ('scip' or 'cplex').
        mis_solver_id: Must be 'dwave_simulated_annealing' for active reduction, otherwise None.
        mis_num_reads: Optional positive D-Wave read count (default: 1).
        mis_num_sweeps: Optional positive D-Wave sweep count.
        mis_embedding_profile: Local embedding profile ('none', 'pegasus_p16', 'zephyr_z12').
        mis_chain_strength: Optional positive finite chain strength for Pegasus/Zephyr embedding.
        seed: Random seed.
        max_end_to_end_runtime_seconds: Pipeline time limit in seconds. 0 means no global limit.
            If None, uses the default of 60 seconds.
        classical_time_limit_seconds: Per-solve time limit in seconds. 0 means no limit.
            If None, uses the default of 60 seconds.
        candidate_domain_min_items: Minimum items in candidate domain.
        candidate_domain_max_items: Maximum items in candidate domain (defaults to intervention count).
        num_source_mis_candidates: Maximum number of source MIS candidates to consider.
        target_binary_variables: Target number of residual binary variables.
        protect_all: Protect all interventions from exclusion.
        recovery_policy_on_domain_too_small: Policy for an undersized candidate domain.
        recovery_policy_on_infeasible: Policy for an infeasible residual problem.
        max_recovery_attempts: Maximum recovery attempts.
        min_reduction_ratio: Minimum reduction ratio.
        policy: Graph policy.
        model_export: Whether to export the residual model.
        command_line: Optional invocation to persist alongside the run artifacts.

    Returns:
        ExperimentRun with the run directory and result.
    """
    _validate_options(locals())
    provider_parameters = {}
    if mis_num_reads is not None:
        provider_parameters["num_reads"] = mis_num_reads
    if mis_num_sweeps is not None:
        provider_parameters["num_sweeps"] = mis_num_sweeps
    compilation_parameters = {}
    if mis_embedding_profile not in (None, "none"):
        compilation_parameters["embedding_profile"] = mis_embedding_profile
    if mis_chain_strength is not None:
        compilation_parameters["chain_strength"] = mis_chain_strength
    started = perf_counter()
    try:
        data = Path(instance).read_bytes()
    except FileNotFoundError as error:
        raise ValueError(f"Instance file not found: {instance}") from error
    problem = parse_or_library(data.decode("ascii"))
    parse_seconds = perf_counter() - started

    # Resolve defaults
    resolved_runtime = DEFAULT_END_TO_END_RUNTIME_SECONDS if max_end_to_end_runtime_seconds is None else max_end_to_end_runtime_seconds
    resolved_time_limit = DEFAULT_CLASSICAL_TIME_LIMIT_SECONDS if classical_time_limit_seconds is None else classical_time_limit_seconds
    domain_max = len(problem.costs) if candidate_domain_max_items is None else candidate_domain_max_items
    if max_reduction_rounds and not candidate_domain_min_items <= domain_max <= len(problem.costs):
        raise ValueError("Candidate domain must satisfy min <= max <= number of interventions.")

    policy = policy or InternalAuditGraphPolicy()
    config = ExperimentConfig(
        schema_version="1.0",
        reduction=ExperimentReductionPolicy(
            max_reduction_rounds=max_reduction_rounds,
            candidate_domain_min_items=candidate_domain_min_items,
            candidate_domain_max_items=domain_max,
            num_source_mis_candidates=num_source_mis_candidates,
            min_reduction_ratio=min_reduction_ratio,
            target_binary_variables=target_binary_variables,
            max_end_to_end_runtime_seconds=resolved_runtime,
            recovery_policy_on_domain_too_small=recovery_policy_on_domain_too_small,
            recovery_policy_on_infeasible=recovery_policy_on_infeasible,
            max_recovery_attempts=max_recovery_attempts,
        ),
        lambda_edge=2.0,
        lambda_edge_policy=LambdaEdgePolicy("standard", "1", 2.0),
        allow_noncertifying_penalty=False,
        mis_solver_id=mis_solver_id,
        mis_execution=MISExecutionOptions(
            random_seed=seed,
            repair_enabled=False,
            repair_max_iterations=0,
            minimum_candidate_jaccard_distance=0.0,
            exact_solver_max_variables=20,
            provider_parameters=provider_parameters,
            compilation_parameters=compilation_parameters,
        ) if max_reduction_rounds else None,
        classical_solve=ClassicalSolveOptions(
            classical_solver_id=classical_solver_id,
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
        "instance_id": Path(instance).name,
        "reference": None,
        "areas": len(problem.coverage),
        "interventions": len(problem.costs),
        "parse_seconds": parse_seconds,
        "graph_policy": policy,
        "protect_all": protect_all,
        "formulation": FORMULATION,
        "graph_build_seconds": 0.0,
    }
    adapter = InternalAuditAdapter(policy, protect_all=protect_all, timing_metadata=metadata)
    return run_experiment(
        "internal_audit",
        problem,
        adapter,
        config,
        output_root=output_root,
        experiment_metadata=metadata,
        command_line=command_line,
    )


class _AuditArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def _build_parser():
    parser = _AuditArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("instance")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output-root", default="outputs/internal_audit")
    parser.add_argument("--log-config", metavar="PATH",
                        help="Path to YAML logging configuration file.")
    parser.add_argument("--max-reduction-rounds", type=int, default=0, help="0 runs the classical baseline (default).")
    parser.add_argument("--classical-solver-id", choices=_CLASSICAL_SOLVER_IDS, default="scip")
    parser.add_argument("--mis-solver-id", choices=(_MIS_SOLVER_ID,), help="Required with active reduction only.")
    parser.add_argument("--mis-num-reads", type=int, help="D-Wave reads with active reduction (default: 1).")
    parser.add_argument("--mis-num-sweeps", type=int, help="D-Wave sweeps with active reduction.")
    parser.add_argument("--mis-embedding-profile", choices=_EMBEDDING_PROFILES, help="Local D-Wave embedding profile.")
    parser.add_argument("--mis-chain-strength", type=float, help="Positive finite chain strength for Pegasus/Zephyr embedding.")
    parser.add_argument("--seed", type=int, default=7)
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
    parser.add_argument("--candidate-domain-min-items", type=int, default=1)
    parser.add_argument("--candidate-domain-max-items", type=int, help="Defaults to the number of interventions.")
    parser.add_argument("--num-source-mis-candidates", type=int, default=1)
    parser.add_argument("--target-binary-variables", type=int, default=1)
    parser.add_argument("--protect-all", action="store_true")
    parser.add_argument("--recovery-policy-on-domain-too-small", choices=_RECOVERY_POLICIES, default="fail")
    parser.add_argument("--recovery-policy-on-infeasible", choices=_RECOVERY_POLICIES, default="fail")
    parser.add_argument("--max-recovery-attempts", type=int, default=0)
    parser.add_argument("--min-reduction-ratio", type=float, default=0.1)
    parser.add_argument("--model-export", action="store_true")
    parser.add_argument("--overlap-threshold", type=float, default=0.5)
    return parser


def parse_args(argv=None):
    """Parse and validate Internal Audit options without loading the instance."""
    args = _build_parser().parse_args(argv)
    _validate_options(vars(args))
    InternalAuditGraphPolicy(args.overlap_threshold)
    return args


def main():
    try:
        options = vars(parse_args())
    except ValueError as exc:
        argparse.ArgumentParser.error(_build_parser(), str(exc))
    log_config = options.pop("log_config")

    # Configure logging
    # Precedence: 1) --log-config, 2) QREDUCE_LOG_CONFIG env var, 3) repository default
    try:
        if log_config:
            # Explicit CLI argument takes precedence
            configure_logging(log_config)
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

    command_line = log_run_command(options["run_id"]) if __name__ == "__main__" else None

    try:
        policy = InternalAuditGraphPolicy(options.pop("overlap_threshold"))
        result = run(**options, command_line=command_line, policy=policy)
    except (OSError, ValueError) as error:
        print(f"Cannot run internal audit: {error}", file=sys.stderr)
        raise SystemExit(1) from None
    print(result.run_directory)
    print(result.result.run_result.run_status.value)
    if result.result.run_result.run_status.value not in {"success", "partial_success"}:
        diagnostic = result.result.run_result.diagnostic_message
        if diagnostic:
            print(diagnostic, file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()