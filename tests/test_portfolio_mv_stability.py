import json
import sys

import pytest

from qreduce.artifacts.metadata import sha256_hex
from qreduce.experiments.artifacts import ExperimentArtifactError
from qreduce.experiments.portfolio_mv import stability
from qreduce.notebooks.portfolio_mv_stability import plot_axis, plot_stability


def _publish(root, run_id, threshold, *, objective=-1.0, residual=4, status="success",
             feasible=True, risk=2.5, cap=125, continuous=True, seed=42, data=1, retained=None,
             config=None):
    baseline = run_id.endswith("_classic")
    counts = {"binary_free": 10, "integer_free": 0, "continuous_free": 10}
    residual_counts = {"binary_free": residual, "integer_free": 0, "continuous_free": residual}
    if not continuous:
        del residual_counts["continuous_free"]
    files = {
        "problem.json": {"risk_aversion": risk, "expected_returns": [data]},
        "config_used.json": config if config is not None else {
            "run_identity": {"run_id": run_id},
            "reduction": {"max_reduction_rounds": 0 if baseline else 1, "candidate_domain_max_items": cap},
        },
        "experiment_metadata.json": {
            "generation_policy": {"random_seed": seed},
            "portfolio_graph_policy": {"correlation_absolute_threshold": threshold},
        },
        "run_result.json": {
            "objective_sense": "minimize",
            "original_variable_counts": counts,
            "residual_variable_counts": residual_counts,
            "final_retained_item_ids": retained,
            "classical_result": {
                "objective_value": 999,  # Never prefer the solver's objective to postcheck.
                "gap": 0.02 if status == "partial_success" else 0,
            },
            "postcheck_result": {"postcheck_feasible": feasible, "objective_recomputed": objective},
        },
    }
    files["run_manifest.json"] = {
        "artifact_schema_version": "1.1", "experiment_id": "synthetic-portfolio",
        "run_id": run_id, "created_at": "2026-12-01T00:00:00Z", "run_status": status,
        "is_classical_only": baseline,
        "round_count": 0, "files": {name: sha256_hex(data) for name, data in files.items()},
    }
    directory = root / run_id
    directory.mkdir(exist_ok=True)
    for name, contents in files.items():
        (directory / name).write_text(json.dumps(contents), encoding="utf-8")


def test_runner_rejects_incompatible_anchor_without_writing(tmp_path, monkeypatch, capsys):
    from qreduce.experiments.portfolio_mv.__main__ import (
        _build_parser,
        _portfolio_run_kwargs,
    )
    from qreduce.experiments.portfolio_mv.inputs import build_synthetic_portfolio_inputs

    args = _build_parser().parse_args(["--run-id", stability.CENTER_ID, *stability._point_args(0.88, None)])
    assert (args.mis_num_reads, args.mis_num_sweeps) == (1000, 1000)
    kwargs = _portfolio_run_kwargs(args)
    kwargs.pop("model_export_enabled")
    kwargs.pop("model_export_path")
    config = build_synthetic_portfolio_inputs(stability.CENTER_ID, **kwargs).config.to_dict()
    _publish(tmp_path, stability.CENTER_ID, 0.88, config=config)
    stability._check_configs_before_write(tmp_path, {
        stability.CENTER_ID: (0.88, None), stability.BASELINE_ID: (None, None),
    })
    config["mis_execution"]["provider_parameters"]["num_reads"] = 1
    _publish(tmp_path, stability.CENTER_ID, 0.88, config=config)
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    monkeypatch.setattr(sys, "argv", ["stability", "--output-root", str(tmp_path), "--axis", "corr"])
    monkeypatch.setattr(stability.subprocess, "run", lambda *a, **kw: pytest.fail("must not launch a run"))

    with pytest.raises(SystemExit) as exc:
        stability.main()
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert stability.CENTER_ID in error and "mis_execution" in error and "separate --output-root" in error
    assert list(tmp_path.iterdir()) == [tmp_path / stability.CENTER_ID]
    assert {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()} == before


