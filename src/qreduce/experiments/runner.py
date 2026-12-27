"""Runner that persists complete repository experiments for later notebook analysis."""

import logging
import os
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from tempfile import mkdtemp
from time import perf_counter

from qreduce.artifacts.metadata import (
    pretty_json,
    redact_metadata,
    sha256_hex,
    to_primitive,
    utc_created_at,
)
from qreduce.experiments.artifacts import (
    ARTIFACT_SCHEMA_VERSION,
    CERTIFICATE_FILES,
    COMMAND_LINE_FILENAME,
    UI_FAVORITE_FILENAME,
)
from qreduce.experiments.configuration import ExperimentConfig
from qreduce.experiments.contracts import ExperimentAdapter
from qreduce.experiments.ui_favorite import favorite_from_command
from qreduce.experiments.workflow import ExperimentWorkflowResult, run_workflow
from qreduce.logging_context import logging_context
from qreduce.solving.mwis import MISSolverRegistry
from qreduce.solving.residual import ClassicalSolverRegistry
from qreduce.solving.solver_ids import BuiltinMISSolverId

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ExperimentRun:
    """One completed repository experiment, including its published artifact directory."""

    experiment_id: str
    run_directory: Path
    result: ExperimentWorkflowResult


def ibm_qpu_journal_path(output_root: str | Path, run_id: str) -> Path:
    """Return the durable journal location shared by submit and recover."""
    _require_identifier(run_id, "run_id")
    return Path(output_root) / ".ibm-qpu-jobs" / f"{run_id}.sqlite3"


