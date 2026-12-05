"""Replay selected correlation sweeps and compare validated portfolio artifacts."""

import argparse
import json
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from qreduce.experiments.artifacts import load_experiment_run
from qreduce.experiments.configuration import validate_experiment_config
from qreduce.experiments.portfolio_mv import stability as mv


@dataclass(frozen=True)
class CorrelationSweep:
    """Define a fixed one-factor study, not a search for configurations."""

    family: str
    experiment: str
    size: int
    center: float
    label: str
    graph_key: str
    threshold_key: str
    points: tuple[tuple[float, str], ...]
    point_directory: str = ""

    @property
    def center_id(self) -> str:
        """Return the input reduction run ID."""
        return f"ptf_{self.size}_reduce"


def _points(size, values, center, prefix):
    return tuple((v, f"ptf_{size}_reduce" if v == center else f"{prefix}{v * 100:03.0f}") for v in values)


SWEEPS = {
    "mv500": CorrelationSweep("portfolio_mv", "synthetic-portfolio", 500, 0.90,
                              "Soglia di correlazione assoluta", "portfolio_graph_policy", "correlation_absolute_threshold",
                              _points(500, (0.88, 0.89, 0.90, 0.91, 0.92), 0.90, "005_ptf_500_corr_"), "stability_500"),
    "mv250": CorrelationSweep("portfolio_mv", "synthetic-portfolio", 250, 0.88,
                              "Soglia di correlazione assoluta", "portfolio_graph_policy", "correlation_absolute_threshold",
                              mv.SWEEP_POINTS),
    "sr250": CorrelationSweep("portfolio_sr", "sharpe_portfolio", 250, 0.53,
                              "Soglia di correlazione con segno", "graph_policy", "correlation_threshold",
                              _points(250, (0.51, 0.52, 0.53, 0.54, 0.55), 0.53, "005_ptf_250_sr_corr_"), "stability_250"),
}


def _load(path, case):
    run = load_experiment_run(path)
    if run.manifest["run_id"] != path.name or run.manifest["experiment_id"] != case.experiment:
        raise ValueError(f"{path}: unexpected run ID or experiment.")
    return run


def _check_problem(baseline, run, case):
    base_metadata = baseline.experiment_metadata
    keys = ("generation_policy",) if case.family == "portfolio_mv" else (
        "source_dataset", "preprocessing_config", "universe_selection",
    )
    if (run.problem != baseline.problem or run.result.get("objective_sense") != "minimize"
            or baseline.result.get("objective_sense") != "minimize"
            or any(k not in base_metadata or run.experiment_metadata.get(k) != base_metadata[k] for k in keys)):
        raise ValueError(f"{run.run_directory}: original problem, provenance or objective sense differs from baseline.")


def _check_point(baseline, center, run, case, threshold):
    _check_problem(baseline, run, case)
    expected_metadata = dict(center.experiment_metadata)
    graph = expected_metadata.get(case.graph_key, {})
    if graph.get(case.threshold_key) != case.center:
        raise ValueError(f"{center.run_directory}: unexpected center threshold.")
    expected_metadata[case.graph_key] = {**graph, case.threshold_key: threshold}
    if (run.experiment_metadata != expected_metadata or run.is_classical_only
            or mv._fixed_config(run) != mv._fixed_config(center)):
        raise ValueError(f"{run.run_directory}: settings differ from center beyond the correlation threshold.")


def _attempt_path(directory, run_id):
    return directory / "attempts" / f"{run_id}.json"


def load_correlation_sweep(outputs: str | Path, name: str) -> tuple[dict, list[dict]]:
    """Compare a sweep to its original baseline, keeping failed and missing points."""
    case = SWEEPS[name]
    root = Path(outputs) / case.family
    baseline = _load(root / f"ptf_{case.size}_classic", case)
    center = _load(root / case.center_id, case)
    directory = root / case.point_directory
    reference = mv._summary(baseline)
    if not baseline.is_classical_only or not mv._valid_reference(reference):
        raise ValueError(f"{baseline.run_directory}: no valid full-problem classical reference.")
    reference["solver_certified"] = (baseline.result["classical_result"].get("is_optimal") is True
                                     and baseline.result.get("residual_problem_optimality_claim") == "certified_optimal")
    rows = []
    for threshold, run_id in case.points:
        path = directory / run_id
        if run_id == case.center_id or path.exists():
            run = center if run_id == case.center_id else _load(path, case)
            _check_point(baseline, center, run, case, threshold)
            row = mv._summary(run)
            if row["solver_status"] in {"not_run", "failed", "unavailable"}:
                row.update(residual_counts=None, residual_total=None)
        else:
            row = mv._missing(reference, run_id)
            attempt = _attempt_path(directory, run_id)
            if attempt.is_file():
                outcome = json.loads(attempt.read_text())
                row.update(run_status=outcome["status"], diagnostic=outcome["diagnostic"])
        rows.append(mv._compare(reference, {**row, "threshold": threshold}))
    return reference, rows


def _replace_option(args, flag, value):
    if flag in args:
        args[args.index(flag) + 1] = str(value)
    else:
        args.extend([flag, str(value)])


