"""Generate local Internal Audit UIX catalogs without starting any solver."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from qreduce.experiments.artifacts import ExperimentArtifactError, load_experiment_run
from qreduce.experiments.catalog_paths import (
    direct_run_directories,
    require_supported_solvers,
)
from qreduce.experiments.mis_options import DWAVE

from .analysis import comparison_record
from .datasets import load_or_library

INSTANCE_DIRECTORY = Path("data/benchmarks/or_library/set_covering")
GLOBALS = {"instances": "QReduceInternalAuditInstances", "runs": "QReduceInternalAuditRuns"}


def _publish(destination: Path, kind: str, entries: list[dict]) -> None:
    content = f"window.{GLOBALS[kind]} = {json.dumps(entries, ensure_ascii=True, allow_nan=False)};\n"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as staging:
        temporary_path = Path(staging.name)
    try:
        temporary_path.write_text(content, encoding="ascii")
        os.replace(temporary_path, destination)
    finally:
        temporary_path.unlink(missing_ok=True)


def write_instance_catalog(repository_root: Path, destination: Path) -> int:
    """Publish IDs, paths and dimensions for numeric instances accepted by the parser."""
    directory = repository_root / INSTANCE_DIRECTORY
    entries = []
    if directory.exists():
        for path in sorted(directory.glob("*.txt")):
            if not path.is_file() or path.name.lower().startswith("rail"):
                continue
            try:
                problem = load_or_library(path)
            except (OSError, ValueError):
                continue
            entries.append({
                "id": path.stem,
                "path": path.relative_to(repository_root).as_posix(),
                "areas": len(problem.coverage),
                "interventions": len(problem.costs),
            })
    _publish(destination, "instances", entries)
    return len(entries)


def write_run_catalog(output_root: Path, destination: Path) -> tuple[int, list[str]]:
    """Validate persisted artifacts and publish only their comparison fields."""
    entries = []
    skipped = []
    if output_root.exists():
        for directory in direct_run_directories(output_root):
            try:
                artifacts = load_experiment_run(directory)
                if artifacts.manifest["experiment_id"] != "internal_audit":
                    continue
                require_supported_solvers(artifacts, (DWAVE,))
                if artifacts.manifest["run_id"] != directory.name:
                    raise ValueError("manifest run_id does not match the directory name")
                entries.append(comparison_record(artifacts))
            except (ExperimentArtifactError, OSError, ValueError) as error:
                skipped.append(f"{directory.name}: {error}")
    _publish(destination, "runs", entries)
    return len(entries), skipped
