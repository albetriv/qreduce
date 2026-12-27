import json
import sys

import pytest

from qreduce.artifacts.metadata import sha256_hex
from qreduce.experiments.artifacts import ExperimentArtifactError
from qreduce.experiments.portfolio_mv import stability
from qreduce.experiments.portfolio_mv.generator import default_generation_policy
from qreduce.notebooks.portfolio_mv_stability import (
    _solver_optimum_label,
    plot_axis,
    plot_stability,
)


@pytest.mark.parametrize(("status", "label"), [
    ("optimal", "Sì"),
    ("feasible", "No"),
    ("time_limit_with_feasible_incumbent", "No"),
    ("not_run", "—"),
    ("unavailable", "—"),
    (None, "—"),
])
def test_solver_optimum_label(status, label):
    assert _solver_optimum_label(status) == label


def _publish(root, run_id, threshold, *, objective=-1.0, residual=4, status="success",
             feasible=True, risk=2.5, cap=125, continuous=True, seed=42, data=1, retained=None,
             config=None, historical=False):
    baseline = run_id == stability.BASELINE_ID or run_id.startswith("ptf_250_daily_graph_stability_classic_seed_")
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
            "generation_policy": ({"random_seed": seed, "policy_version": "1"} if historical
                                  else default_generation_policy(250, random_seed=seed).to_dict()),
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


def test_study_reads_nested_points_and_legacy_flat_references(tmp_path):
    _publish(tmp_path, stability.BASELINE_ID, 0.9, residual=10)
    _publish(tmp_path, stability.CENTER_ID, stability.CENTER_THRESHOLD)
    points = tmp_path / stability.POINTS_DIRECTORY
    points.mkdir()
    threshold, run_id = stability.SWEEP_POINTS[0]
    _publish(points, run_id, threshold)
    _, rows = stability.load_stability_results(tmp_path)
    assert rows[0]["run_id"] == run_id
    assert rows[0]["run_status"] == "success"
    assert stability._point_root(tmp_path, "new-point", (stability.BASELINE_ID, stability.CENTER_ID)) == points


def test_runner_publishes_all_points_including_references_under_stability(tmp_path, monkeypatch):
    def publish(root, run_id, threshold=None, *, override=None):
        assert root == tmp_path / stability.POINTS_DIRECTORY
        root.mkdir(exist_ok=True)
        is_baseline = threshold is None
        effective_threshold = 0.9 if is_baseline else threshold
        if override is not None:
            assert override[0] == "--correlation-threshold"
            effective_threshold = override[1]
        _publish(root, run_id, effective_threshold, residual=10 if is_baseline else 4)

    monkeypatch.setattr(sys, "argv", ["stability", "--output-root", str(tmp_path), "--axis", "corr"])
    monkeypatch.setattr(stability, "_run_missing", publish)
    stability.main()

    classic, rows = stability.load_stability_results(tmp_path)
    assert classic["postcheck"] is True
    assert len(rows) == 5
    assert all(row["run_status"] == "success" for row in rows)
    assert list(tmp_path.iterdir()) == [tmp_path / stability.POINTS_DIRECTORY]


def test_study_rejects_historical_artifacts_even_under_current_ids(tmp_path):
    _publish(tmp_path, stability.BASELINE_ID, 0.9, historical=True)
    _publish(tmp_path, stability.CENTER_ID, stability.CENTER_THRESHOLD, historical=True)
    with pytest.raises(ValueError, match="non è riproducibile con il generatore sintetico giornaliero"):
        stability.load_stability_axes(tmp_path)


def test_runner_rejects_incompatible_anchor_without_writing(tmp_path, monkeypatch, capsys):
    from qreduce.experiments.cli import parse_args
    from qreduce.experiments.portfolio_mv._cli import _portfolio_run_kwargs
    from qreduce.experiments.portfolio_mv.inputs import build_synthetic_portfolio_inputs

    args = parse_args("portfolio_mv", ["--run-id", stability.CENTER_ID, *stability._point_args(0.65, None)])
    assert "--data-generator-version" not in stability._point_args(None, None)
    assert (args.mis_num_reads, args.mis_num_sweeps) == (1000, 1000)
    kwargs = _portfolio_run_kwargs(args, solver=args.mis_solver_id)
    kwargs.pop("model_export_enabled")
    kwargs.pop("model_export_path")
    config = build_synthetic_portfolio_inputs(stability.CENTER_ID, **kwargs).config.to_dict()
    assert config["mis_solver_id"] == "dwave_simulated_annealing"
    assert config["mis_execution"]["random_seed"] == 17
    assert args.mis_embedding_profile == "none"
    _publish(tmp_path, stability.CENTER_ID, 0.65, config=config)
    stability._check_configs_before_write(tmp_path, {
        stability.CENTER_ID: (0.65, None), stability.BASELINE_ID: (None, None),
    })
    config["mis_execution"]["provider_parameters"]["num_reads"] = 1
    _publish(tmp_path, stability.CENTER_ID, 0.65, config=config)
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
    _publish(tmp_path, stability.CENTER_ID, 0.65, objective=-0.995)
    _publish(tmp_path, stability.SWEEP_POINTS[0][1], 0.61, objective=-0.7, residual=2)
    _publish(tmp_path, stability.SWEEP_POINTS[1][1], 0.63, feasible=False, status="failed")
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
    _publish(tmp_path, stability.CENTER_ID, 0.65, objective=objective)
    _, rows = stability.load_stability_results(tmp_path)
    assert rows[2]["objective_delta_pct"] is None
    assert rows[2]["objective_delta"] == objective
    assert rows[2]["meets_criteria"] is expected


