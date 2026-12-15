"""Run and compare one-factor sweeps for the selected 250-asset portfolio."""

import argparse
import math
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from qreduce.experiments.artifacts import ExperimentRunArtifacts, load_experiment_run
from qreduce.experiments.portfolio_mv.models import load_generation_policy

STUDY_ID = "ptf_250_daily_graph_stability"
BASELINE_ID = "ptf_250_daily_classic"
CENTER_ID = "ptf_250_daily_graph_reduce"
POINTS_DIRECTORY = "stability"
_REDUCED_PREFIX = f"{STUDY_ID}_reduce"
CENTER_THRESHOLD = 0.65
SWEEP_POINTS = tuple(
    (value, CENTER_ID if value == CENTER_THRESHOLD else f"{_REDUCED_PREFIX}_corr_{value:.2f}".replace(".", ""))
    for value in (0.61, 0.63, CENTER_THRESHOLD, 0.67, 0.69)
)
ABS_TOL = 1e-8
MAX_RELATIVE_WORSENING = 0.01
MIN_REDUCTION = 0.50
_COUNT_KEYS = ("binary_free", "integer_free", "continuous_free")
_THRESHOLD_KEY = "correlation_absolute_threshold"
_GENERATION = "generation_policy"
_GRAPH = "portfolio_graph_policy"
_SEED_DATA = {"asset_ids", "expected_returns", "covariance", "retention_scores"}


@dataclass(frozen=True)
class SweepAxis:
    """Describe one CLI factor, its persisted field and the reference point."""

    label: str
    flag: str
    section: str
    field: str
    center: int | float
    values: tuple[int | float, ...]
    anchor_id: str = CENTER_ID

    @property
    def changes_problem(self) -> bool:
        """Return whether each changed value needs a separate baseline."""
        return self.section == _GENERATION


AXES = {
    "corr": SweepAxis("Soglia di correlazione assoluta", "--correlation-threshold", _GRAPH,
                      _THRESHOLD_KEY, CENTER_THRESHOLD, tuple(value for value, _ in SWEEP_POINTS)),
    "cap": SweepAxis("Tetto del dominio residuo (asset)", "--candidate-domain-max-items", "reduction",
                     "candidate_domain_max_items", 125, (75, 90, 100, 110, 125)),
    "return": SweepAxis("Tolleranza relativa sui rendimenti", "--near-duplicate-max-relative-return-difference",
                        _GRAPH, "near_duplicate_max_relative_return_difference", 0.30, (0.10, 0.20, 0.30, 0.40, 0.50)),
    "variance": SweepAxis("Tolleranza relativa sulle varianze", "--near-duplicate-max-relative-variance-difference",
                          _GRAPH, "near_duplicate_max_relative_variance_difference", 0.30, (0.10, 0.20, 0.30, 0.40, 0.50)),
    "seed": SweepAxis("Seed di generazione", "--generation-seed", _GENERATION, "random_seed",
                       42, (40, 41, 42, 43, 44)),
}
TUNING_AXES = tuple(name for name in AXES if name != "seed")
_COMMON_ARGS = (
    "--asset-count", "250", "--observation-count", "2500", "--generation-seed", "42",
    "--risk-aversion", "2.5", "--lower-bound", "0.02", "--upper-bound", "0.2",
    "--min-selected-assets", "10", "--max-selected-assets", "20",
    "--classical-solver-id", "scip",
    "--max-end-to-end-runtime-seconds", "120", "--graph-edge-mode", "near_duplicate",
)
_CLASSIC_ARGS = ("--max-reduction-rounds", "0", "--classical-time-limit-seconds", "0")
_REDUCED_ARGS = (
    "--mis-solver-id", "dwave_simulated_annealing",
    "--mis-num-reads", "1000", "--mis-num-sweeps", "1000",
    "--mis-embedding-profile", "none",
    "--max-reduction-rounds", "1", "--classical-time-limit-seconds", "60",
    "--near-duplicate-max-relative-return-difference", "0.3",
    "--near-duplicate-max-relative-variance-difference", "0.3",
    "--candidate-domain-max-items", "125", "--min-reduction-ratio", "0.5",
    "--candidate-domain-min-items", "1", "--target-binary-variables", "3",
    "--num-source-mis-candidates", "1", "--max-recovery-attempts", "0",
)


