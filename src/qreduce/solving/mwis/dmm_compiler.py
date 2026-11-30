"""Standalone weighted Pulser compiler and exhaustive canonical fidelity check."""

from dataclasses import dataclass
import math

from qreduce.mwis.graph import CanonicalMWISProblem
from qreduce.solving.mwis.geometry_diagnostics import QuboFidelity, verify_qubo_fidelity


class FidelityError(ValueError):
    """The physical model cannot be certified against the canonical QUBO."""


# The shared report is the authoritative fidelity result.
FidelityReport = QuboFidelity


@dataclass(frozen=True)
class CompiledDMM:
    sequence: object
    detunings: tuple[float, ...]
    report: FidelityReport


def verify_fidelity(problem, detunings, coordinates, c6, *, scale=1.0,
                    tolerance=1e-9, max_nodes=12):
    """Delegate certification to the common geometry verifier, failing closed."""
    nodes = problem.qubo.node_order
    if len(detunings) != len(nodes):
        raise ValueError('detunings must match node order')
    report = verify_qubo_fidelity(
        problem.qubo, coordinates, dict(zip(nodes, detunings)), c6,
        scale=scale, tolerance=tolerance, max_enumeration_size=max_nodes,
    )
    if report.status == 'unverifiable':
        raise FidelityError('fidelity not verifiable: enumeration limit exceeded')
    if report.status != 'faithful':
        raise FidelityError('physical minimum is non-optimal or numerically ambiguous')
    return report


def _dmm_ramp(duration_ns, spread, channel, detuning_map, programmed_weights):
    """Keep the original ramp when valid, otherwise adjust only its start."""
    from pulser import Pulse
    from pulser.waveforms import RampWaveform

    original = RampWaveform(duration_ns, 0., -spread)
    try:
        channel.validate_pulse(Pulse.ConstantAmplitude(0., original, 0.), detuning_map)
    except ValueError as exc:
        weights = detuning_map.weights
        minimum = channel.min_avg_abs_detuning
        weakest_raw = min(weight for weight in weights if weight > 0.)
        if weakest_raw * (spread / 2.) >= minimum:
            raise

        # A non-positive linear ramp has mean magnitude (start + spread)/2,
        # where start is the magnitude of its initial detuning. Account for
        # both the raw map and the rounded nonzero weights used by Pulser.
        weakest = min(weight for weight in (*weights, *programmed_weights) if weight > 0.)
        start = math.nextafter(2. * (minimum / weakest) - spread, math.inf)
        peak = max(start, spread)
        if (
            not math.isfinite(peak)
            or (channel.bottom_detuning is not None
                and peak * max(max(weights), max(programmed_weights)) > -channel.bottom_detuning)
            or (channel.total_bottom_detuning is not None
                and peak * max(math.fsum(weights), math.fsum(programmed_weights))
                > -channel.total_bottom_detuning)
        ):
            raise ValueError(
                'DMM ramp infeasible within channel limits with unchanged final detuning'
            ) from exc
        return RampWaveform(duration_ns, -start, -spread)
    return original


def compile_dmm(problem: CanonicalMWISProblem, register, device, *, scale=1.0,
                duration_ns=1000, amplitude=1.0, initial_detuning=-5.0,
                tolerance=1e-9, max_nodes=12):
    """Compile simultaneous global and DMM sweeps and certify their endpoint.

    The caller supplies the register and scale; no backend execution is done.
    Pulser validates channel limits. Compilation failure must prevent execution.
    """
    from pulser import Pulse, Sequence
    from pulser.register.weight_maps import WEIGHT_PRECISION
    from pulser.waveforms import InterpolatedWaveform, RampWaveform

    nodes = problem.qubo.node_order
    if len(nodes) > max_nodes:
        raise FidelityError('fidelity not verifiable: enumeration limit exceeded')
    if not nodes or tuple(register.qubit_ids) != nodes:
        raise ValueError('register order must match nonempty canonical node order')
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError('scale must be finite and positive')
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError('tolerance must be finite and nonnegative')
    if not isinstance(duration_ns, int) or duration_ns < 4 or not math.isfinite(amplitude) or amplitude <= 0 or not math.isfinite(initial_detuning):
        raise ValueError('invalid pulse parameters')
    target = tuple(-scale * problem.qubo.linear[n] for n in nodes)
    if not all(math.isfinite(value) for value in target):
        raise ValueError('non-finite detuning')
    global_final = max(target)
    spread = global_final - min(target)
    if not math.isfinite(spread):
        raise ValueError('non-finite DMM detuning spread')
    seq = Sequence(register, device)
    seq.declare_channel('global', 'rydberg_global')
    amp = InterpolatedWaveform(duration_ns, [0., amplitude, amplitude, 0.], times=[0., .15, .85, 1.])
    det = RampWaveform(duration_ns, initial_detuning, global_final)
    seq.add(Pulse(amp, det, 0.), 'global')
    actual = tuple(float(det.last_value) for _ in nodes)
    endpoint_tolerance = tolerance
    if spread:
        if not device.dmm_channels:
            raise ValueError('device has no DMM')
        weights = tuple((global_final - value) / spread for value in target)
        detuning_map = register.define_detuning_map(dict(zip(nodes, weights)))
        weight_map = detuning_map.get_qubit_weight_map(register.qubits)
        programmed_weights = tuple(float(weight_map[node]) for node in nodes)
        dmm_id, channel = next(iter(device.dmm_channels.items()))
        seq.config_detuning_map(detuning_map, dmm_id)
        dmm_waveform = _dmm_ramp(duration_ns, spread, channel, detuning_map, programmed_weights)
        seq.add_dmm_detuning(dmm_waveform, dmm_id)
        actual = tuple(float(det.last_value) + float(dmm_waveform.last_value) * weight
                       for weight in programmed_weights)
        # Half a unit at Pulser's map precision, expressed in detuning units.
        # This only affects the endpoint encoding check, not QUBO certification.
        endpoint_tolerance += spread * (0.5 * 10. ** -WEIGHT_PRECISION)
        if seq.get_duration(dmm_id) != seq.get_duration('global'):
            raise ValueError('DMM and global pulse are not synchronized')
    if any(not math.isfinite(a) or abs(a - b) > endpoint_tolerance for a, b in zip(actual, target)):
        raise ValueError('DMM detuning precision insufficient')
    if seq.get_duration('global') != duration_ns:
        raise ValueError('device changed pulse duration')
    report = verify_fidelity(problem, actual, register.qubits, device.interaction_coeff,
                             scale=scale, tolerance=tolerance, max_nodes=max_nodes)
    return CompiledDMM(seq, actual, report)
