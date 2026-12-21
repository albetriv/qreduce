"""Execution orchestration for Sharpe portfolio experiments.

This module provides:
- run_sharpe_portfolio_experiment: main entry point
- run_sharpe_portfolio_from_inputs: entry point from pre-built inputs
- Integration with QReduce runner and pipeline
- Metadata and provenance management
- Model export configuration

The execution flow:
1. Build inputs (load data, compute stats, create problem)
2. Configure pipeline (policies, solvers, tolerances)
3. Execute via shared experiment runner
4. Persist artifacts for later analysis
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path

from qreduce.artifacts.metadata import sha256_hex
from qreduce.config import validate_chain_strength, validate_timeout_value
from qreduce.experiments.configuration import (
    DEFAULT_CLASSICAL_TIME_LIMIT_SECONDS,
    ExperimentConfig,
    ExperimentReductionPolicy,
    resolve_experiment_sampling,
)
from qreduce.experiments.ibm_options import (
    IBM_QPU_DEFAULT_SHOTS,
    IBM_QPU_DEFAULT_WAIT_SECONDS,
    validate_ibm_options,
)
from qreduce.experiments.mis_options import validate_mis_selection
from qreduce.experiments.portfolio_mv.inputs import validate_ibm_qaoa_options
from qreduce.experiments.portfolio_sr.braket import (
    SharpeBraketOptions,
    run_sharpe_braket,
)
from qreduce.experiments.portfolio_sr.inputs import (
    DEFAULT_OUTPUT_ROOT,
    DEFAULT_SP500_CSV,
    SharpePortfolioInputs,
    build_sharpe_portfolio_inputs,
    default_reduction_policy,
)
from qreduce.experiments.portfolio_sr.models import (
    SectorConstraints,
    SharpeGraphPolicy,
)
from qreduce.experiments.runner import ExperimentRun, run_experiment
from qreduce.models import (
    ClassicalSolveOptions,
    LambdaEdgePolicy,
    MISExecutionOptions,
    PolicyProvenance,
    RunIdentity,
)
from qreduce.solving.residual import builtin_classical_solver_registry
from qreduce.solving.solver_ids import BuiltinMISSolverId
from qreduce.status import PostcheckMode

logger = logging.getLogger(__name__)

# Experiment identifier
EXPERIMENT_ID = "sharpe_portfolio"


def _build_mis_execution_options(
    *,
    mis_num_reads: int | None = None,
    pasqal_shots: int | None = None,
    pasqal_emulator_service: str | None = None,
    ibm_shots: int | None = None,
    ibm_seed: int | None = None,
    ibm_qaoa_reps: int | None = None,
    ibm_qaoa_maxiter: int | None = None,
    ibm_device: str | None = None,
    ibm_wait_timeout_seconds: float | None = None,
    braket: SharpeBraketOptions | None = None,
    mis_num_sweeps: int | None = None,
    mis_embedding_profile: str | None = None,
    mis_chain_strength: float | None = None,
    mis_solver_id: str | None = None,
    rounds: int = 1,
) -> MISExecutionOptions | None:
    """Build MISExecutionOptions with correct structure.

    The solver_id goes in ExperimentConfig, not here.
    Provider-specific parameters go in provider_parameters.
    Embedding profile goes in compilation_parameters.
    """
    validate_mis_selection(rounds, mis_solver_id)
    if braket is not None and (rounds == 0 or mis_solver_id != BuiltinMISSolverId.AWS_BRAKET_HYBRID):
        raise ValueError("Braket options require aws_braket_hybrid and active reduction.")
    if rounds == 0:
        options = {
            "--mis-chain-strength": mis_chain_strength,
            "--mis-embedding-profile": mis_embedding_profile,
            "--mis-num-reads": mis_num_reads,
            "--mis-num-sweeps": mis_num_sweeps,
            "--pasqal-shots": pasqal_shots,
            "--pasqal-emulator-service": pasqal_emulator_service,
            "--ibm-shots": ibm_shots,
            "--ibm-seed": ibm_seed,
            "--ibm-qaoa-reps": ibm_qaoa_reps,
            "--ibm-qaoa-maxiter": ibm_qaoa_maxiter,
            "--ibm-device": ibm_device,
            "--ibm-wait-timeout-seconds": ibm_wait_timeout_seconds,
            "--mis-solver-id": mis_solver_id,
        }
        for flag, value in options.items():
            if value is not None:
                raise ValueError(f"{flag}: requires active reduction (--max-reduction-rounds > 0).")
        return None
    if mis_solver_id == BuiltinMISSolverId.AWS_BRAKET_HYBRID:
        if braket is None:
            raise ValueError("aws_braket_hybrid requires explicit Braket preflight or submission options.")
        braket.validate()
    provider_parameters: dict[str, object] = {}
    compilation_parameters: dict[str, object] = {}
    requested_device_id = execution_time_limit_seconds = None
    random_seed = 17

    # D-Wave specific parameters
    if mis_num_reads is not None:
        if mis_solver_id != "dwave_simulated_annealing":
            raise ValueError(
                "mis_num_reads requires mis_solver_id='dwave_simulated_annealing'"
            )
        if type(mis_num_reads) is not int or mis_num_reads <= 0:
            raise ValueError("mis_num_reads must be a positive integer")
        provider_parameters["num_reads"] = mis_num_reads

    if mis_num_sweeps is not None:
        if mis_solver_id != "dwave_simulated_annealing":
            raise ValueError(
                "mis_num_sweeps requires mis_solver_id='dwave_simulated_annealing'"
            )
        if type(mis_num_sweeps) is not int or mis_num_sweeps <= 0:
            raise ValueError("mis_num_sweeps must be a positive integer")
        provider_parameters["num_sweeps"] = mis_num_sweeps

    if mis_chain_strength is not None:
        error = validate_chain_strength(
            mis_chain_strength, embedding_profile=mis_embedding_profile, solver_id=mis_solver_id,
        )
        if error:
            raise ValueError(f"--mis-chain-strength: {error}")

    if mis_embedding_profile is not None and mis_embedding_profile != "none":
        if mis_solver_id != "dwave_simulated_annealing":
            raise ValueError(
                f"mis_embedding_profile='{mis_embedding_profile}' requires "
                "mis_solver_id='dwave_simulated_annealing'"
            )
        valid_profiles = ("none", "pegasus_p16", "zephyr_z12")
        if mis_embedding_profile not in valid_profiles:
            raise ValueError(
                f"Invalid mis_embedding_profile: {mis_embedding_profile!r}. "
                f"Valid values: {', '.join(valid_profiles)}"
            )
        compilation_parameters["embedding_profile"] = mis_embedding_profile
        if mis_chain_strength is not None:
            compilation_parameters["chain_strength"] = mis_chain_strength

    pasqal_solvers = (BuiltinMISSolverId.PASQAL_LOCAL, BuiltinMISSolverId.PASQAL_CLOUD_EMULATOR)
    if pasqal_shots is not None and mis_solver_id not in pasqal_solvers:
        raise ValueError("pasqal_shots requires pasqal_local or pasqal_cloud_emulator.")
    if mis_solver_id in pasqal_solvers:
        shots = 100 if pasqal_shots is None else pasqal_shots
        if isinstance(shots, bool) or not isinstance(shots, int) or shots < 1:
            raise ValueError("pasqal_shots must be a positive integer.")
        provider_parameters["shots"] = shots
        random_seed = None
    if mis_solver_id == BuiltinMISSolverId.PASQAL_CLOUD_EMULATOR:
        if pasqal_emulator_service != "emu_free":
            raise ValueError("pasqal_cloud_emulator requires explicit pasqal_emulator_service='emu_free'.")
        compilation_parameters["_emulator_service"] = pasqal_emulator_service
    elif pasqal_emulator_service is not None:
        raise ValueError("pasqal_emulator_service requires pasqal_cloud_emulator.")

    validate_ibm_options(mis_solver_id, ibm_shots, ibm_seed,
                         device=ibm_device, wait_timeout_seconds=ibm_wait_timeout_seconds)
    validate_ibm_qaoa_options(mis_solver_id, ibm_qaoa_reps, ibm_qaoa_maxiter)
    if mis_solver_id in (BuiltinMISSolverId.IBM_LOCAL_SIMULATOR, BuiltinMISSolverId.IBM_CLOUD_QPU):
        if ibm_qaoa_reps is not None:
            provider_parameters["qaoa_reps"] = ibm_qaoa_reps
        if ibm_qaoa_maxiter is not None:
            provider_parameters["qaoa_maxiter"] = ibm_qaoa_maxiter
        if mis_solver_id == BuiltinMISSolverId.IBM_CLOUD_QPU:
            random_seed = None
            requested_device_id = ibm_device.strip()
            execution_time_limit_seconds = (
                IBM_QPU_DEFAULT_WAIT_SECONDS if ibm_wait_timeout_seconds is None else ibm_wait_timeout_seconds
            )
            provider_parameters["shots"] = IBM_QPU_DEFAULT_SHOTS if ibm_shots is None else ibm_shots
        else:
            provider_parameters["shots"] = 100 if ibm_shots is None else ibm_shots
            random_seed = 17 if ibm_seed is None else ibm_seed

    if braket is not None:
        random_seed = None
        requested_device_id = braket.device_arn
        provider_parameters.update(qaoa=braket.qaoa(), local_wait_seconds=braket.local_wait_seconds)

    return MISExecutionOptions(
        random_seed=random_seed,
        requested_device_id=requested_device_id,
        execution_time_limit_seconds=execution_time_limit_seconds,
        repair_enabled=False,
        repair_max_iterations=0,
        minimum_candidate_jaccard_distance=0.0,
        exact_solver_max_variables=20,
        provider_parameters=provider_parameters,
        compilation_parameters=compilation_parameters,
    )


def _build_classical_solve_options(
    *,
    classical_solver_id: str = "scip",
    classical_time_limit_seconds: float | None = None,
    model_export_enabled: bool = False,
    model_export_path: str | None = None,
    random_seed: int | None = 7,
) -> ClassicalSolveOptions:
    """Build ClassicalSolveOptions with correct structure.

    Handles the time_limit_seconds semantics:
    - None -> use default (60s)
    - 0 -> no per-solve limit
    - >0 -> that many seconds
    """
    # Validate and resolve time limit
    if classical_time_limit_seconds is None:
        resolved_time_limit = DEFAULT_CLASSICAL_TIME_LIMIT_SECONDS
    else:
        error = validate_timeout_value(
            classical_time_limit_seconds, "classical_time_limit_seconds"
        )
        if error:
            raise ValueError(error)
        resolved_time_limit = classical_time_limit_seconds

    return ClassicalSolveOptions(
        classical_solver_id=classical_solver_id,
        time_limit_seconds=resolved_time_limit,
        mip_gap_tolerance=None,
        threads=1,
        model_export_enabled=model_export_enabled,
        primal_feasibility_tolerance=1e-6,
        integrality_tolerance=1e-6,
        objective_recomputation_absolute_tolerance=1e-6,
        objective_recomputation_relative_tolerance=1e-4,
        postcheck_mode=PostcheckMode.STRICT,
        random_seed=random_seed,
        model_export_path=model_export_path,
    )


def _build_resolved_run_config(
    run_id: str,
    *,
    reduction_policy: ExperimentReductionPolicy,
    mis_solver_id: str | None,
    mis_execution: MISExecutionOptions | None,
    classical_solve: ClassicalSolveOptions,
    policy_source: str = "sharpe_portfolio_experiment",
) -> ExperimentConfig:
    """Build complete ExperimentConfig with correct structure."""
    return resolve_experiment_sampling(ExperimentConfig(
        schema_version="1.0",
        reduction=reduction_policy,
        lambda_edge=2.0,
        lambda_edge_policy=LambdaEdgePolicy("standard", "1", 2.0),
        allow_noncertifying_penalty=False,
        mis_solver_id=mis_solver_id if reduction_policy.max_reduction_rounds else None,
        mis_execution=mis_execution,
        classical_solve=classical_solve,
        run_identity=RunIdentity(run_id),
        policy_provenance=PolicyProvenance(
            policy_source=policy_source,
            policy_id=EXPERIMENT_ID,
            policy_version="1",
        ),
    ))


def run_sharpe_portfolio_experiment(
    run_id: str,
    *,
    # Data configuration
    csv_path: str | Path = DEFAULT_SP500_CSV,
    asset_count: int | None = None,
    explicit_tickers: Sequence[str] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    return_convention: str = "log",
    annualization_factor: int = 252,
    # Problem configuration
    risk_free_rate: float = 0.0,
    upper_bound: float = 1.0,
    lower_bound: float = 0.0,
    sector_constraints: SectorConstraints | None = None,
    max_positions: int | None = None,
    min_selected_assets: int | None = None,
    lower_bounds: Mapping[str, float] | None = None,
    # Graph configuration
    graph_policy: SharpeGraphPolicy | None = None,
    # Solver configuration
    mis_solver_id: str | None = None,
    classical_solver_id: str = "scip",
    classical_time_limit_seconds: float | None = None,
    mis_num_reads: int | None = None,
    pasqal_shots: int | None = None,
    pasqal_emulator_service: str | None = None,
    ibm_shots: int | None = None,
    ibm_seed: int | None = None,
    ibm_qaoa_reps: int | None = None,
    ibm_qaoa_maxiter: int | None = None,
    ibm_device: str | None = None,
    ibm_wait_timeout_seconds: float | None = None,
    braket: SharpeBraketOptions | None = None,
    mis_num_sweeps: int | None = None,
    mis_embedding_profile: str | None = None,
    mis_chain_strength: float | None = None,
    # Reduction configuration
    reduction_policy: ExperimentReductionPolicy | None = None,
    # Export configuration
    model_export_enabled: bool = False,
    model_export_path: str | None = None,
    # Output configuration
    output_root: str | Path = DEFAULT_OUTPUT_ROOT,
    # Universe selection
    selection_order: str = "alphabetical",
    random_seed: int | None = None,
    command_line: str | None = None,
) -> ExperimentRun | dict[str, object]:
    """Run a Sharpe portfolio experiment with QReduce.

    Args:
        run_id: Unique identifier for this run.
        command_line: Optional invocation to persist alongside the run artifacts.
        csv_path: Path to S&P500 price CSV file.
        asset_count: Number of assets to select.
        explicit_tickers: Specific tickers to include.
        start_date: Optional start date for price data.
        end_date: Optional end date for price data.
        return_convention: "simple" or "log".
        annualization_factor: Trading days per year.
        risk_free_rate: Risk-free rate. Must be 0.0 in current version.
        upper_bound: Maximum weight per asset.
        lower_bound: Minimum weight per selected asset.
        sector_constraints: Optional sector diversification constraints.
        max_positions: Optional cardinality constraint.
        min_selected_assets: Optional minimum number of selected assets.
        lower_bounds: Optional per-ticker minimum weights instead of a positive scalar.
        graph_policy: MWIS graph construction policy.
        mis_solver_id: Explicit MIS solver ID when reduction is active.
        classical_solver_id: Classical solver ID ("scip" or "cplex").
        classical_time_limit_seconds: Per-solve time limit. None=default (60s), 0=no limit.
        mis_num_reads: D-Wave num_reads parameter.
        pasqal_shots: Pasqal shot count (local or cloud).
        pasqal_emulator_service: Explicit 'emu_free' service for Pasqal Cloud.
        ibm_shots: Shot count for Aer or IBM QPU.
        ibm_seed: Aer-only random seed.
        ibm_qaoa_reps: Optional IBM QAOA depth.
        ibm_qaoa_maxiter: IBM optimizer limit; required for QPU.
        ibm_device: Explicit IBM QPU backend name.
        ibm_wait_timeout_seconds: IBM QPU wait limit in seconds.
        braket: Explicit Braket options; preflight returns a report without running a job.
        mis_num_sweeps: D-Wave num_sweeps parameter.
        mis_embedding_profile: D-Wave embedding profile.
        mis_chain_strength: Optional positive override for local embedding chain couplings.
        reduction_policy: Reduction policy configuration.
        model_export_enabled: Whether to export the classical model.
        model_export_path: Custom export path for model.
        output_root: Root directory for artifacts.
        selection_order: Ticker selection order.
        random_seed: Random seed for reproducibility.

    Returns:
        ExperimentRun with result and artifact directory, or a read-only Braket preflight report.

    Raises:
        ValueError: If risk_free_rate != 0.0, or if D-Wave parameters
            are used with non-D-Wave solver.
    """
    # Validate risk-free rate (must be 0 in current version)
    if risk_free_rate != 0.0:
        raise ValueError(
            "risk_free_rate must be 0.0 in current version. "
            "Non-zero risk-free rate requires coordinated changes to "
            "return filtering, normalization, scale bounds, and metrics."
        )

    logger.info("Building Sharpe portfolio inputs for run_id=%s", run_id)

    # Build inputs
    inputs = build_sharpe_portfolio_inputs(
        csv_path=csv_path,
        asset_count=asset_count,
        explicit_tickers=explicit_tickers,
        start_date=start_date,
        end_date=end_date,
        return_convention=return_convention,
        annualization_factor=annualization_factor,
        risk_free_rate=risk_free_rate,
        upper_bound=upper_bound,
        lower_bound=lower_bound,
        sector_constraints=sector_constraints,
        max_positions=max_positions,
        min_selected_assets=min_selected_assets,
        lower_bounds=lower_bounds,
        graph_policy=graph_policy,
        selection_order=selection_order,
        random_seed=random_seed,
    )

    # Use default reduction policy if not provided
    if reduction_policy is None:
        reduction_policy = default_reduction_policy(
            inputs.problem.ticker_count,
            has_cardinality=inputs.problem.has_selection_binaries,
            min_selected_assets=inputs.problem.min_selected_assets,
        )
    _validate_reduction_policy(reduction_policy, inputs.problem.min_selected_assets, mis_solver_id)

    # Build execution options
    mis_execution = _build_mis_execution_options(
        rounds=reduction_policy.max_reduction_rounds,
        mis_num_reads=mis_num_reads,
        pasqal_shots=pasqal_shots,
        pasqal_emulator_service=pasqal_emulator_service,
        ibm_shots=ibm_shots,
        ibm_seed=ibm_seed,
        ibm_qaoa_reps=ibm_qaoa_reps,
        ibm_qaoa_maxiter=ibm_qaoa_maxiter,
        ibm_device=ibm_device,
        ibm_wait_timeout_seconds=ibm_wait_timeout_seconds,
        braket=braket,
        mis_num_sweeps=mis_num_sweeps,
        mis_embedding_profile=mis_embedding_profile,
        mis_chain_strength=mis_chain_strength,
        mis_solver_id=mis_solver_id,
    )

    classical_solve = _build_classical_solve_options(
        classical_solver_id=classical_solver_id,
        classical_time_limit_seconds=classical_time_limit_seconds,
        model_export_enabled=model_export_enabled,
        model_export_path=model_export_path,
    )

    # Build run config
    config = _build_resolved_run_config(
        run_id,
        reduction_policy=reduction_policy,
        mis_solver_id=mis_solver_id,
        mis_execution=mis_execution,
        classical_solve=classical_solve,
    )

    # Build experiment metadata
    metadata: dict[str, object] = {
        "experiment_type": EXPERIMENT_ID,
        "source_dataset": inputs.source_dataset.to_dict(),
        "return_statistics": inputs.return_statistics.to_dict(),
        "preprocessing_config": dict(inputs.preprocessing_config),
        "graph_policy": inputs.graph_policy.to_dict(),
        "universe_selection": {
            "method": inputs.universe_selection.method,
            "asset_count": inputs.universe_selection.asset_count,
            "explicit_tickers": list(inputs.universe_selection.explicit_tickers or []),
            "random_seed": inputs.universe_selection.random_seed,
            "selection_order": inputs.universe_selection.selection_order,
        },
        "problem_summary": {
            "ticker_count": inputs.problem.ticker_count,
            "sector_count": len(set(inputs.problem.sectors.values())),
            "max_positions": inputs.problem.max_positions,
            "min_selected_assets": inputs.problem.min_selected_assets,
            "lower_bound": inputs.problem.lower_bound,
            "has_sector_constraints": inputs.problem.sector_constraints is not None,
        },
    }

    logger.info(
        "Running Sharpe portfolio experiment: tickers=%d, max_rounds=%d",
        inputs.problem.ticker_count,
        reduction_policy.max_reduction_rounds,
    )

    return _run_sharpe(inputs, config, braket, output_root, metadata, command_line)


def _run_sharpe(inputs, config, braket, output_root, metadata, command_line=None):
    if inputs.graph_policy.edge_mode == "substitution_cliques":
        config = replace(config, policy_provenance=replace(
            config.policy_provenance, policy_hash=sha256_hex(inputs.graph_policy.to_dict()),
        ))
    if braket is not None:
        return run_sharpe_braket(
            EXPERIMENT_ID, inputs, config, braket,
            output_root=output_root, metadata=metadata, command_line=command_line,
        )
    return run_experiment(
        EXPERIMENT_ID,
        inputs.problem,
        inputs.adapter,
        config,
        classical_solver_registry=builtin_classical_solver_registry(),
        output_root=output_root,
        experiment_metadata=metadata,
        command_line=command_line,
    )


def _validate_reduction_cardinality(policy: ExperimentReductionPolicy, minimum: int | None) -> None:
    if policy.max_reduction_rounds > 0 and policy.candidate_domain_max_items < (minimum or 0):
        raise ValueError("candidate_domain_max_items must be at least min_selected_assets.")


def _validate_reduction_policy(policy: ExperimentReductionPolicy, minimum: int | None, solver_id: str | None) -> None:
    _validate_reduction_cardinality(policy, minimum)
    if (policy.max_reduction_rounds > 0 and solver_id == BuiltinMISSolverId.PASQAL_LOCAL
            and policy.max_end_to_end_runtime_seconds != 0):
        raise ValueError("pasqal_local requires max_end_to_end_runtime_seconds=0; "
                         "the local emulator cannot enforce a deadline.")


def run_sharpe_portfolio_from_inputs(
    run_id: str,
    inputs: SharpePortfolioInputs,
    *,
    reduction_policy: ExperimentReductionPolicy | None = None,
    mis_solver_id: str | None = None,
    classical_solver_id: str = "scip",
    classical_time_limit_seconds: float | None = None,
    mis_num_reads: int | None = None,
    pasqal_shots: int | None = None,
    pasqal_emulator_service: str | None = None,
    ibm_shots: int | None = None,
    ibm_seed: int | None = None,
    ibm_qaoa_reps: int | None = None,
    ibm_qaoa_maxiter: int | None = None,
    ibm_device: str | None = None,
    ibm_wait_timeout_seconds: float | None = None,
    braket: SharpeBraketOptions | None = None,
    mis_num_sweeps: int | None = None,
    mis_embedding_profile: str | None = None,
    mis_chain_strength: float | None = None,
    model_export_enabled: bool = False,
    model_export_path: str | None = None,
    output_root: str | Path = DEFAULT_OUTPUT_ROOT,
) -> ExperimentRun | dict[str, object]:
    """Run experiment from pre-built inputs.

    This is useful for benchmark comparisons where you want to reuse
    the same inputs across multiple configurations. Backend options and Braket
    preflight behavior are the same as in run_sharpe_portfolio_experiment.

    Args:
        run_id: Unique identifier for this run.
        inputs: Pre-built SharpePortfolioInputs.
        reduction_policy: Reduction policy configuration.
        mis_solver_id: Explicit MIS solver ID when reduction is active.
        classical_solver_id: Classical solver ID.
        classical_time_limit_seconds: Per-solve time limit. None=default, 0=no limit.
        mis_num_reads: D-Wave num_reads parameter.
        pasqal_shots: Pasqal shot count (local or cloud).
        mis_num_sweeps: D-Wave num_sweeps parameter.
        mis_embedding_profile: D-Wave embedding profile.
        mis_chain_strength: Optional positive override for local embedding chain couplings.
        model_export_enabled: Whether to export the classical model.
        model_export_path: Custom export path for model.
        output_root: Root directory for artifacts.

    Returns:
        ExperimentRun with result and artifact directory, or a read-only Braket preflight report.
    """
    # Use default reduction policy if not provided
    if reduction_policy is None:
        reduction_policy = default_reduction_policy(
            inputs.problem.ticker_count,
            has_cardinality=inputs.problem.has_selection_binaries,
            min_selected_assets=inputs.problem.min_selected_assets,
        )
    _validate_reduction_policy(reduction_policy, inputs.problem.min_selected_assets, mis_solver_id)

    # Build execution options
    mis_execution = _build_mis_execution_options(
        rounds=reduction_policy.max_reduction_rounds,
        mis_num_reads=mis_num_reads,
        pasqal_shots=pasqal_shots,
        pasqal_emulator_service=pasqal_emulator_service,
        ibm_shots=ibm_shots,
        ibm_seed=ibm_seed,
        ibm_qaoa_reps=ibm_qaoa_reps,
        ibm_qaoa_maxiter=ibm_qaoa_maxiter,
        ibm_device=ibm_device,
        ibm_wait_timeout_seconds=ibm_wait_timeout_seconds,
        braket=braket,
        mis_num_sweeps=mis_num_sweeps,
        mis_embedding_profile=mis_embedding_profile,
        mis_chain_strength=mis_chain_strength,
        mis_solver_id=mis_solver_id,
    )

    classical_solve = _build_classical_solve_options(
        classical_solver_id=classical_solver_id,
        classical_time_limit_seconds=classical_time_limit_seconds,
        model_export_enabled=model_export_enabled,
        model_export_path=model_export_path,
    )

    # Build run config
    config = _build_resolved_run_config(
        run_id,
        reduction_policy=reduction_policy,
        mis_solver_id=mis_solver_id,
        mis_execution=mis_execution,
        classical_solve=classical_solve,
        policy_source="sharpe_portfolio_from_inputs",
    )

    # Build metadata
    metadata: dict[str, object] = {
        "experiment_type": EXPERIMENT_ID,
        "source_dataset": inputs.source_dataset.to_dict(),
        "return_statistics": inputs.return_statistics.to_dict(),
        "graph_policy": inputs.graph_policy.to_dict(),
    }

    return _run_sharpe(inputs, config, braket, output_root, metadata)