def _finite(value):
    return value if type(value) in (float, int) and math.isfinite(value) else None


def _counts(data):
    if not isinstance(data, Mapping):
        return None
    counts = tuple(data.get(key) for key in _COUNT_KEYS)
    return counts if all(type(count) is int and count >= 0 for count in counts) else None


def _load(root: Path, run_id: str) -> ExperimentRunArtifacts:
    run = load_experiment_run(root / run_id)
    if run.manifest["run_id"] != run_id or run.manifest["experiment_id"] != "synthetic-portfolio":
        raise ValueError(f"{run.run_directory}: run ID or experiment does not match the sweep.")
    try:
        load_generation_policy(run.experiment_metadata.get(_GENERATION))
    except ValueError as exc:
        raise ValueError(f"{run.run_directory}: {exc}") from exc
    return run


def _summary(run: ExperimentRunArtifacts) -> dict:
    result = run.result
    status = result.get("run_result") or {}
    postcheck = result.get("postcheck_result") or {}
    solver = result.get("classical_result") or {}
    original = _counts(result.get("original_variable_counts"))
    # A model assembled before a failed solve is not an effectively solved residual.
    residual = _counts(result.get("residual_variable_counts")) if solver else None
    return {
        "run_id": run.manifest["run_id"],
        "run_status": run.manifest["run_status"],
        "solver_status": solver.get("classical_solver_status"),
        "gap": _finite(solver.get("gap")),
        "postcheck": postcheck.get("postcheck_feasible"),
        "objective": _finite(postcheck.get("objective_recomputed")),
        "original_counts": original,
        "residual_counts": residual,
        "original_total": sum(original) if original is not None else None,
        "residual_total": sum(residual) if residual is not None else None,
        "graph_edges": _graph_edges(run),
        "mis_assets": _mis_assets(run),
        "retained_assets": (len(result["final_retained_item_ids"])
                            if not run.is_classical_only and isinstance(result.get("final_retained_item_ids"), list)
                            else None),
        "original_optimality": result.get("original_problem_optimality_claim"),
        "diagnostic": (status.get("diagnostic_message") or status.get("terminal_reason")
                       or "; ".join(postcheck.get("failure_reasons") or ())),
    }


def _graph_edges(run):
    if len(run.round_results) != 1:
        return None
    compiled = (run.round_results[0].get("mis_compilation_result") or {}).get("compiled_job") or {}
    graph = (compiled.get("compiled_problem") or {}).get("graph") or {}
    edges = graph.get("edges")
    return len(edges) if isinstance(edges, list) else None


def _mis_assets(run):
    if len(run.round_results) != 1:
        return None
    samples = run.round_results[0].get("selected_mis_samples")
    if not samples:
        return None
    return len({node for sample in samples for node, bit in zip(sample["node_order"], sample["delta"], strict=True) if bit})


def _domain_overlap(anchor, run):
    if anchor is None or run is None:
        return None
    left = anchor.result.get("final_retained_item_ids")
    right = run.result.get("final_retained_item_ids")
    if not isinstance(left, list) or not isinstance(right, list) or not left or not right:
        return None
    left, right = set(left), set(right)
    return 100 * len(left & right) / len(left | right)


def _eligible(row: dict) -> bool:
    return (row["run_status"] in {"success", "partial_success"}
            and row["postcheck"] is True and row["objective"] is not None)


def _same_problem(baseline, run):
    if (run.problem != baseline.problem or run.result.get("objective_sense") != "minimize"
            or baseline.result.get("objective_sense") != "minimize"):
        raise ValueError(f"{run.run_directory}: original problem or objective sense differs from baseline.")
    if run.experiment_metadata.get("generation_policy") != baseline.experiment_metadata.get("generation_policy"):
        raise ValueError(f"{run.run_directory}: generation policy differs from baseline.")


def _graph_policy(run):
    policy = run.experiment_metadata.get("portfolio_graph_policy")
    if not isinstance(policy, Mapping) or _THRESHOLD_KEY not in policy:
        raise ValueError(f"{run.run_directory}: missing correlation policy.")
    return policy