def test_sweep_uses_postcheck_counts_and_an_empirical_reference(tmp_path):
    _publish(tmp_path, stability.BASELINE_ID, 0.9, residual=10, status="partial_success")
    _publish(tmp_path, stability.CENTER_ID, 0.88, objective=-0.995)
    _publish(tmp_path, stability.SWEEP_POINTS[0][1], 0.84, objective=-0.7, residual=2)
    _publish(tmp_path, stability.SWEEP_POINTS[1][1], 0.86, feasible=False, status="failed")
    baseline, rows = stability.load_stability_results(tmp_path)
    assert baseline["gap"] == 0.02
    assert baseline["original_total"] == baseline["residual_total"] == 20
    bad_quality, infeasible, good, missing, _ = rows
    assert bad_quality["objective_delta_pct"] == pytest.approx(30)
    assert not bad_quality["meets_criteria"]
    assert infeasible["reduction_pct"] == 60 and infeasible["objective_delta"] is None
    assert good["objective_delta_pct"] == pytest.approx(0.5)
    assert good["meets_criteria"]
    assert missing["run_status"] == "missing" and missing["reduction_pct"] is None


@pytest.mark.parametrize("objective, expected", [(5e-9, True), (2e-8, False)])
def test_near_zero_reference_uses_absolute_tolerance(tmp_path, objective, expected):
    _publish(tmp_path, stability.BASELINE_ID, 0.9, objective=0, residual=10)
    _publish(tmp_path, stability.CENTER_ID, 0.88, objective=objective)
    _, rows = stability.load_stability_results(tmp_path)
    assert rows[2]["objective_delta_pct"] is None
    assert rows[2]["objective_delta"] == objective
    assert rows[2]["meets_criteria"] is expected


def test_incomplete_count_does_not_invent_zero(tmp_path):
    _publish(tmp_path, stability.BASELINE_ID, 0.9, residual=10)
    _publish(tmp_path, stability.CENTER_ID, 0.88, continuous=False)
    _, rows = stability.load_stability_results(tmp_path)
    assert rows[2]["residual_total"] is None
    assert rows[2]["reduction_pct"] is None
    assert not rows[2]["meets_criteria"]


@pytest.mark.parametrize("change, message", [
    ({"risk": 3}, "original problem"),
    ({"cap": 120}, "reduction configuration"),
    ({"threshold": 0.82}, "graph policy"),
])
def test_rejects_noncomparable_points(tmp_path, change, message):
    _publish(tmp_path, stability.BASELINE_ID, 0.9, residual=10)
    _publish(tmp_path, stability.CENTER_ID, 0.88)
    _publish(tmp_path, stability.SWEEP_POINTS[0][1], **{"threshold": 0.84, **change})
    with pytest.raises(ValueError, match=message):
        stability.load_stability_results(tmp_path)