def test_incomplete_count_does_not_invent_zero(tmp_path):
    _publish(tmp_path, stability.BASELINE_ID, 0.9, residual=10)
    _publish(tmp_path, stability.CENTER_ID, 0.65, continuous=False)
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
    _publish(tmp_path, stability.CENTER_ID, 0.65)
    _publish(tmp_path, stability.SWEEP_POINTS[0][1], **{"threshold": 0.61, **change})
    with pytest.raises(ValueError, match=message):
        stability.load_stability_results(tmp_path)


def test_rejects_tampered_artifacts(tmp_path):
    _publish(tmp_path, stability.BASELINE_ID, 0.9, residual=10)
    _publish(tmp_path, stability.CENTER_ID, 0.65)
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
    stability._run_missing(tmp_path, stability.CENTER_ID, 0.65)
    assert not commands
    stability._run_missing(tmp_path, "first", 0.61)
    stability._run_missing(tmp_path, "second", 0.63)
    first, second = commands
    assert first[:6] == second[:6]
    assert first[7:-1] == second[7:-1]
    assert first[-2:] == ["--correlation-threshold", "0.61"]
    assert second[-2:] == ["--correlation-threshold", "0.63"]


def test_study_ids_and_shared_points():
    assert stability.TUNING_AXES == ("corr", "cap", "return", "variance")
    assert tuple(stability.AXES) == (*stability.TUNING_AXES, "seed")
    pairs = {name: [stability._point_ids(name, value) for value in axis.values]
             for name, axis in stability.AXES.items()}
    assert all(len(points) == 5 for points in pairs.values())
    assert stability.AXES["cap"].values == (75, 90, 100, 110, 125)
    assert all(stability.AXES[name].anchor_id == "ptf_250_daily_graph_reduce" for name in stability.TUNING_AXES)
    assert {baseline for points in pairs.values() for baseline, _ in points} == {
        "ptf_250_daily_classic", *(f"ptf_250_daily_graph_stability_classic_seed_{s}" for s in (40, 41, 43, 44)),
    }
    assert {run for points in pairs.values() for _, run in points} == {"ptf_250_daily_graph_reduce"} | {
        f"ptf_250_daily_graph_stability_reduce{suffix}"
        for suffix in (*(f"_corr_{v}" for v in ("061", "063", "067", "069")),
                       *(f"_cap_{v}" for v in (75, 90, 100, 110)),
                       *(f"_{axis}_0p{v}" for axis in ("return", "variance") for v in (1, 2, 4, 5)),
                       *(f"_seed_{v}" for v in (40, 41, 43, 44)))
    }
    for axis in ("return", "variance", "seed"):
        assert pairs[axis][2] == pairs["corr"][2]
    assert pairs["cap"][-1] == pairs["corr"][2]


def test_runner_rejects_risk_axis_before_solving(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["stability", "--output-root", str(tmp_path), "--axis", "risk"])
    monkeypatch.setattr(stability.subprocess, "run", lambda *a, **kw: pytest.fail("must not launch a run"))
    with pytest.raises(SystemExit) as exc:
        stability.main()
    assert exc.value.code == 2
    assert "invalid choice: 'risk'" in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


def test_cap_axis_uses_common_center_and_rejects_old_threshold(tmp_path):
    _publish(tmp_path, stability.BASELINE_ID, 0.9, residual=10)
    _publish(tmp_path, stability.CENTER_ID, 0.65, retained=["a", "b"])
    _, point = stability._point_ids("cap", 75)
    _publish(tmp_path, point, 0.65, cap=75, retained=["a"])
    rows = stability.load_stability_axes(tmp_path, ["cap"])["cap"]
    assert rows[0]["baseline_run_id"] == stability.BASELINE_ID
    assert rows[-1]["run_id"] == stability.CENTER_ID
    assert rows[0]["domain_overlap_pct"] == 50
    assert rows[0]["meets_criteria"]
    _publish(tmp_path, point, 0.67, cap=75)
    with pytest.raises(ValueError, match="differs from anchor"):
        stability.load_stability_axes(tmp_path, ["cap"])


