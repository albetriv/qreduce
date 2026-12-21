"""Read the row-oriented OR-Library set-covering format."""

import re
from pathlib import Path

from .models import InternalAuditProblem


def parse_or_library(text: str) -> InternalAuditProblem:
    """Parse whitespace-delimited tokens without allocating a dense matrix."""
    tokens = (match[0] for match in re.finditer(r"\S+", text))

    def read(convert, field):
        token = next(tokens, None)
        if token is None:
            raise ValueError(f"Truncated instance while reading {field}.")
        try:
            return convert(token)
        except ValueError as exc:
            raise ValueError(f"Invalid {field}: {token!r}.") from exc

    areas = read(int, "area count")
    interventions = read(int, "intervention count")
    if areas <= 0 or interventions <= 0:
        raise ValueError("Area and intervention counts must be positive.")
    costs = tuple(read(float, f"cost of intervention {i}") for i in range(1, interventions + 1))
    coverage = []
    for area in range(1, areas + 1):
        count = read(int, f"coverage count of area {area}")
        if count <= 0:
            raise ValueError(f"Area {area} has no coverage (count {count}).")
        if count > interventions:
            raise ValueError(f"Coverage count exceeds intervention count for area {area}.")
        coverage.append(tuple(read(int, f"intervention index for area {area}") - 1 for _ in range(count)))
    if next(tokens, None) is not None:
        raise ValueError("Unexpected trailing tokens.")
    return InternalAuditProblem(costs, tuple(coverage))


def load_or_library(path: str | Path) -> InternalAuditProblem:
    """Load a local file; never fetch instances during a run."""
    return parse_or_library(Path(path).read_text(encoding="ascii"))