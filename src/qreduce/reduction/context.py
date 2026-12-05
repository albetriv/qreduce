"""Shared validation and provenance helpers for reduction."""

from qreduce.artifacts.metadata import redact_metadata, sha256_hex, to_primitive
from qreduce.domains import ReductionAdapter


def compute_input_hash(adapter: ReductionAdapter, problem: object) -> str | None:
    """Hash the optional redacted input description; unavailable input has no hash."""
    describe = getattr(adapter, "describe_input", None)
    if callable(describe):
        try:
            return sha256_hex(redact_metadata(to_primitive(describe(problem))))
        except Exception:  # noqa: BLE001, S110 - Input identity is optional.
            pass
    return None
