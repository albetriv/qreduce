"""Directory selection shared by the UIX run catalogs."""

from collections.abc import Iterator
from pathlib import Path


def direct_run_directories(output_root: Path) -> Iterator[Path]:
    """Yield visible direct children with a manifest, never descend into containers."""
    for directory in sorted(output_root.iterdir()):
        if (not directory.name.startswith(".") and not directory.is_symlink()
                and directory.is_dir() and (directory / "run_manifest.json").is_file()):
            yield directory