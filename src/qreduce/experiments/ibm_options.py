"""Validation of IBM MIS experiment options."""


from qreduce.config import validate_timeout_value
from qreduce.solving.mwis.ibm_local_backend import MAX_SHOTS

IBM_QPU_DEFAULT_SHOTS = 1024
IBM_QPU_DEFAULT_WAIT_SECONDS = 60.0


def validate_ibm_options(
    solver: str,
    shots: int | None,
    seed: int | None,
    *,
    device: str | None = None,
    wait_timeout_seconds: float | None = None,
) -> None:
    """Reject invalid or incompatible IBM options before backend construction."""
    if shots is not None and solver not in {"ibm_local_simulator", "ibm_cloud_qpu"}:
        raise ValueError("IBM shots require ibm_local_simulator or ibm_cloud_qpu")
    if seed is not None and solver != "ibm_local_simulator":
        raise ValueError("IBM seed options require ibm_local_simulator")
    if shots is not None and (
        isinstance(shots, bool) or not isinstance(shots, int) or not 1 <= shots <= MAX_SHOTS
    ):
        raise ValueError(f"ibm_shots must be an integer between 1 and {MAX_SHOTS}")
    if seed is not None and (isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 2**32 - 1):
        raise ValueError("ibm_seed must be an integer between 0 and 4294967295")
    if solver == "ibm_cloud_qpu":
        if not isinstance(device, str) or not device.strip():
            raise ValueError("ibm_cloud_qpu requires an explicit --ibm-device")
    elif device is not None or wait_timeout_seconds is not None:
        raise ValueError("--ibm-device and --ibm-wait-timeout-seconds require ibm_cloud_qpu")
    if wait_timeout_seconds is not None:
        error = validate_timeout_value(wait_timeout_seconds, "--ibm-wait-timeout-seconds")
        if error:
            raise ValueError(error)
