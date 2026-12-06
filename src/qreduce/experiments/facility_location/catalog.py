"""Generate local Facility Location UIX catalogs without starting any solver."""

import argparse
import json
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from qreduce.experiments.artifacts import ExperimentArtifactError, load_experiment_run

from .analysis import comparison_record
from .datasets import load_or_library

INSTANCE_DIRECTORY = Path("data/benchmarks/or_library/capacitated_facility_location")
OUTPUT_ROOT = Path("outputs/facility_location")
FILENAMES = {kind: f"facility_location_{kind}.js" for kind in ("instances", "runs")}
GLOBALS = {"instances": "QReduceFacilityLocationInstances", "runs": "QReduceFacilityLocationRuns"}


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
    """Publish paths and facility counts for numeric instances accepted by the parser."""
    directory = repository_root / INSTANCE_DIRECTORY
    entries = []
    if directory.exists():
        for path in sorted(directory.iterdir()):
            if not path.is_file() or path.name == "manifest.json":
                continue
            try:
                problem = load_or_library(path)
            except (OSError, ValueError):
                continue
            entries.append({
                "label": path.name,
                "path": path.relative_to(repository_root).as_posix(),
                "facilities": len(problem.capacities),
            })
    _publish(destination, "instances", entries)
    return len(entries)


def write_run_catalog(output_root: Path, destination: Path) -> tuple[int, list[str]]:
    """Validate persisted artifacts and publish only their comparison fields."""
    entries = []
    skipped = []
    if output_root.exists():
        for directory in sorted(output_root.iterdir()):
            if not directory.is_dir() or directory.name.startswith("."):
                continue
            try:
                artifacts = load_experiment_run(directory)
                if artifacts.manifest["experiment_id"] != "facility-location":
                    continue
                if artifacts.manifest["run_id"] != directory.name:
                    raise ValueError("manifest run_id does not match the directory name")
                entries.append(comparison_record(artifacts))
            except (ExperimentArtifactError, OSError, ValueError) as error:
                skipped.append(f"{directory.name}: {error}")
    _publish(destination, "runs", entries)
    return len(entries), skipped


def main(argv: list[str] | None = None) -> int:
    """Build the selected catalog from the repository root."""
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="kind", required=True)
    instances = subcommands.add_parser("instances", help="Index local OR-Library inputs")
    runs = subcommands.add_parser("runs", help="Index validated run artifacts")
    runs.add_argument("--output-root", type=Path, default=OUTPUT_ROOT)
    for kind, command in (("instances", instances), ("runs", runs)):
        command.add_argument("--catalog", type=Path, default=OUTPUT_ROOT / FILENAMES[kind])
    args = parser.parse_args(argv)
    try:
        if args.kind == "instances":
            count = write_instance_catalog(Path.cwd(), args.catalog)
        else:
            count, skipped = write_run_catalog(args.output_root, args.catalog)
            for message in skipped:
                print(f"Skipped {message}", file=sys.stderr)
    except (OSError, ValueError) as error:
        print(f"Cannot update UIX catalog: {error}", file=sys.stderr)
        return 1
    print(f"{count} {args.kind} indexed: {args.catalog.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())