def test_rejects_tampered_artifacts(tmp_path):
    _publish(tmp_path, stability.BASELINE_ID, 0.9, residual=10)
    _publish(tmp_path, stability.CENTER_ID, 0.88)
    (tmp_path / stability.CENTER_ID / "problem.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ExperimentArtifactError, match="hash mismatch"):
        stability.load_stability_results(tmp_path)


def test_runner_reuses_published_runs_and_changes_only_threshold(tmp_path, monkeypatch):
    (tmp_path / stability.CENTER_ID).mkdir()
    commands = []

    def record_command(command, *, check):
        assert check is True
        commands.append(command)

    monkeypatch.setattr(stability.subprocess, "run", record_command)
    stability._run_missing(tmp_path, stability.CENTER_ID, 0.88)
    assert not commands
    stability._run_missing(tmp_path, "first", 0.84)
    stability._run_missing(tmp_path, "second", 0.86)
    first, second = commands
    assert first[6:-1] == second[6:-1]
    assert first[-2:] == ["--correlation-threshold", "0.84"]
    assert second[-2:] == ["--correlation-threshold", "0.86"]


def test_cap_axis_reuses_endpoint_and_original_baseline(tmp_path):
    _publish(tmp_path, stability.BASELINE_ID, 0.9, residual=10)
    _publish(tmp_path, stability.CENTER_ID, 0.88)
    anchor = stability.SWEEP_POINTS[3][1]
    _publish(tmp_path, anchor, 0.90, retained=["a", "b"])
    _, point = stability._point_ids("cap", 75)
    _publish(tmp_path, point, 0.90, cap=75, retained=["a"])
    rows = stability.load_stability_axes(tmp_path, ["cap"])["cap"]
    assert rows[0]["baseline_run_id"] == stability.BASELINE_ID
    assert rows[2]["run_id"] == anchor
    assert rows[0]["domain_overlap_pct"] == 50
    assert rows[0]["meets_criteria"]
    _publish(tmp_path, point, 0.88, cap=75)
    with pytest.raises(ValueError, match="differs from anchor"):
        stability.load_stability_axes(tmp_path, ["cap"])


def test_risk_axis_uses_matched_reference_and_preserves_failed_baseline(tmp_path):
    _publish(tmp_path, stability.BASELINE_ID, 0.9, residual=10)
    _publish(tmp_path, stability.CENTER_ID, 0.88)
    baseline, reduced = stability._point_ids("risk", 1.5)
    _publish(tmp_path, reduced, 0.88, risk=1.5, objective=-1.99)
    row = stability.load_stability_axes(tmp_path, ["risk"])["risk"][0]
    assert row["baseline_run_status"] == "missing"
    assert row["reduction_pct"] == 60 and row["objective_delta"] is None
    _publish(tmp_path, baseline, 0.9, risk=1.5, residual=10, objective=-2, feasible=False)
    row = stability.load_stability_axes(tmp_path, ["risk"])["risk"][0]
    assert row["baseline_postcheck"] is False and row["objective_delta"] is None
    _publish(tmp_path, baseline, 0.9, risk=1.5, residual=10, objective=-2)
    row = stability.load_stability_axes(tmp_path, ["risk"])["risk"][0]
    assert row["objective_delta_pct"] == pytest.approx(0.5)
    assert row["meets_criteria"]


def test_seed_axis_requires_identical_generated_data_in_pair(tmp_path):
    _publish(tmp_path, stability.BASELINE_ID, 0.9, residual=10)
    _publish(tmp_path, stability.CENTER_ID, 0.88)
    baseline, reduced = stability._point_ids("seed", 40)
    _publish(tmp_path, baseline, 0.9, residual=10, seed=40, data=5)
    _publish(tmp_path, reduced, 0.88, seed=40, data=5)
    assert stability.load_stability_axes(tmp_path, ["seed"])["seed"][0]["meets_criteria"]
    _publish(tmp_path, reduced, 0.88, seed=40, data=6)
    with pytest.raises(ValueError, match="original problem"):
        stability.load_stability_axes(tmp_path, ["seed"])


def test_plot_axis_uses_separate_panels_for_absolute_and_relative_values(tmp_path):
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    _publish(tmp_path, stability.BASELINE_ID, 0.9, residual=10)
    _publish(tmp_path, stability.CENTER_ID, 0.88, objective=-0.99)
    baseline, reduced = stability._point_ids("risk", 1.5)
    _publish(tmp_path, baseline, 0.9, risk=1.5, residual=10, objective=0)
    _publish(tmp_path, reduced, 0.88, risk=1.5, objective=5e-9)
    rows = stability.load_stability_axes(tmp_path, ["risk"])["risk"]
    figure, (_, _, relative_ax, absolute_ax) = plot_axis("risk", rows)
    try:
        assert relative_ax.get_ylabel().endswith("(%)")
        assert relative_ax.collections[0].get_offsets().tolist()[0] == pytest.approx([2.5, 1])
        assert absolute_ax.collections[0].get_offsets().tolist() == [[1.5, 5e-9]]
    finally:
        plt.close(figure)


def test_plot_keeps_missing_points_off_the_numeric_y_axis(tmp_path):
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    _publish(tmp_path, stability.BASELINE_ID, 0.9, objective=0, residual=10)
    _publish(tmp_path, stability.CENTER_ID, 0.88, objective=5e-9)
    baseline, rows = stability.load_stability_results(tmp_path)
    figure, (_, objective_ax) = plot_stability(baseline, rows)
    try:
        assert objective_ax.get_ylabel() == "Scostamento da baseline"
        measured, unavailable = objective_ax.collections
        assert measured.get_offsets().tolist() == [[0.88, 5e-9]]
        assert unavailable.get_offset_transform() == objective_ax.get_xaxis_transform()
        assert unavailable.get_offsets()[:, 0].tolist() == [0.84, 0.86, 0.9, 0.92]
    finally:
        plt.close(figure)