def _fixed_config(run):
    return {key: value for key, value in run.config.items() if key != "run_identity"}


def _check_point(baseline, center, run, threshold):
    _same_problem(baseline, run)
    graph_policy = _graph_policy(run)
    fixed_policy = {key: value for key, value in _graph_policy(center).items() if key != _THRESHOLD_KEY}
    if dict(graph_policy) != {**fixed_policy, _THRESHOLD_KEY: threshold}:
        raise ValueError(f"{run.run_directory}: graph policy differs beyond the expected threshold.")
    if run.is_classical_only or _fixed_config(run) != _fixed_config(center):
        raise ValueError(f"{run.run_directory}: reduction configuration differs from the center.")


def _compare(baseline: dict, row: dict) -> dict:
    original = row.get("original_total")
    residual = row.get("residual_total")
    if (row.get("original_counts") is not None and baseline.get("original_counts") is not None
            and row["original_counts"] != baseline["original_counts"]):
        raise ValueError(f"{row['run_id']}: original logical counts differ from baseline.")
    comparable_counts = (
        original is not None and original > 0 and residual is not None
        and all(r <= o for r, o in zip(row["residual_counts"], row["original_counts"], strict=True))
    )
    reduction = 100 * (original - residual) / original if comparable_counts else None
    reference = abs(baseline["objective"]) if _valid_reference(baseline) else None
    absolute_only = reference is not None and reference <= ABS_TOL
    delta = row["objective"] - baseline["objective"] if reference is not None and _eligible(row) else None
    limit = ABS_TOL if reference is None or absolute_only else MAX_RELATIVE_WORSENING * reference + ABS_TOL
    return {
        **row,
        "reduction_pct": reduction,
        "objective_delta": delta,
        "objective_delta_pct": 100 * delta / reference if delta is not None and not absolute_only else None,
        "comparison_mode": (None if reference is None else "absolute" if absolute_only else "relative"),
        "meets_criteria": (delta is not None and max(0, delta) <= limit
                           and reduction is not None and reduction >= 100 * MIN_REDUCTION),
    }


def _valid_reference(row):
    return _eligible(row) and bool(row["original_total"]) and row["residual_counts"] == row["original_counts"]


def _missing(template, run_id):
    return dict.fromkeys(template) | {"run_id": run_id, "run_status": "missing", "diagnostic": "Artefatto non pubblicato"}


def load_stability_results(output_root: str | Path) -> tuple[dict, list[dict]]:
    """Load the comparison, retaining missing points and failed postchecks in the table."""
    return _load_correlation(_artifact_reader(Path(output_root), anchors=()))


def _point_root(root: Path, run_id: str, anchors: tuple[str, ...]) -> Path:
    """Keep designated anchors flat; otherwise prefer nested runs with a legacy fallback."""
    if run_id in anchors:
        return root
    nested = root / POINTS_DIRECTORY
    return nested if (nested / run_id).exists() or not (root / run_id).exists() else root


def _artifact_reader(root: Path, *, cache_points=True, anchors=(BASELINE_ID, CENTER_ID)):
    by_id = {}

    def artifact(run_id, *, required=False):
        if run_id not in by_id:
            directory = _point_root(root, run_id, anchors)
            run = _load(directory, run_id) if required or (directory / run_id).exists() else None
            if required or cache_points:
                by_id[run_id] = run
            return run
        return by_id[run_id]

    return artifact


def _load_correlation(artifact):
    baseline = artifact(BASELINE_ID, required=True)
    center = artifact(CENTER_ID, required=True)
    summary = _summary(baseline)
    if not baseline.is_classical_only or not _valid_reference(summary):
        raise ValueError(f"{baseline.run_directory}: no valid full-problem classical reference.")
    rows = []
    for threshold, run_id in SWEEP_POINTS:
        run = artifact(run_id)
        if run is not None:
            _check_point(baseline, center, run, threshold)
            row = _summary(run)
        else:
            row = _missing(summary, run_id)
        rows.append(_compare(summary, {**row, "threshold": threshold}))
    return summary, rows


def _point_ids(name, value):
    return _study_point_ids(AXES, STUDY_ID, BASELINE_ID, name, value)


