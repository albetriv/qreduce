from dataclasses import replace

import pytest

from qreduce.experiments.artifacts import ExperimentRunArtifacts
from qreduce.experiments.portfolio_mv import stability_500 as study


def _run(path, *, seed=42, cap=500, baseline=False):
    counts = {"binary_free": 500, "integer_free": 0, "continuous_free": 500}
    size = 500 if baseline else min(cap, 153)
    return ExperimentRunArtifacts(
        run_directory=path,
        manifest={"run_id": path.name, "experiment_id": "synthetic-portfolio", "run_status": "success",
                  "is_classical_only": baseline},
        config={"reduction": {"max_reduction_rounds": 0 if baseline else 1, "candidate_domain_max_items": cap},
                "classical_solve": {"time_limit_seconds": 0 if path.parent.name != study.CASE.point_directory else 90}},
        experiment_metadata={"generation_policy": {"random_seed": seed},
                             "portfolio_graph_policy": {"correlation_absolute_threshold": 0.90}},
        problem={"expected_returns": [seed], "risk_aversion": 1},
        result={"objective_sense": "minimize", "original_variable_counts": counts,
                "residual_variable_counts": {**counts, "binary_free": size, "continuous_free": size},
                "classical_result": {"classical_solver_status": "optimal", "gap": 0},
                "postcheck_result": {"postcheck_feasible": True, "objective_recomputed": -seed},
                "final_retained_item_ids": list(range(size))},
    )


@pytest.fixture
def study_runs(tmp_path, monkeypatch):
    point_directory = tmp_path / study.CASE.point_directory
    point_directory.mkdir()
    runs = {}
    for path, kwargs in (
        (tmp_path / study.BASELINE_ID, {"baseline": True}),
        (tmp_path / study.CASE.center_id, {}),
        (point_directory / "ptf_500_cap_100", {"cap": 100}),
        (point_directory / "ptf_500_seed_40_classic", {"seed": 40, "baseline": True}),
        (point_directory / "ptf_500_seed_40", {"seed": 40}),
        (point_directory / "ptf_500_seed_41", {"seed": 41}),
    ):
        path.mkdir()
        runs[path] = _run(path, **kwargs)
    monkeypatch.setattr(study.mv, "_load", lambda root, run_id: runs[root / run_id])
    return runs


def test_cap_reuses_original_baseline_and_reports_overlap(tmp_path, study_runs):
    rows = study.load_stability_axes(tmp_path, ("cap",))["cap"]
    first, *_, center = rows
    assert first["baseline_run_id"] == study.BASELINE_ID
    assert first["reduction_pct"] == 80
    assert first["domain_overlap_pct"] == pytest.approx(10000 / 153)
    assert center["run_id"] == study.CASE.center_id and center["domain_overlap_pct"] == 100


def test_seed_uses_its_own_baseline_without_fallback(tmp_path, study_runs):
    rows = study.load_stability_axes(tmp_path, ("seed",))["seed"]
    paired, unpaired, center, *_ = rows
    assert paired["baseline_run_id"] == "ptf_500_seed_40_classic"
    assert paired["objective_delta"] == 0 and paired["domain_overlap_pct"] is None
    assert unpaired["baseline_run_status"] == "missing" and unpaired["objective_delta"] is None
    assert center["baseline_run_id"] == study.BASELINE_ID


def test_seed_rejects_mismatched_data(tmp_path, study_runs):
    path = tmp_path / study.CASE.point_directory / "ptf_500_seed_40"
    run = study_runs[path]
    study_runs[path] = replace(run, problem={**run.problem, "expected_returns": [900]})
    with pytest.raises(ValueError, match="original problem"):
        study.load_stability_axes(tmp_path, ("seed",))