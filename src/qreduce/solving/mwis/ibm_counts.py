"""Decode IBM measurement counts into canonical unscored MWIS samples."""

from qreduce.solving.mwis.contracts import RawMISSample


def decode_counts(counts, job, backend_id, execution_parameters):
    """Preserve every measured candidate for pipeline normalization and ranking."""
    if not counts:
        raise ValueError("Empty IBM measurement counts.")
    for bits, count in counts.items():
        if (
            not isinstance(bits, str)
            or len(bits) != len(job.node_order)
            or set(bits) - {"0", "1"}
            or not isinstance(count, int)
            or isinstance(count, bool)
            or count <= 0
        ):
            raise ValueError("Invalid IBM measurement counts.")
    return tuple(
        RawMISSample(
            raw_sample_id=f"{job.compiled_job_id}:sample:{i:04d}",
            node_order=job.node_order,
            delta=tuple(int(bit) for bit in reversed(bits)),
            occurrence_count=count,
            source_provider_id="ibm",
            source_backend_id=backend_id,
            effective_compilation_parameters=job.effective_compilation_parameters,
            effective_execution_parameters=execution_parameters,
        )
        for i, (bits, count) in enumerate(sorted(counts.items()))
    )