def _study_point_ids(axes, study_id, baseline_id, name, value):
    axis = axes[name]
    if value == axis.center:
        return baseline_id, axis.anchor_id
    token = f"{value:.2f}".replace(".", "") if name == "corr" else str(value).replace(".", "p")
    suffix = f"{name}_{token}"
    baseline = f"{study_id}_classic_{suffix}" if axis.changes_problem else baseline_id
    return baseline, f"{study_id}_reduce_{suffix}"


def _check_variant(anchor, run, axis, value):
    """Compare against the appropriate classical or reduced anchor, not against another point."""
    def expected(data, section):
        return {**data, axis.field: value} if axis.section == section else data

    config = _fixed_config(anchor)
    if axis.section == "reduction" and not anchor.is_classical_only:
        config["reduction"] = expected(config["reduction"], "reduction")
    model = run.problem
    anchor_model = anchor.problem
    if axis.section == _GENERATION:
        model = {k: v for k, v in model.items() if k not in _SEED_DATA}
        anchor_model = {k: v for k, v in anchor_model.items() if k not in _SEED_DATA}
    if (run.is_classical_only != anchor.is_classical_only or _fixed_config(run) != config
            or model != anchor_model or run.result.get("objective_sense") != "minimize"
            or _graph_policy(run) != expected(_graph_policy(anchor), _GRAPH)
            or run.experiment_metadata.get(_GENERATION) != expected(anchor.experiment_metadata.get(_GENERATION), _GENERATION)):
        raise ValueError(f"{run.run_directory}: differs from anchor beyond {axis.flag}={value}.")


def load_stability_axes(output_root: str | Path, axes=None) -> dict[str, list[dict]]:
    """Load named sweeps with a matched reference and diagnostics for each point."""
    return _load_study(output_root, axes, AXES, BASELINE_ID, CENTER_ID, _point_ids,
                       check_correlation=True, flat_anchors=False)


def _load_study(output_root, names, axes, baseline_id, center_id, point_ids, *,
                check_correlation=False, flat_anchors=True):
    anchors = (baseline_id, center_id) if flat_anchors else ()
    artifact = _artifact_reader(Path(output_root), cache_points=check_correlation, anchors=anchors)
    classic = artifact(baseline_id, required=True)
    center = artifact(center_id, required=True)
    classic_row = _summary(classic)
    if not classic.is_classical_only or not _valid_reference(classic_row):
        raise ValueError(f"{classic.run_directory}: no valid full-problem classical reference.")
    _same_problem(classic, center)
    if center.is_classical_only:
        raise ValueError(f"{center.run_directory}: the reduced reference cannot be classical-only.")
    correlation_rows = _load_correlation(artifact)[1] if check_correlation else None

    def with_reference(row, reference, value, overlap):
        return {**row, "value": value, "domain_overlap_pct": overlap,
                **{f"baseline_{key}": val for key, val in reference.items()}}

    result = {}
    for name in axes if names is None else names:
        axis = axes[name]
        if name == "corr" and correlation_rows is not None:
            result[name] = [with_reference(row, classic_row, row["threshold"],
                                           _domain_overlap(center, artifact(row["run_id"]))) for row in correlation_rows]
            continue
        rows = []
        for value in axis.values:
            reference_id, reduced_id = point_ids(name, value)
            baseline = artifact(reference_id)
            reduced = artifact(reduced_id)
            if baseline is not None and reference_id != baseline_id:
                _check_variant(classic, baseline, axis, value)
            if reduced is not None:
                _check_variant(center, reduced, axis, value)
            if reduced is not None and baseline is not None:
                _same_problem(baseline, reduced)
            reference = _summary(baseline) if baseline is not None else _missing(classic_row, reference_id)
            row = _summary(reduced) if reduced is not None else _missing(classic_row, reduced_id)
            overlap = None if name == "seed" else _domain_overlap(center, reduced)
            rows.append(with_reference(_compare(reference, row), reference, value, overlap))
        result[name] = rows
    return result