def _command(center, case, output, run_id, threshold):
    return _replay_command(center, case.family, output, run_id, "--correlation-threshold", threshold)


def _replay_command(source, family, output, run_id, flag, value):
    args = shlex.split((source / "command_line.txt").read_text())[1:]
    module = f"qreduce.experiments.{family}"
    if args[:2] != ["-m", module]:
        raise ValueError(f"{source}: expected a recorded {module} command.")
    for option, setting in (("--run-id", run_id), ("--output-root", output), (flag, value)):
        _replace_option(args, option, setting)
    return [sys.executable, *args]


def _resolve_replay_config(command):
    """Resolve the same configuration as the portfolio CLIs without running a solver."""
    if command[2] == "qreduce.experiments.portfolio_mv":
        from qreduce.experiments.portfolio_mv import __main__ as cli
        from qreduce.experiments.portfolio_mv.execution import (
            configure_portfolio_inputs,
        )
        from qreduce.experiments.portfolio_mv.inputs import (
            build_synthetic_portfolio_inputs,
        )

        parser = cli._build_parser()
        args = parser.parse_args(command[3:])
        cli._validate_args(parser, args)
        if args.mis_solver_id == "aws_braket_hybrid":
            raise ValueError("AWS Braket requires its dedicated subcommand.")
        kwargs = cli._portfolio_run_kwargs(args)
        export = kwargs.pop("model_export_enabled")
        path = kwargs.pop("model_export_path")
        inputs = build_synthetic_portfolio_inputs(args.run_id, **kwargs)
        return configure_portfolio_inputs(inputs, kwargs["reduction_policy"], export, path)[0]

    if command[2] != "qreduce.experiments.portfolio_sr":
        raise ValueError(f"Unsupported sweep module: {command[2]}.")
    from qreduce.experiments.portfolio_sr import __main__ as cli

    parser = cli._build_parser()
    args = parser.parse_args(command[3:])
    cli._validate_args(parser, args)
    return cli._resolved_config_from_args(args)


def _check_replay_config(command, anchor, *, reduction_override=None):
    """Fail before publishing if the current CLI would change the anchor configuration."""
    try:
        config = _resolve_replay_config(command)
        validation = validate_experiment_config(config)
        if not validation.is_valid:
            raise ValueError("; ".join(issue.message for issue in validation.issues))
    except (ValueError, SystemExit) as exc:
        if isinstance(exc, SystemExit) and exc.code != 2:
            raise
        raise ValueError(f"{anchor.run_directory}: incompatible replay command. "
                         "Use a sweep with anchors generated by the current CLI.") from exc

    expected = mv._fixed_config(anchor)
    if reduction_override is not None:
        field, value = reduction_override
        expected["reduction"] = {**expected["reduction"], field: value}
    actual = config.to_dict()
    del actual["run_identity"]
    if actual != expected:
        differences = sorted(key for key in actual.keys() | expected.keys()
                             if key not in actual or key not in expected or actual[key] != expected[key])
        raise ValueError(f"{anchor.run_directory}: incompatible replay configuration "
                         f"({', '.join(differences)}). Use a sweep with anchors generated by the current CLI.")


def _run_point(output, run_id, command, timeout):
    attempt = _attempt_path(output, run_id)
    try:
        completed = subprocess.run(command, timeout=timeout, check=False)
        status, diagnostic = "no_artifact", f"CLI exit {completed.returncode}; no published artifact."
    except subprocess.TimeoutExpired:
        status, diagnostic = "timeout", f"External watchdog: {timeout} s; no published artifact."
    if not (output / run_id).exists():
        attempt.parent.mkdir(parents=True, exist_ok=True)
        attempt.write_text(json.dumps({"status": status, "diagnostic": diagnostic}, indent=2) + "\n")
    else:
        attempt.unlink(missing_ok=True)


def main() -> None:
    """Replay missing non-central points and audit the published artifacts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=tuple(SWEEPS))
    parser.add_argument("--outputs", type=Path, default=Path("outputs"))
    parser.add_argument("--timeout", type=int, default=150, help="External wall-clock limit per new point, in seconds.")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    case = SWEEPS[args.case]
    root = args.outputs.resolve() / case.family
    output = root / case.point_directory
    load_correlation_sweep(args.outputs, args.case)
    pending = [(threshold, run_id) for threshold, run_id in case.points
               if run_id != case.center_id and not (output / run_id).exists()]
    commands = []
    if pending:
        center = _load(root / case.center_id, case)
        try:
            for threshold, run_id in pending:
                command = _command(center.run_directory, case, output, run_id, threshold)
                _check_replay_config(command, center)
                commands.append((run_id, command))
        except ValueError as exc:
            parser.error(str(exc))
    for run_id, command in commands:
        _run_point(output, run_id, command, args.timeout)
    _, rows = load_correlation_sweep(args.outputs, args.case)
    for row in rows:
        print(f"{row['threshold']:.2f} {row['run_id']}: {row['run_status']}; criteria={row['meets_criteria']}")


if __name__ == "__main__":
    main()