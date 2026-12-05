import json
from dataclasses import replace
from pathlib import Path

import pytest

from qreduce.experiments import portfolio_stability as replay
from qreduce.experiments.artifacts import ExperimentRunArtifacts
from qreduce.experiments.portfolio_stability import (
    SWEEPS,
    _command,
    load_correlation_sweep,
)


def _arrange(monkeypatch, tmp_path, name, *, wrong_factor=False, wrong_problem=False, certified=True):
    case = SWEEPS[name]
    counts = {"binary_free": 10, "integer_free": 0, "continuous_free": 11}
    reduced = {"binary_free": 4, "integer_free": 0, "continuous_free": 5}
    root = tmp_path / case.family
    point = root / case.point_directory
    first, second = [run_id for value, run_id in case.points if value != case.center][:2]
    attempts = point / "attempts"
    attempts.mkdir(parents=True)
    (attempts / f"{second}.json").write_text(json.dumps({"status": "timeout", "diagnostic": "watchdog"}))
    (point / first).mkdir()

    def load(path):
        run_id = path.name
        baseline = run_id.endswith("classic")
        threshold = {run: value for value, run in case.points}.get(run_id, 0.8)
        metadata = {k: {} for k in ("generation_policy", "source_dataset", "preprocessing_config", "universe_selection")}
        metadata[case.graph_key] = {case.threshold_key: threshold, "edge_mode": "different" if wrong_factor and run_id == first else "fixed"}
        return ExperimentRunArtifacts(
            run_directory=path,
            manifest={"run_id": run_id, "experiment_id": case.experiment, "run_status": "success",
                      "is_classical_only": baseline},
            config={"run_identity": {"run_id": run_id}, "reduction": {"max_reduction_rounds": 0 if baseline else 1}},
            experiment_metadata=metadata,
            problem={"instance": [1, 3] if wrong_problem and run_id == first else [1, 2]},
            result={"objective_sense": "minimize", "original_variable_counts": counts,
                    "residual_variable_counts": counts if baseline else reduced,
                    "classical_result": {"classical_solver_status": "optimal" if certified else "feasible",
                                         "is_optimal": certified, "gap": 0 if certified else 0.02},
                    "residual_problem_optimality_claim": "certified_optimal" if certified else "unavailable",
                    "postcheck_result": {"postcheck_feasible": run_id != first, "objective_recomputed": 1.0}},
        )

    monkeypatch.setattr("qreduce.experiments.portfolio_stability.load_experiment_run", load)
    return load


@pytest.mark.parametrize("name", ["mv500", "sr250"])
def test_sweep_keeps_infeasible_timed_out_and_missing_points(tmp_path, monkeypatch, name):
    _arrange(monkeypatch, tmp_path, name)
    baseline, rows = load_correlation_sweep(tmp_path, name)

    assert baseline["solver_certified"]
    assert [row["run_status"] for row in rows] == ["success", "timeout", "success", "missing", "missing"]
    failed, timeout, center, *_ = rows
    assert failed["postcheck"] is False and failed["objective_delta"] is None
    assert not failed["meets_criteria"]
    assert timeout["diagnostic"] == "watchdog" and timeout["reduction_pct"] is None
    assert center["reduction_pct"] == pytest.approx(100 * 12 / 21)
    assert center["meets_criteria"]


def test_sweep_rejects_changes_beyond_threshold(tmp_path, monkeypatch):
    _arrange(monkeypatch, tmp_path, "sr250", wrong_factor=True)

    with pytest.raises(ValueError, match="beyond the correlation threshold"):
        load_correlation_sweep(tmp_path, "sr250")


def test_sweep_rejects_a_different_original_problem(tmp_path, monkeypatch):
    _arrange(monkeypatch, tmp_path, "mv500", wrong_problem=True)

    with pytest.raises(ValueError, match="original problem"):
        load_correlation_sweep(tmp_path, "mv500")


def test_baseline_with_gap_is_an_empirical_reference(tmp_path, monkeypatch):
    _arrange(monkeypatch, tmp_path, "mv500", certified=False)

    baseline, rows = load_correlation_sweep(tmp_path, "mv500")

    assert not baseline["solver_certified"]
    assert baseline["gap"] == 0.02
    assert rows[2]["meets_criteria"]


def test_command_modifies_only_sweep_factor_and_artifact_location(tmp_path):
    (tmp_path / "command_line.txt").write_text(
        "'/old path/bin/python' -m qreduce.experiments.portfolio_sr --run-id ptf_250_reduce "
        "--output-root '' --sector-min 'Health Care=0.02' --correlation-threshold 0.53"
    )
    output = Path("outputs/other root")

    command = _command(tmp_path, SWEEPS["sr250"], output, "new_run", 0.54)

    assert command[1:] == ["-m", "qreduce.experiments.portfolio_sr", "--run-id", "new_run",
                           "--output-root", str(output), "--sector-min", "Health Care=0.02",
                           "--correlation-threshold", "0.54"]


@pytest.mark.parametrize("name", ["mv500", "sr250"])
def test_replay_checks_current_config_against_anchor_before_launch(tmp_path, monkeypatch, capsys, name):
    load = _arrange(monkeypatch, tmp_path, name)
    case = SWEEPS[name]
    root = tmp_path / case.family
    center = root / case.center_id
    center.mkdir()
    (center / "command_line.txt").write_text(
        f"python -m qreduce.experiments.{case.family} --run-id {case.center_id} --asset-count 8 "
        "--max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing --mis-num-reads 32"
    )
    output = root / case.point_directory
    command = _command(center, case, output, "new_run", case.center)
    anchor = replace(load(center), config=replay._resolve_replay_config(command).to_dict())
    replay._check_replay_config(command, anchor)

    legacy = {**anchor.config, "mis_execution": {**anchor.config["mis_execution"], "requested_solution_count": 1}}
    monkeypatch.setattr(replay, "_load", lambda *_: replace(anchor, config=legacy))
    monkeypatch.setattr(replay, "load_correlation_sweep", lambda *_: (None, []))
    monkeypatch.setattr(replay, "_run_point", lambda *_: pytest.fail("must not launch a point"))
    monkeypatch.setattr("sys.argv", ["portfolio_stability", name, "--outputs", str(tmp_path)])
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    with pytest.raises(SystemExit) as exc:
        replay.main()
    assert exc.value.code == 2
    assert "incompatible replay configuration (mis_execution)" in capsys.readouterr().err
    assert before == {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}