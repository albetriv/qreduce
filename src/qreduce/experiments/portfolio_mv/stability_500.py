"""Run and load one-factor stability sweeps anchored to the saved MV 500 pair."""

import argparse
import json
from dataclasses import replace
from pathlib import Path

from qreduce.experiments import portfolio_stability as replay
from qreduce.experiments.portfolio_mv import stability as mv

CASE = replay.SWEEPS["mv500"]
BASELINE_ID = "ptf_500_classic"
SCIP_LIMIT_SECONDS = 90
AXES = {
    "corr": replace(mv.AXES["corr"], center=CASE.center, anchor_id=CASE.center_id,
                    values=tuple(value for value, _ in CASE.points)),
    "cap": replace(mv.AXES["cap"], center=500, anchor_id=CASE.center_id, values=(100, 125, 150, 175, 500)),
    "seed": replace(mv.AXES["seed"], anchor_id=CASE.center_id),
}


def _point_ids(name, value):
    axis = AXES[name]
    if name == "corr":
        return BASELINE_ID, dict(CASE.points)[value]
    if value == axis.center:
        return BASELINE_ID, CASE.center_id
    run_id = f"ptf_500_{name}_{value}"
    return (f"{run_id}_classic" if axis.changes_problem else BASELINE_ID), run_id


def _summary(run, directory, run_id, template):
    if run is not None:
        row = mv._summary(run)
        if row["solver_status"] in {"not_run", "failed", "unavailable"}:
            row.update(residual_counts=None, residual_total=None)
        return row
    row = mv._missing(template, run_id)
    attempt = replay._attempt_path(directory, run_id)
    if attempt.is_file():
        outcome = json.loads(attempt.read_text())
        row.update(run_status=outcome["status"], diagnostic=outcome["diagnostic"])
    return row


def _bounded_anchor(run):
    settings = run.config["classical_solve"]
    return replace(run, config={**run.config, "classical_solve": {**settings, "time_limit_seconds": SCIP_LIMIT_SECONDS}})


def load_stability_axes(output_root: str | Path, axes=None) -> dict[str, list[dict]]:
    """Load stable settings, matching each point to the baseline for its own data."""
    root = Path(output_root)
    directory = root / CASE.point_directory
    classic = mv._load(root, BASELINE_ID)
    center = mv._load(root, CASE.center_id)
    classic_row = mv._summary(classic)
    if not classic.is_classical_only or not mv._valid_reference(classic_row):
        raise ValueError(f"{classic.run_directory}: no valid full-problem classical reference.")
    for name in ("cap", "seed"):
        mv._check_variant(center, center, AXES[name], AXES[name].center)
    replay._check_point(classic, center, center, CASE, CASE.center)

    def artifact(run_id, anchor):
        if run_id == anchor.manifest["run_id"]:
            return anchor
        return mv._load(directory, run_id) if (directory / run_id).exists() else None

    result = {}
    for name in AXES if axes is None else axes:
        axis = AXES[name]
        rows = []
        for value in axis.values:
            baseline_id, reduced_id = _point_ids(name, value)
            baseline = artifact(baseline_id, classic)
            reduced = artifact(reduced_id, center)
            if baseline is not None and baseline is not classic:
                mv._check_variant(_bounded_anchor(classic), baseline, axis, value)
            if reduced is not None:
                if name == "corr":
                    replay._check_point(classic, center, reduced, CASE, value)
                elif reduced is not center:
                    mv._check_variant(_bounded_anchor(center), reduced, axis, value)
                if baseline is not None:
                    mv._same_problem(baseline, reduced)
            reference = _summary(baseline, directory, baseline_id, classic_row)
            row = _summary(reduced, directory, reduced_id, classic_row)
            rows.append({**mv._compare(reference, row), "value": value,
                         "domain_overlap_pct": None if axis.changes_problem else mv._domain_overlap(center, reduced),
                         **{f"baseline_{key}": val for key, val in reference.items()}})
        result[name] = rows
    return result


def main() -> None:
    """Replay missing points using the original baseline and reduction commands."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, default=Path("outputs/portfolio_mv"))
    parser.add_argument("--axis", choices=tuple(AXES), action="append", help="Repeat to select specific axes; default: all.")
    parser.add_argument("--timeout", type=int, help="Override the external wall-clock limit per point (150 s for corr, 240 s otherwise).")
    args = parser.parse_args()
    if args.timeout is not None and args.timeout <= 0:
        parser.error("--timeout must be positive")
    root = args.output_root.resolve()
    directory = root / CASE.point_directory
    names = tuple(dict.fromkeys(args.axis)) if args.axis else tuple(AXES)
    load_stability_axes(root, names)
    commands = {}
    anchors = {}
    for name in names:
        axis = AXES[name]
        timeout = args.timeout or (150 if name == "corr" else 240)
        for value in axis.values:
            baseline_id, reduced_id = _point_ids(name, value)
            for source_id, run_id in ((BASELINE_ID, baseline_id), (CASE.center_id, reduced_id)):
                if run_id == source_id or run_id in commands or (directory / run_id).exists():
                    continue
                try:
                    if source_id not in anchors:
                        anchors[source_id] = mv._load(root, source_id)
                    anchor = anchors[source_id]
                    command = replay._replay_command(anchor.run_directory, CASE.family, directory, run_id, axis.flag, value)
                    if name != "corr":
                        replay._replace_option(command, "--classical-time-limit-seconds", SCIP_LIMIT_SECONDS)
                        anchor = _bounded_anchor(anchor)
                    override = (axis.field, value) if axis.section == "reduction" and not anchor.is_classical_only else None
                    replay._check_replay_config(command, anchor, reduction_override=override)
                except ValueError as exc:
                    parser.error(str(exc))
                commands[run_id] = (command, timeout)
    for run_id, (command, timeout) in commands.items():
        replay._run_point(directory, run_id, command, timeout)
    for name, rows in load_stability_axes(root, names).items():
        for row in rows:
            print(f"{name}={row['value']} {row['run_id']}: {row['run_status']}; "
                  f"baseline={row['baseline_run_status']}; criteria={row['meets_criteria']}")


if __name__ == "__main__":
    main()