def run_experiment(
    experiment_id: str,
    problem: object,
    adapter: ExperimentAdapter,
    config: ExperimentConfig,
    *,
    mis_solver_registry: MISSolverRegistry | None = None,
    classical_solver_registry: ClassicalSolverRegistry | None = None,
    ibm_client_factory: Callable[[], object] | None = None,
    output_root: str | Path = "outputs",
    experiment_metadata: Mapping[str, object] | None = None,
    command_line: str | None = None,
    result_processor: Callable[
        [ExperimentWorkflowResult, float], tuple[ExperimentWorkflowResult, dict[str, bytes]]
    ] | None = None,
) -> ExperimentRun:
    """Run QReduce once and persist a complete artifact directory for notebook loading.

    A normalized QReduce failure is still a completed experiment and is persisted.
    A serialization or publication error raises and leaves no final run directory.
    If supplied, command_line is published as an optional text artifact.
    A result processor receives the workflow and its monotonic start time before
    publication. Only known evidence files can accompany the processed result.

    Behavior is determined by config.reduction.max_reduction_rounds:
    - 0: Classical-only baseline (no MIS, no reduction)
    - 1: Single reduction round
    - >1: Iterative reduction with optional recovery
    """
    _require_identifier(experiment_id, "experiment_id")
    run_id = config.run_identity.run_id
    _require_identifier(run_id, "config.run_identity.run_id")
    destination = Path(output_root) / run_id

    with logging_context(run_id=run_id, stage="experiment_runner"):
        logger.info(
            "Starting experiment experiment_id=%s run_id=%s output=%s",
            experiment_id, run_id, destination,
        )

        if destination.exists():
            logger.error("Artifact directory already exists: %s", destination)
            raise FileExistsError(
                f"Experiment artifact directory already exists: {destination}"
            )

        if (
            config.mis_solver_id == BuiltinMISSolverId.PASQAL_CLOUD_EMULATOR
            and config.reduction.max_reduction_rounds > 0
            and mis_solver_registry is None
        ):
            # This journal must survive failure/cleanup of the staged run artifacts.
            journal = destination.parent / ".pasqal-cloud-jobs" / run_id
            if any(journal.glob("pasqal_cloud_job_*.json")):
                raise FileExistsError(f"Pasqal references already exist for this run: {journal}")
            mis_solver_registry = MISSolverRegistry(job_reference_directory=journal)

        if (
            config.mis_solver_id == BuiltinMISSolverId.IBM_CLOUD_QPU
            and config.reduction.max_reduction_rounds > 0
            and mis_solver_registry is None
        ):
            # Keep submission state outside staging even if publishing artifacts fails.
            mis_solver_registry = MISSolverRegistry(
                ibm_journal_path=ibm_qpu_journal_path(output_root, run_id),
                ibm_client_factory=ibm_client_factory,
            )

        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary_root = Path(mkdtemp(prefix=f".{run_id}.", dir=destination.parent))
        logger.debug("Using staging directory: %s", temporary_root)
        external_staging = None
        external_staging_file = None
        try:
            # Determine logical export path (final location) and backend write path (staging)
            export_path = None
            backend_write_path = None
            is_external_export = False

            if config.classical_solve.model_export_enabled:
                requested = config.classical_solve.model_export_path
                if requested is not None and (not isinstance(requested, str) or not requested.strip()):
                    raise ValueError("Model export path must be non-blank.")

                if requested is not None:
                    # External export: user specified a custom path
                    export_path = Path(requested).resolve()
                    if export_path.suffix.lower() not in {".lp", ".mps"}:
                        raise ValueError("Model export requires an .lp or .mps file path.")
                    if export_path.is_relative_to(destination.resolve()):
                        raise ValueError("Model export must be directly inside the run directory.")
                    if export_path.exists():
                        raise FileExistsError(f"Model export already exists: {export_path}")
                    # Create staging directory for external export
                    external_staging = Path(mkdtemp(prefix=".qreduce-export.", dir=export_path.parent))
                    external_staging_file = external_staging / export_path.name
                    backend_write_path = str(external_staging_file)
                    is_external_export = True
                else:
                    # Internal export: default to residual_model.lp in run directory
                    export_path = destination.resolve() / "residual_model.lp"
                    # Backend writes to staging, which gets atomically moved to destination
                    backend_write_path = str(temporary_root / "residual_model.lp")

                # Update config with logical path (for manifest), actual write uses backend_write_path
                config = replace(config, classical_solve=replace(
                    config.classical_solve, model_export_path=str(export_path)
                ))

            # Keep backend writes in staging until publication.
            logger.debug("Invoking experiment workflow")
            try:
                started = perf_counter()
                evidence = {}
                result = run_workflow(
                    problem,
                    adapter,
                    config,
                    mis_solver_registry=mis_solver_registry,
                    classical_solver_registry=classical_solver_registry,
                    _model_export_write_path=backend_write_path,
                )
                if result_processor is not None:
                    result, evidence = result_processor(result, started)
            except Exception:
                logger.exception("Experiment workflow execution failed")
                raise

            # Check if export succeeded and handle external publish
            exported_file = None
            if backend_write_path:
                staging_file = Path(backend_write_path)
                if staging_file.is_file():
                    exported_file = staging_file
                    if is_external_export and external_staging_file:
                        # Move external export to final location before run directory publish
                        # This ensures the external file is published even if run directory
                        # publish fails (but external file not removed on such failure)
                        os.replace(external_staging_file, export_path)
                        exported_file = export_path
                        logger.debug("Published external model export: %s", export_path)

            logger.debug("Writing artifacts to staging")
            try:
                _write_artifacts(
                    temporary_root,
                    experiment_id,
                    problem,
                    result,
                    experiment_metadata or {},
                    exported_file,
                    export_path,
                    is_external_export,
                    command_line,
                    evidence,
                )
                os.replace(temporary_root, destination)
            except Exception:
                logger.exception("Artifact publication failed")
                raise
            logger.info(
                "Published experiment run_id=%s status=%s destination=%s",
                run_id, result.run_result.run_status.value, destination,
            )
        except Exception:
            shutil.rmtree(temporary_root, ignore_errors=True)
            # Clean up external staging file if it wasn't published yet
            if external_staging_file and external_staging_file.is_file():
                external_staging_file.unlink(missing_ok=True)
            raise
        finally:
            if external_staging is not None:
                shutil.rmtree(external_staging, ignore_errors=True)
        return ExperimentRun(
            experiment_id=experiment_id, run_directory=destination, result=result
        )


