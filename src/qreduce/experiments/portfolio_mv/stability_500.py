"""Regenerate and compare one-factor stability sweeps for the 500-asset portfolio."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from qreduce.experiments.portfolio_mv import stability as mv

STUDY_ID = "ptf_500_daily_graph_stability"
BASELINE_ID = "ptf_500_daily_classic"
CENTER_ID = "ptf_500_daily_graph_reduce"
CENTER_THRESHOLD = mv.CENTER_THRESHOLD
TUNING_AXES = mv.TUNING_AXES
AXES = {name: replace(axis, anchor_id=CENTER_ID) for name, axis in mv.AXES.items()}
AXES["cap"] = replace(AXES["cap"], center=250, values=(150, 180, 200, 220, 250))


def _point_ids(name, value):
    return mv._study_point_ids(AXES, STUDY_ID, BASELINE_ID, name, value)


def _point_args(threshold, override):
    flags = mv._point_args(threshold, override)
    options = dict(zip(flags[::2], flags[1::2], strict=True))
    options.update({"--asset-count": "500", "--observation-count": "5000", "--risk-aversion": "1.0",
                    "--lower-bound": "0.01", "--upper-bound": "0.25", "--min-selected-assets": "50",
                    "--max-end-to-end-runtime-seconds": "360"})
    del options["--max-selected-assets"]
    options["--classical-time-limit-seconds"] = "300" if threshold is None else "120"
    if threshold is not None and (override is None or override[0] != AXES["cap"].flag):
        options[AXES["cap"].flag] = str(AXES["cap"].center)
    return [part for item in options.items() for part in item]


def _plan(names):
    planned = {BASELINE_ID: (None, None), CENTER_ID: (CENTER_THRESHOLD, None)}
    for name in names:
        axis = AXES[name]
        for value in axis.values:
            baseline_id, reduced_id = _point_ids(name, value)
            override = (axis.flag, value)
            planned.setdefault(baseline_id, (None, override))
            planned.setdefault(reduced_id, (CENTER_THRESHOLD, override))
    return planned


def load_stability_axes(output_root: str | Path, axes=None) -> dict[str, list[dict]]:
    """Load named sweeps against the common center and seed-matched baselines."""
    return mv._load_study(output_root, axes, AXES, BASELINE_ID, CENTER_ID, _point_ids)


def main() -> None:
    """Run missing points from the fixed preset, then validate the artifacts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, default=Path("outputs/portfolio_mv"))
    parser.add_argument("--axis", choices=tuple(AXES), action="append", help="Repeat to select specific axes; default: all.")
    parser.add_argument("--jobs", type=int, default=1, help="Maximum number of independent local runs in parallel.")
    args = parser.parse_args()
    if args.jobs <= 0:
        parser.error("--jobs must be positive")
    root = args.output_root.resolve()
    names = tuple(dict.fromkeys(args.axis)) if args.axis else tuple(AXES)
    planned = _plan(names)
    anchors = (BASELINE_ID, CENTER_ID)
    try:
        mv._check_configs_before_write(root, planned, point_args=_point_args, sweep_points=(), check_inputs=True, anchors=anchors)
    except ValueError as exc:
        parser.error(str(exc))

    def run(run_id):
        threshold, override = planned[run_id]
        mv._run_missing(mv._point_root(root, run_id, anchors), run_id, threshold, override=override, point_args=_point_args)

    with ThreadPoolExecutor(max_workers=args.jobs) as executor:
        list(executor.map(run, anchors))
        load_stability_axes(root, names)
        list(executor.map(run, (run_id for run_id in planned if run_id not in anchors)))
    for name, rows in load_stability_axes(root, names).items():
        for row in rows:
            print(f"{name}={row['value']} {row['run_id']}: {row['run_status']}; "
                  f"baseline={row['baseline_run_status']}; criteria={'met' if row['meets_criteria'] else 'not met'}")


if __name__ == "__main__":
    main()