def test_seed_axis_uses_matched_reference_and_preserves_failed_baseline(tmp_path):
    _publish(tmp_path, stability.BASELINE_ID, 0.9, residual=10)
    _publish(tmp_path, stability.CENTER_ID, 0.65)
    baseline, reduced = stability._point_ids("seed", 40)
    _publish(tmp_path, reduced, 0.65, seed=40, objective=-1.99)
    row = stability.load_stability_axes(tmp_path, ["seed"])["seed"][0]
    assert row["baseline_run_status"] == "missing"
    assert row["reduction_pct"] == 60 and row["objective_delta"] is None
    _publish(tmp_path, baseline, 0.9, seed=40, residual=10, objective=-2, feasible=False)
    row = stability.load_stability_axes(tmp_path, ["seed"])["seed"][0]
    assert row["baseline_postcheck"] is False and row["objective_delta"] is None
    _publish(tmp_path, baseline, 0.9, seed=40, residual=10, objective=-2)
    row = stability.load_stability_axes(tmp_path, ["seed"])["seed"][0]
    assert row["objective_delta_pct"] == pytest.approx(0.5)
    assert row["meets_criteria"]


def test_seed_axis_requires_identical_generated_data_in_pair(tmp_path):
    _publish(tmp_path, stability.BASELINE_ID, 0.9, residual=10)
    _publish(tmp_path, stability.CENTER_ID, 0.65)
    baseline, reduced = stability._point_ids("seed", 40)
    _publish(tmp_path, baseline, 0.9, residual=10, seed=40, data=5)
    _publish(tmp_path, reduced, 0.65, seed=40, data=5)
    assert stability.load_stability_axes(tmp_path, ["seed"])["seed"][0]["meets_criteria"]
    _publish(tmp_path, reduced, 0.65, seed=40, data=6)
    with pytest.raises(ValueError, match="original problem"):
        stability.load_stability_axes(tmp_path, ["seed"])


def test_plot_axis_uses_separate_panels_for_absolute_and_relative_values(tmp_path):
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    _publish(tmp_path, stability.BASELINE_ID, 0.9, residual=10)
    _publish(tmp_path, stability.CENTER_ID, 0.65, objective=-0.99)
    baseline, reduced = stability._point_ids("seed", 40)
    _publish(tmp_path, baseline, 0.9, seed=40, residual=10, objective=0)
    _publish(tmp_path, reduced, 0.65, seed=40, objective=5e-9)
    rows = stability.load_stability_axes(tmp_path, ["seed"])["seed"]
    figure, (_, _, relative_ax, absolute_ax) = plot_axis("seed", rows)
    try:
        assert relative_ax.get_ylabel().endswith("(%)")
        assert relative_ax.collections[0].get_offsets().tolist()[0] == pytest.approx([42, 1])
        assert absolute_ax.collections[0].get_offsets().tolist() == [[40, 5e-9]]
    finally:
        plt.close(figure)


def test_plot_axis_uses_neutral_and_distinct_markers_for_asset_counts():
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_rgba
    from matplotlib.markers import MarkerStyle

    rows = [{"value": 75, "comparison_mode": "relative", "reduction_pct": 70,
             "mis_assets": 75, "retained_assets": 75, "objective_delta": 0,
             "objective_delta_pct": 0, "meets_criteria": True}]
    figure, (domain_ax, size_ax, objective_ax) = plot_axis("cap", rows)
    try:
        assert [ax.get_ylabel() for ax in figure.axes] == [
            "Numero di asset", "Riduzione variabili libere (%)", "Scostamento da baseline (%)",
        ]
        proposed, retained = domain_ax.collections
        assert domain_ax.get_legend_handles_labels()[1] == [
            "Proposti dal MIS (prima del tetto)", "Trattenuti nel residuo",
        ]
        for series, marker in ((proposed, "D"), (retained, "s")):
            shape = MarkerStyle(marker)
            expected = shape.get_path().transformed(shape.get_transform())
            assert series.get_paths()[0].vertices == pytest.approx(expected.vertices)
            assert series.get_edgecolors()[0] == pytest.approx(to_rgba("0.25"))
            assert series.get_offsets().tolist() == [[75, 75]]
        assert len(proposed.get_facecolors()) == 0
        assert retained.get_facecolors()[0] == pytest.approx(to_rgba("0.25"))
        assert proposed.get_sizes()[0] > retained.get_sizes()[0]
        for ax in (size_ax, objective_ax):
            assert ax.collections[0].get_facecolors()[0] == pytest.approx(to_rgba("tab:blue"))
    finally:
        plt.close(figure)


def test_plot_keeps_missing_points_off_the_numeric_y_axis(tmp_path):
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    _publish(tmp_path, stability.BASELINE_ID, 0.9, objective=0, residual=10)
    _publish(tmp_path, stability.CENTER_ID, 0.65, objective=5e-9)
    baseline, rows = stability.load_stability_results(tmp_path)
    figure, (_, objective_ax) = plot_stability(baseline, rows)
    try:
        assert objective_ax.get_ylabel() == "Scostamento da baseline"
        measured, unavailable = objective_ax.collections
        assert measured.get_offsets().tolist() == [[0.65, 5e-9]]
        assert unavailable.get_offset_transform() == objective_ax.get_xaxis_transform()
        assert unavailable.get_offsets()[:, 0].tolist() == [0.61, 0.63, 0.67, 0.69]
    finally:
        plt.close(figure)