def _write_artifacts(
    directory: Path,
    experiment_id: str,
    problem: object,
    result: ExperimentWorkflowResult,
    experiment_metadata: Mapping[str, object],
    exported: Path | None,
    export_path: Path | None,
    external_export: bool,
    command_line: str | None,
    evidence: Mapping[str, bytes] | None = None,
) -> None:
    config = result.resolved_config.to_dict()
    problem_data = redact_metadata(to_primitive(problem))
    result_data = result.to_dict()
    files: dict[str, object] = {
        "config_used.json": config,
        "experiment_metadata.json": redact_metadata(to_primitive(experiment_metadata)),
        "problem.json": problem_data,
        "run_result.json": result_data,
    }

    # Write per-round results if reduction was applied
    if result.round_results:
        for round_result in result.round_results:
            files[f"round_{round_result.round_index:02d}_result.json"] = round_result.to_dict()

    # Write recovery attempts if present
    if result.recovery_attempts:
        files["recovery_attempts.json"] = [
            {
                "attempt_index": a.attempt_index,
                "trigger_reason": a.trigger_reason.value if a.trigger_reason else None,
                "expanded_domain_size": a.expanded_domain_size,
                "previous_domain_size": a.previous_domain_size,
                "outcome": a.outcome,
            }
            for a in result.recovery_attempts
        ]

    content_hashes: dict[str, str] = {}
    for filename, payload in (evidence or {}).items():
        if filename not in CERTIFICATE_FILES:
            raise ValueError(f"Unsupported evidence file: {filename}")
        (directory / filename).write_bytes(payload)
        content_hashes[filename] = sha256(payload).hexdigest()
    for filename, contents in files.items():
        _write_json(directory / filename, contents)
        content_hashes[filename] = sha256_hex(contents)

    if command_line and command_line.strip():
        command_bytes = (command_line + "\n").encode("utf-8")
        (directory / COMMAND_LINE_FILENAME).write_bytes(command_bytes)
        content_hashes[COMMAND_LINE_FILENAME] = sha256(command_bytes).hexdigest()
        try:
            favorite = favorite_from_command(command_line)
        except ValueError as error:
            logger.warning("Cannot generate UI favorite: %s", error)
        else:
            _write_json(directory / UI_FAVORITE_FILENAME, favorite)
            content_hashes[UI_FAVORITE_FILENAME] = sha256_hex(favorite)

    model_export = None
    if exported is not None and export_path is not None:
        digest = sha256(exported.read_bytes()).hexdigest()
        model_export = {
            "path": str(export_path), "format": export_path.suffix[1:].lower(),
            "sha256": digest, "external": external_export,
        }
        if not external_export:
            content_hashes[export_path.name] = digest

    # Serialize fixing_manifest for the manifest (if present)
    fixing_manifest_data = None
    if result.cumulative_fixing_manifest is not None:
        fixing_manifest_data = to_primitive(result.cumulative_fixing_manifest)

    manifest: dict[str, object] = {
        "artifact_schema_version": ARTIFACT_SCHEMA_VERSION,
        "producer_version": _producer_version(),
        "created_at": utc_created_at(),
        "experiment_id": experiment_id,
        "run_id": result.run_result.run_id,
        "run_status": result.run_result.run_status.value,
        "round_count": result.reduction_round_count,
        "is_classical_only": result.is_classical_only,
        "has_reduction": result.has_reduction,
        "recovery_attempt_count": len(result.recovery_attempts),
        "config_hash": result.run_result.config_hash,
        "policy_provenance": config["policy_provenance"],
        "fixing_manifest": fixing_manifest_data,
        "files": content_hashes,
        "model_export": model_export,
    }
    if config["mis_solver_id"] == BuiltinMISSolverId.AWS_BRAKET_HYBRID:
        # The full trace is in the hash-checked round result. Put a concise
        # index in the manifest, including for unsuccessful publication attempts.
        jobs = []
        for round_result in result.round_results:
            execution = round_result.mis_execution_result
            if execution and (audit := execution.effective_execution_parameters.get("aws_braket")):
                entry = redact_metadata(to_primitive({
                    key: audit.get(key) for key in (
                        "job_arn", "job_state", "device_arn", "device_type", "problem_identity", "actual_cost",
                        "poll_error_category", "partial_diagnostic",
                    )
                }))
                jobs.append({"round_index": round_result.round_index, **entry})
                manifest.setdefault("aws_braket", entry)  # Legacy single-job notebooks.
        if jobs and "braket_run_id" in experiment_metadata:
            manifest["aws_braket_rounds"] = jobs

    _write_json(directory / "run_manifest.json", manifest)


def _write_json(path: Path, contents: object) -> None:
    """Write readable JSON while content hashes use compact canonical JSON."""
    path.write_text(pretty_json(contents) + "\n", encoding="utf-8")


def _producer_version() -> str:
    from qreduce import __version__

    return __version__


def _require_identifier(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip() or value == ".." or Path(value).name != value:
        raise ValueError(f"{field} must be a non-blank path component.")