def _check_configs_before_write(root, planned, *, point_args=None, sweep_points=SWEEP_POINTS,
                                check_inputs=False, anchors=(BASELINE_ID, CENTER_ID)):
    """Check existing points against the current preset even on a complete replay."""
    from qreduce.experiments.portfolio_mv.__main__ import (
        _build_parser,
        _portfolio_run_kwargs,
    )
    from qreduce.experiments.portfolio_mv.inputs import build_synthetic_portfolio_inputs

    # The loader validates existing correlation points even for other axes.
    checked = {run_id: (threshold, None) for threshold, run_id in sweep_points} | planned
    point_args = point_args or _point_args
    parser = _build_parser()
    for run_id, (threshold, override) in checked.items():
        directory = _point_root(root, run_id, anchors)
        if not (directory / run_id).exists():
            continue
        args = parser.parse_args(["--run-id", run_id, *point_args(threshold, override)])
        kwargs = _portfolio_run_kwargs(args)
        kwargs.pop("model_export_enabled")
        kwargs.pop("model_export_path")
        inputs = build_synthetic_portfolio_inputs(run_id, **kwargs)
        expected = inputs.config.to_dict()
        del expected["run_identity"]
        run = _load(directory, run_id)
        actual = _fixed_config(run)
        if actual != expected:
            differences = sorted(key for key in actual.keys() | expected.keys()
                                 if key not in actual or key not in expected or actual[key] != expected[key])
            raise ValueError(
                f"{directory / run_id}: configuration differs from the current sweep preset "
                f"({', '.join(differences)}). "
                "Use a separate --output-root for a new sweep; existing artifacts were not modified."
            )
        if check_inputs and (run.problem != inputs.problem.to_dict()
                             or _graph_policy(run) != inputs.graph_policy.to_dict()
                             or run.experiment_metadata.get(_GENERATION) != inputs.generation_policy.to_dict()):
            raise ValueError(f"{directory / run_id}: input differs from the current sweep preset. "
                             "Use a separate --output-root; existing artifacts were not modified.")


def _point_args(threshold, override):
    args = _CLASSIC_ARGS if threshold is None else (
        *_REDUCED_ARGS, "--correlation-threshold", str(threshold),
    )
    flags = (*_COMMON_ARGS, *args)
    options = dict(zip(flags[::2], flags[1::2], strict=True))
    if override is not None:
        flag, value = override
        options[flag] = str(value)
    return [part for item in options.items() for part in item]


def _run_missing(root, run_id, threshold=None, *, override=None, point_args=None):
    if (root / run_id).exists():
        return
    point_args = point_args or _point_args
    subprocess.run(
        [sys.executable, "-m", "qreduce.experiments.portfolio_mv", "--run-id", run_id,
         "--output-root", str(root), *point_args(threshold, override)],
        check=True,
    )


def main() -> None:
    """Publish missing runs with the existing portfolio CLI, then validate the artifacts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, default=Path("outputs/portfolio_mv"))
    parser.add_argument("--axis", choices=tuple(AXES), action="append", help="Repeat to select specific axes; default: all.")
    args = parser.parse_args()
    root = args.output_root.resolve()
    names = tuple(dict.fromkeys(args.axis)) if args.axis else tuple(AXES)
    planned = {BASELINE_ID: (None, None), CENTER_ID: (CENTER_THRESHOLD, None)}
    for name in names:
        axis = AXES[name]
        for value in axis.values:
            baseline_id, reduced_id = _point_ids(name, value)
            override = (axis.flag, value)
            planned.setdefault(baseline_id, (None, override))
            planned.setdefault(reduced_id, (CENTER_THRESHOLD, override))
    try:
        _check_configs_before_write(root, planned, anchors=())
    except ValueError as exc:
        parser.error(str(exc))
    anchor_ids = (BASELINE_ID, CENTER_ID)
    for run_id in anchor_ids:
        _run_missing(_point_root(root, run_id, ()), run_id, planned[run_id][0])
    load_stability_axes(root, names)  # Reject incompatible existing artifacts before launching more runs.
    for run_id, (threshold, override) in planned.items():
        if run_id not in anchor_ids:
            _run_missing(_point_root(root, run_id, ()), run_id, threshold, override=override)
    for name, rows in load_stability_axes(root, names).items():
        for row in rows:
            print(f"{name}={row['value']} {row['run_id']}: {row['run_status']}; "
                  f"criteria={'met' if row['meets_criteria'] else 'not met'}")


if __name__ == "__main__":
    main()