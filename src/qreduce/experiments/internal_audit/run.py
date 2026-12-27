"""Execution of internal audit experiments."""

from hashlib import sha256
from pathlib import Path
from time import perf_counter

from qreduce.config import validate_timeout_value
from qreduce.experiments.configuration import (
    DEFAULT_CLASSICAL_TIME_LIMIT_SECONDS,
    DEFAULT_END_TO_END_RUNTIME_SECONDS,
    ExperimentConfig,
    ExperimentReductionPolicy,
)
from qreduce.experiments.mis_options import DWAVE_OPTIONS, validate_local_mis
from qreduce.experiments.runner import run_experiment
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

_CLASSICAL_SOLVER_IDS = ("scip", "cplex")
_RECOVERY_POLICIES = ("fail", "retry_with_larger_domain")
_INTEGER_MINIMUMS = {
    "max_reduction_rounds": 0,
    "candidate_domain_min_items": 0,
    "candidate_domain_max_items": 0,
    "num_source_mis_candidates": 1,
    "target_binary_variables": 0,
    "max_recovery_attempts": 0,
}
_RECOVERY_OPTIONS = ("recovery_policy_on_domain_too_small", "recovery_policy_on_infeasible")


def _validate_options(options):
    for name, minimum in _INTEGER_MINIMUMS.items():
        value = options[name]
        if value is None and name == "candidate_domain_max_items":
            continue
        if type(value) is not int or value < minimum:
            raise ValueError(f"--{name.replace('_', '-')} must be an integer >= {minimum}.")
    rounds = options["max_reduction_rounds"]
    validate_local_mis(rounds, options["mis_solver_id"], **{name: options[name] for name in DWAVE_OPTIONS})
    if options["model_export_path"] is not None and not options["model_export"]:
        raise ValueError("--model-export-path requires --model-export.")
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
    model_export_path: str | None = None,
    command_line: str | None = None,
):
    """Run an internal audit experiment.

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
        model_export_path: Optional destination for the exported .lp or .mps model.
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
            model_export_path=model_export_path,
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
