from dataclasses import replace

import pytest

from qreduce.experiments.artifacts import ExperimentRunArtifacts
from qreduce.experiments.portfolio_mv import stability_500 as study


def _run(path, *, seed=42, cap=250, baseline=False):
    counts = {"binary_free": 500, "integer_free": 0, "continuous_free": 500}
    size = 500 if baseline else min(cap, 153)
    return ExperimentRunArtifacts(
        run_directory=path,
        manifest={"run_id": path.name, "experiment_id": "synthetic-portfolio", "run_status": "success",
                  "is_classical_only": baseline},
        config={"reduction": {"max_reduction_rounds": 0 if baseline else 1, "candidate_domain_max_items": cap},
                "classical_solve": {"time_limit_seconds": 300 if baseline else 120}},
        experiment_metadata={"generation_policy": {"random_seed": seed},
                             "portfolio_graph_policy": {"correlation_absolute_threshold": 0.65,
                                                        "near_duplicate_max_relative_return_difference": 0.30,
                                                        "near_duplicate_max_relative_variance_difference": 0.30}},
        problem={"expected_returns": [seed], "risk_aversion": 1},
        result={"objective_sense": "minimize", "original_variable_counts": counts,
                "residual_variable_counts": {**counts, "binary_free": size, "continuous_free": size},
                "classical_result": {"classical_solver_status": "optimal", "gap": 0},
                "postcheck_result": {"postcheck_feasible": True, "objective_recomputed": -seed},
                "final_retained_item_ids": list(range(size))},
    )


@pytest.fixture
def study_runs(tmp_path, monkeypatch):
    runs = {}
    points = tmp_path / study.mv.POINTS_DIRECTORY
    points.mkdir()
    for path, kwargs in (
        (tmp_path / study.BASELINE_ID, {"baseline": True}),
        (tmp_path / study.CENTER_ID, {}),
        (points / "ptf_500_daily_graph_stability_reduce_cap_150", {"cap": 150}),
        (points / "ptf_500_daily_graph_stability_classic_seed_40", {"seed": 40, "baseline": True}),
        (points / "ptf_500_daily_graph_stability_reduce_seed_40", {"seed": 40}),
        (points / "ptf_500_daily_graph_stability_reduce_seed_41", {"seed": 41}),
    ):
        path.mkdir()
        runs[path] = _run(path, **kwargs)
    monkeypatch.setattr(study.mv, "_load", lambda root, run_id: runs[root / run_id])
    return runs


def test_cap_reuses_original_baseline_and_reports_overlap(tmp_path, study_runs):
    rows = study.load_stability_axes(tmp_path, ("cap",))["cap"]
    first, *_, center = rows
    assert first["baseline_run_id"] == study.BASELINE_ID
    assert first["reduction_pct"] == 70
    assert first["domain_overlap_pct"] == pytest.approx(15000 / 153)
    assert center["run_id"] == study.CENTER_ID and center["domain_overlap_pct"] == 100


def test_seed_uses_its_own_baseline_without_fallback(tmp_path, study_runs):
    rows = study.load_stability_axes(tmp_path, ("seed",))["seed"]
    paired, unpaired, center, *_ = rows
    assert paired["baseline_run_id"] == "ptf_500_daily_graph_stability_classic_seed_40"
    assert paired["objective_delta"] == 0 and paired["domain_overlap_pct"] is None
    assert unpaired["baseline_run_status"] == "missing" and unpaired["objective_delta"] is None
    assert center["baseline_run_id"] == study.BASELINE_ID


def test_seed_rejects_mismatched_data(tmp_path, study_runs):
    path = tmp_path / study.mv.POINTS_DIRECTORY / "ptf_500_daily_graph_stability_reduce_seed_40"
    run = study_runs[path]
    study_runs[path] = replace(run, problem={**run.problem, "expected_returns": [900]})
    with pytest.raises(ValueError, match="original problem"):
        study.load_stability_axes(tmp_path, ("seed",))


def test_study_plan_reuses_only_common_references_and_changes_one_flag():
    assert tuple(study.AXES) == ("corr", "cap", "return", "variance", "seed")
    assert study.AXES["cap"].values == (150, 180, 200, 220, 250)
    plan = study._plan(study.AXES)
    assert len(plan) == 26 and sum(threshold is None for threshold, _ in plan.values()) == 5

    def options(run_id):
        flags = study._point_args(*plan[run_id])
        return dict(zip(flags[::2], flags[1::2], strict=True))

    center = options(study.CENTER_ID)
    baseline = options(study.BASELINE_ID)
    assert "--data-generator-version" not in center and "--data-generator-version" not in baseline
    assert center["--graph-edge-mode"] == "near_duplicate"
    assert center["--min-selected-assets"] == baseline["--min-selected-assets"] == "50"
    assert "--max-selected-assets" not in center and "--max-selected-assets" not in baseline
    assert "--mis-solver-id" not in baseline
    assert center["--mis-solver-id"] == "dwave_simulated_annealing"
    for name, axis in study.AXES.items():
        for value in axis.values:
            classic_id, reduced_id = study._point_ids(name, value)
            assert options(reduced_id) == (center if value == axis.center else {**center, axis.flag: str(value)})
            if axis.changes_problem and value != axis.center:
                assert options(classic_id) == {**baseline, axis.flag: str(value)}
            else:
                assert classic_id == study.BASELINE_ID


def test_cap_rejects_noncenter_correlation(tmp_path, study_runs):
    path = tmp_path / study.mv.POINTS_DIRECTORY / "ptf_500_daily_graph_stability_reduce_cap_150"
    point = study_runs[path]
    graph = point.experiment_metadata["portfolio_graph_policy"]
    study_runs[path] = replace(point, experiment_metadata={**point.experiment_metadata,
                              "portfolio_graph_policy": {**graph, "correlation_absolute_threshold": 0.67}})
    with pytest.raises(ValueError, match="differs from anchor"):
        study.load_stability_axes(tmp_path, ("cap",))