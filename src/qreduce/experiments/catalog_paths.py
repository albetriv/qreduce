"""Directory selection shared by the UIX run catalogs."""

from collections.abc import Iterator
from pathlib import Path


def direct_run_directories(output_root: Path) -> Iterator[Path]:
    """Yield visible direct children with a manifest, never descend into containers."""
    if not output_root.exists():
        return
    for directory in sorted(output_root.iterdir()):
        if (
            not directory.name.startswith(".")
            and not directory.is_symlink()
            and directory.is_dir()
            and (directory / "run_manifest.json").is_file()
        ):
            yield directory


def require_supported_solvers(artifacts, supported) -> None:
    """Reject configurations the family no longer supports, not historical command text."""
    solver = artifacts.config.get("mis_solver_id")
    if artifacts.is_classical_only:
        if solver is not None or artifacts.config.get("mis_execution") is not None:
            raise ValueError("a baseline cannot contain MIS configuration")
    elif solver not in supported:
        raise ValueError(f"incompatible MIS solver {solver!r}")
    classical = artifacts.config.get("classical_solve") or {}
    if classical.get("classical_solver_id") not in {"scip", "cplex"}:
        raise ValueError("incompatible classical solver")
