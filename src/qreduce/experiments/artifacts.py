"""Filesystem artifact contracts for repository-internal QReduce experiments."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from qreduce.artifacts.metadata import sha256_hex

ARTIFACT_SCHEMA_VERSION = "1.1"
COMMAND_LINE_FILENAME = "command_line.txt"
UI_FAVORITE_FILENAME = "ui_favorite.json"
CERTIFICATE_FILES = ("certificate_initial.json", "certificate_final.json")
_REQUIRED_ARTIFACT_FILES = (
    "config_used.json",
    "experiment_metadata.json",
    "problem.json",
    "run_result.json",
)
_ROUND_RESULT_PATTERN = re.compile(r"^round_(\d+)_result\.json$")


class ExperimentArtifactError(RuntimeError):
    """Raised when an experiment artifact directory is missing or inconsistent."""


@dataclass(frozen=True, slots=True)
class ExperimentRunArtifacts:
    """Loaded, JSON-native data for one completed repository experiment run."""

    run_directory: Path
    manifest: Mapping[str, object]
    config: Mapping[str, object]
    experiment_metadata: Mapping[str, object]
    problem: object
    result: Mapping[str, object]
    round_results: tuple[Mapping[str, object], ...] = ()
    recovery_attempts: tuple[Mapping[str, object], ...] = ()

    @property
    def schema_version(self) -> str:
        """Return the artifact schema version."""
        return str(self.manifest["artifact_schema_version"])

    @property
    def reduction_round_count(self) -> int:
        """Return the number of reduction rounds (0 for classical-only baseline)."""
        return self.manifest["round_count"]  # type: ignore[return-value]

    @property
    def has_reduction(self) -> bool:
        """True if at least one reduction round was executed."""
        return self.reduction_round_count > 0

    @property
    def mis_sampling(self) -> tuple[dict[str, object], ...]:
        """Recorded MIS sampling counts by round, without inferring legacy values."""
        keys = (
            "effective_mis_reads", "received_distinct_sample_count",
            "processed_unique_sample_count", "aggregated_candidate_count",
        )
        rows = []
        for result in self.round_results:
            metrics = result.get("metrics")
            if isinstance(metrics, Mapping) and any(key in metrics for key in keys):
                rows.append({"round_index": result.get("round_index"), **{key: metrics.get(key) for key in keys}})
        return tuple(rows)

    @property
    def is_classical_only(self) -> bool:
        """Whether the resolved configuration requested the classical baseline."""
        return self.manifest["is_classical_only"] is True

    @property
    def fixing_manifest(self) -> Mapping[str, object] | None:
        """Return the cumulative fixing manifest, if available.

        For classical-only, origin is 'no_reduction' with all items retained.
        """
        manifest_data = self.manifest.get("fixing_manifest")
        if manifest_data is not None and isinstance(manifest_data, dict):
            return manifest_data
        return None


def load_experiment_run(run_directory: str | Path) -> ExperimentRunArtifacts:
    """Load one fully published experiment run without invoking the workflow."""
    directory = Path(run_directory)
    if not directory.is_dir():
        raise ExperimentArtifactError(
            f"Experiment run directory does not exist: {directory}"
        )
    manifest_path = directory / "run_manifest.json"
    if not manifest_path.is_file():
        raise ExperimentArtifactError("Experiment run is incomplete; missing: run_manifest.json")
    manifest = _read_json_object(manifest_path)
    schema_version = manifest.get("artifact_schema_version")
    if schema_version != ARTIFACT_SCHEMA_VERSION:
        raise ExperimentArtifactError(
            f"Unsupported artifact schema version {schema_version!r}; "
            f"expected {ARTIFACT_SCHEMA_VERSION!r}."
        )
    _require_string(manifest, "experiment_id")
    _require_string(manifest, "run_id")
    _require_string(manifest, "created_at")
    round_count = manifest.get("round_count")
    if not isinstance(round_count, int) or isinstance(round_count, bool) or round_count < 0:
        raise ExperimentArtifactError("Artifact manifest round_count must be a non-negative integer.")
    if not isinstance(manifest.get("is_classical_only"), bool):
        raise ExperimentArtifactError("Artifact manifest is_classical_only must be a boolean.")

    missing_files = [
        name for name in _REQUIRED_ARTIFACT_FILES if not (directory / name).is_file()
    ]
    if missing_files:
        raise ExperimentArtifactError(
            f"Experiment run is incomplete; missing: {', '.join(missing_files)}"
        )

    config = _read_json_object(directory / "config_used.json")
    experiment_metadata = _read_json_object(directory / "experiment_metadata.json")
    problem = _read_json(directory / "problem.json")
    result = _read_json_object(directory / "run_result.json")

    round_results, round_files = _load_round_results(directory, manifest)
    if round_count != len(round_results):
        raise ExperimentArtifactError("Artifact manifest round_count does not match the published round results.")
    _validate_reduction_flags(manifest, config, round_count)
    recovery_attempts, recovery_file = _load_recovery_attempts(directory, manifest)

    # Hash non-JSON artifacts as raw bytes.
    extra_hashes: dict[str, str] = {}
    expected_hashes = manifest.get("files")
    if isinstance(expected_hashes, dict):
        for filename in CERTIFICATE_FILES:
            if filename in expected_hashes:
                try:
                    extra_hashes[filename] = sha256((directory / filename).read_bytes()).hexdigest()
                except OSError as error:
                    raise ExperimentArtifactError(f"Cannot load artifact {filename}.") from error
    if isinstance(expected_hashes, dict) and COMMAND_LINE_FILENAME in expected_hashes:
        try:
            command_bytes = (directory / COMMAND_LINE_FILENAME).read_bytes()
        except OSError as error:
            raise ExperimentArtifactError(f"Cannot load artifact {COMMAND_LINE_FILENAME}.") from error
        extra_hashes[COMMAND_LINE_FILENAME] = sha256(command_bytes).hexdigest()

    model_export = manifest.get("model_export")
    if isinstance(model_export, dict) and model_export.get("external") is False:
        path = model_export.get("path")
        if not isinstance(path, str) or Path(path).suffix.lower() not in {".lp", ".mps"}:
            raise ExperimentArtifactError("Invalid model export path in manifest.")
        filename = Path(path).name
        try:
            extra_hashes[filename] = sha256((directory / filename).read_bytes()).hexdigest()
        except OSError as error:
            raise ExperimentArtifactError(f"Cannot load model export {filename}.") from error
        if extra_hashes[filename] != model_export.get("sha256"):
            raise ExperimentArtifactError(f"Content hash mismatch for artifact {filename}.")

    # Build files dict for hash validation
    files_for_hash: dict[str, object] = {
        "config_used.json": config,
        "experiment_metadata.json": experiment_metadata,
        "problem.json": problem,
        "run_result.json": result,
    }
    if isinstance(expected_hashes, dict) and UI_FAVORITE_FILENAME in expected_hashes:
        files_for_hash[UI_FAVORITE_FILENAME] = _read_json_object(directory / UI_FAVORITE_FILENAME)

    # Add round results to hash validation
    files_for_hash.update(round_files)

    # Add recovery attempts to hash validation
    if recovery_file:
        files_for_hash.update(recovery_file)

    _validate_content_hashes(manifest, files_for_hash, extra_hashes)

    return ExperimentRunArtifacts(
        run_directory=directory,
        manifest=manifest,
        config=config,
        experiment_metadata=experiment_metadata,
        problem=problem,
        result=result,
        round_results=round_results,
        recovery_attempts=recovery_attempts,
    )


def first_round_canonical_problem(artifacts: ExperimentRunArtifacts) -> Mapping[str, object]:
    """Read the compiled canonical MWIS problem persisted in round zero."""
    for result in artifacts.round_results:
        if result.get("round_index") != 0:
            continue
        compilation = result.get("mis_compilation_result")
        job = compilation.get("compiled_job") if isinstance(compilation, Mapping) else None
        problem = job.get("compiled_problem") if isinstance(job, Mapping) else None
        if isinstance(problem, Mapping):
            return problem
        break
    raise ExperimentArtifactError("Artifacts do not contain a compiled canonical MWIS problem for round 0.")


def _load_round_results(
    directory: Path, manifest: Mapping[str, object]
) -> tuple[tuple[Mapping[str, object], ...], dict[str, object]]:
    """Load round_XX_result.json files if present in manifest."""
    expected_hashes = manifest.get("files", {})
    if not isinstance(expected_hashes, dict):
        return (), {}

    round_files: list[tuple[int, Mapping[str, object]]] = []
    files_for_hash: dict[str, object] = {}

    for filename in expected_hashes:
        match = _ROUND_RESULT_PATTERN.match(filename)
        if match:
            round_index = int(match.group(1))
            filepath = directory / filename
            if not filepath.is_file():
                raise ExperimentArtifactError(
                    f"Round result file listed in manifest but missing: {filename}"
                )
            content = _read_json_object(filepath)
            payload_index = content.get("round_index")
            if type(payload_index) is not int or payload_index != round_index:
                raise ExperimentArtifactError(f"Artifact round_index does not match the filename: {filename}")
            round_files.append((round_index, content))
            files_for_hash[filename] = content

    round_files.sort(key=lambda x: x[0])
    if any(index != expected for expected, (index, _) in enumerate(round_files)):
        raise ExperimentArtifactError("Artifact round indices must be unique and contiguous starting at zero.")
    return tuple(content for _, content in round_files), files_for_hash


def _validate_reduction_flags(
    manifest: Mapping[str, object], config: Mapping[str, object], round_count: int,
) -> None:
    has_reduction = round_count > 0
    if "has_reduction" in manifest and manifest["has_reduction"] is not has_reduction:
        raise ExperimentArtifactError("Artifact manifest has_reduction must be a boolean matching round_count.")

    reduction = config.get("reduction")
    max_rounds = reduction.get("max_reduction_rounds") if isinstance(reduction, Mapping) else None
    requested_baseline = type(max_rounds) is int and max_rounds == 0
    if manifest["is_classical_only"] is not requested_baseline or (requested_baseline and has_reduction):
        raise ExperimentArtifactError(
            "Artifact manifest is_classical_only is inconsistent with the configuration or published rounds."
        )


def _load_recovery_attempts(
    directory: Path, manifest: Mapping[str, object]
) -> tuple[tuple[Mapping[str, object], ...], dict[str, object]]:
    """Load recovery_attempts.json if present in manifest."""
    expected_hashes = manifest.get("files", {})
    if not isinstance(expected_hashes, dict):
        return (), {}

    filename = "recovery_attempts.json"
    if filename not in expected_hashes:
        return (), {}

    filepath = directory / filename
    if not filepath.is_file():
        raise ExperimentArtifactError(
            f"Recovery attempts file listed in manifest but missing: {filename}"
        )

    content = _read_json(filepath)
    if not isinstance(content, list):
        raise ExperimentArtifactError(
            f"Recovery attempts file must contain a JSON array: {filename}"
        )

    return tuple(content), {filename: content}  # type: ignore[misc]


def _read_json(path: Path) -> object:
    try:
        with path.open(encoding="utf-8") as artifact_file:
            return json.load(artifact_file)
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ExperimentArtifactError(
            f"Cannot load JSON artifact {path}: {error}"
        ) from error


def _read_json_object(path: Path) -> Mapping[str, object]:
    value = _read_json(path)
    if not isinstance(value, dict):
        raise ExperimentArtifactError(f"Artifact {path} must contain a JSON object.")
    return value


def _require_string(values: Mapping[str, object], field: str) -> None:
    if not isinstance(values.get(field), str) or not values[field].strip():
        raise ExperimentArtifactError(f"Artifact manifest has no non-blank {field!r}.")


def _validate_content_hashes(
    manifest: Mapping[str, object], files: Mapping[str, object],
    extra_hashes: Mapping[str, str],
) -> None:
    expected_hashes = manifest.get("files")
    if not isinstance(expected_hashes, dict):
        raise ExperimentArtifactError(
            "Artifact manifest must contain a file-hash object."
        )
    if set(expected_hashes) != set(files) | set(extra_hashes):
        raise ExperimentArtifactError(
            "Artifact manifest file hashes do not match the published files."
        )
    for filename, contents in files.items():
        expected_hash = expected_hashes[filename]
        if not isinstance(expected_hash, str) or expected_hash != sha256_hex(contents):
            raise ExperimentArtifactError(
                f"Content hash mismatch for artifact {filename}."
            )
    for filename, digest in extra_hashes.items():
        if expected_hashes[filename] != digest:
            raise ExperimentArtifactError(f"Content hash mismatch for artifact {filename}.")
