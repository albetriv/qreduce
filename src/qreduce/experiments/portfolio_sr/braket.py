"""Explicit preflight and budget-confirmed AWS Braket execution for Sharpe."""

import re
from dataclasses import asdict, dataclass, replace
from math import isfinite
from pathlib import Path
from time import perf_counter
from typing import Literal

from qreduce.artifacts.metadata import sha256_hex
from qreduce.experiments.configuration import validate_experiment_config
from qreduce.experiments.portfolio_mv.braket import _bind_run, _client_options
from qreduce.experiments.portfolio_mv.braket_ptf12 import _check_target
from qreduce.experiments.portfolio_mv.identity import PortfolioIdentity
from qreduce.experiments.runner import run_experiment
from qreduce.reduction import build_canonical_mwis_problem
from qreduce.reduction.context import GraphBuildContext
from qreduce.solving.mwis.aws_braket_backend import (
    SV1_ARN,
    AWSBraketHybridMISBackend,
    qaoa_config,
    resource_estimate,
)
from qreduce.solving.mwis.aws_braket_client import BraketClientError, BraketJobClient
from qreduce.solving.mwis.registry import MISSolverRegistry


@dataclass(frozen=True, slots=True, kw_only=True)
class SharpeBraketOptions:
    """Explicit target, job budget and action; defaults to a read-only preflight."""

    device_arn: str
    region: str
    remote_runtime_seconds: int
    local_wait_seconds: float
    reps: int
    max_evaluations: int
    evaluation_shots: int
    final_shots: int
    action: Literal["preflight", "submit"] = "preflight"
    confirm_budget: bool = False
    profile: str | None = None
    instance_type: str = "ml.m5.large"
    s3_prefix: str = "qreduce/braket"

    def qaoa(self):
        """Resolve the same QAOA settings as other Braket experiments."""
        return qaoa_config(self.reps, self.max_evaluations, self.evaluation_shots, self.final_shots)

    def validate(self):
        """Reject unsafe or incomplete options before constructing a client."""
        if self.action not in ("preflight", "submit"):
            raise ValueError("Braket action must be preflight or submit.")
        if self.action == "submit" and self.confirm_budget is not True:
            raise ValueError("Review the preflight and AWS budget, then explicitly confirm the budget.")
        if self.action == "preflight" and self.confirm_budget is not False:
            raise ValueError("Budget confirmation is valid only on submission.")
        if not isinstance(self.device_arn, str):
            raise TypeError("Braket requires an explicit device ARN.")
        _check_target(self.device_arn)
        if not isinstance(self.region, str) or not self.region.strip():
            raise ValueError("Braket requires an explicit region.")
        if type(self.remote_runtime_seconds) is not int or self.remote_runtime_seconds < 1:
            raise ValueError("Braket remote_runtime_seconds must be a positive integer.")
        if (type(self.local_wait_seconds) not in (int, float)
                or not isfinite(self.local_wait_seconds) or self.local_wait_seconds <= 0):
            raise ValueError("Braket local_wait_seconds must be finite and positive.")


def run_sharpe_braket(experiment_id, inputs, config, options, *, output_root, metadata, command_line):
    """Preflight the canonical Sharpe QUBO or run with the shared Braket backend."""
    run_id = config.run_identity.run_id
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9_-]{0,48}[A-Za-z0-9])?", run_id):
        raise ValueError("Braket run ID must have 1–50 ASCII letters, digits, underscores or "
                         "hyphens, beginning and ending with a letter or digit.")
    validation = validate_experiment_config(config)
    if not validation.is_valid:
        raise ValueError("; ".join(issue.message for issue in validation.issues))
    limit = config.reduction.max_end_to_end_runtime_seconds
    canonical = build_canonical_mwis_problem(
        inputs.problem, inputs.adapter, config.for_round(0), graph_context=GraphBuildContext(
            config.classical_solve, run_id, 0, deadline=perf_counter() + limit if limit else None,
        ),
    )
    identity = asdict(PortfolioIdentity(
        sha256_hex(inputs.problem), sha256_hex(canonical.graph.to_dict()), sha256_hex(canonical.qubo.to_dict()),
    ))
    root = Path(output_root)
    journal_dir = root / ".braket-jobs-sr" / run_id

    def client_for_round(round_index):
        return BraketJobClient(_client_options(options, journal_dir, round_index, run_id=f"sr-{run_id}"))

    if options.action == "submit" and (root / run_id).exists():
        raise FileExistsError(f"Experiment artifact directory already exists: {root / run_id}")
    client = client_for_round(0)
    qaoa = options.qaoa()
    qubits = len(canonical.qubo.node_order)
    max_rounds = config.reduction.max_reduction_rounds
    if options.action == "preflight":
        estimate = resource_estimate(client.options, qaoa)
        report = client.preflight(qubit_count=qubits, shots=(options.evaluation_shots, options.final_shots))
        if report["device_type"] != ("SIMULATOR" if options.device_arn == SV1_ARN else "QPU"):
            raise BraketClientError("Device type reported by Braket does not match the requested target.")
        return {
            "aws": report, "problem_identity": identity, "qaoa": qaoa,
            "first_round_qubit_count": qubits, "max_reduction_rounds": max_rounds,
            "classical_solver_id": config.classical_solve.classical_solver_id,
            "resource_estimate_per_job": estimate, "max_jobs": max_rounds,
            "max_total_shots": max_rounds * estimate["device"]["max_total_shots"],
        }

    binding_options = asdict(client.options)
    del binding_options["journal_path"]
    binding_config = replace(config, mis_execution=replace(config.mis_execution, provider_parameters={"qaoa": qaoa}))
    _bind_run(journal_dir, sha256_hex({
        "identity": identity, "config": binding_config, "options": binding_options, "metadata": metadata,
    }), recover=False)
    return run_experiment(
        experiment_id, inputs.problem, inputs.adapter, config,
        output_root=root, command_line=command_line,
        experiment_metadata={**metadata, "problem_identity": identity, "braket_run_id": run_id},
        mis_solver_registry=MISSolverRegistry(braket_factory=lambda: AWSBraketHybridMISBackend(
            client=client, round_client_factory=client_for_round,
        )),
    )