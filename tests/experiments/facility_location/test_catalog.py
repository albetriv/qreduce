"""Static Facility Location catalogs reflect local files and verified artifacts."""

import json
import shutil
from dataclasses import replace

import pytest

from qreduce.experiments.artifacts import load_experiment_run
from qreduce.experiments.facility_location.analysis import (
    _round_graph_metrics,
    comparison_record,
)
from qreduce.experiments.facility_location.catalog import (
    INSTANCE_DIRECTORY,
    write_instance_catalog,
    write_run_catalog,
)
from qreduce.experiments.facility_location.run import run

INSTANCE = "1 1\n10 3\n2 5\n"


def _read_catalog(path):
    return json.loads(path.read_text().split(" = ", 1)[1].strip().removesuffix(";"))


def test_instance_catalog_scans_additions_removals_and_invalid_files(tmp_path):
    destination = tmp_path / "catalog.js"
    assert write_instance_catalog(tmp_path, destination) == 0
    assert _read_catalog(destination) == []

    directory = tmp_path / INSTANCE_DIRECTORY
    directory.mkdir(parents=True)
    (directory / "z.txt").write_text(INSTANCE)
    (directory / "a.dat").write_text(INSTANCE)
    (directory / "manifest.json").write_text(INSTANCE)
    (directory / "bad.txt").write_text("1 1\ncapacity 3\n2 5")
    (directory / "binary.txt").write_bytes(b"\xff")
    (directory / "subdir").mkdir()
    assert write_instance_catalog(tmp_path, destination) == 2
    assert _read_catalog(destination) == [
        {"label": name, "path": (INSTANCE_DIRECTORY / name).as_posix(), "facilities": 1}
        for name in ("a.dat", "z.txt")
    ]
    (directory / "z.txt").unlink()
    (directory / "a.dat").unlink()
    assert write_instance_catalog(tmp_path, destination) == 0
    assert _read_catalog(destination) == []


def test_run_catalog_checks_artifacts_and_projects_verified_metrics(tmp_path):
    instance = tmp_path / "example.txt"
    instance.write_text(INSTANCE)
    output_root = tmp_path / "runs"
    destination = tmp_path / "catalog.js"
    assert write_run_catalog(output_root, destination) == (0, [])
    finished = run(instance, "baseline", output_root=output_root)
    shutil.copytree(finished.run_directory, output_root / "archive" / "baseline")
    broken = output_root / "broken"
    broken.mkdir()
    (broken / "run_manifest.json").write_text("{}", encoding="utf-8")
    count, skipped = write_run_catalog(output_root, destination)
    assert count == len(skipped) == 1
    assert skipped[0].startswith("broken:")
    record, = _read_catalog(destination)
    assert record == comparison_record(load_experiment_run(finished.run_directory))
    assert record["role"] == "baseline"
    assert record["graph_rounds"] == []
    assert record["objective"] == 8
    assert record["reference"] is None
    assert record["postcheck_passed"] is True
    assert record["open_facilities"] == record["original_binary_free"] == record["residual_binary_free"] == 1
    assert record["end_to_end_seconds"] >= 0
    assert record["objective_sense"] == "minimize"
    assert record["original_integer_free"] == record["residual_integer_free"] == 0
    assert record["classical_result"]["runtime_seconds"] >= 0

    path = finished.run_directory / "run_result.json"
    payload = json.loads(path.read_text())
    payload["postcheck_result"]["objective_recomputed"] = 0
    path.write_text(json.dumps(payload))
    assert write_run_catalog(output_root, destination)[0] == 0
    assert _read_catalog(destination) == []


def test_comparison_projects_only_recorded_final_phase(tmp_path):
    instance = tmp_path / "example.txt"
    instance.write_text(INSTANCE)
    finished = run(instance, "baseline", output_root=tmp_path / "runs")
    artifacts = load_experiment_run(finished.run_directory)
    metadata = {"runtime_seconds": 0.0015, "gap": 0.125, "classical_solver_status": "feasible",
                "effective_solver_id": "scip", "effective_solver_parameters": {"time_limit_seconds": 20, "threads": 1},
                "solution_determined_by_preparation": False, "is_time_limited": False}
    result = {**artifacts.result, "classical_result": {**metadata, "variable_count": 999},
              "residual_variable_counts": {"binary_free": 1, "continuous_free": 1},
              "round_results": [{"classical_result": {"runtime_seconds": 10}}],
              "recovery_attempts": [{"classical_result": {"runtime_seconds": 50}}]}
    record = comparison_record(replace(artifacts, result=result))
    assert record["classical_result"] == metadata
    assert record["residual_integer_free"] is None
    result["classical_result"] = {"classical_solver_status": "not_run"}
    assert comparison_record(replace(artifacts, result=result))["classical_result"] == {"classical_solver_status": "not_run"}


@pytest.mark.parametrize(
    ("nodes", "edges", "expected"),
    [
        (list("abcde"), [["a", "b"], ["b", "c"], ["c", "d"]], (5, 3, 30, 1.2, 2)),
        (["a"], [], (1, 0, 0, 0, 0)),
        ([], [], (0, 0, 0, 0, 0)),
        (["a", "b"], [["a", "b"], ["b", "a"]], None),
        (["a"], [["a", "b"]], None),
        (["a"], [["a", "a"]], None),
        (["a", "a"], [], None),
        (["a"], None, None),
    ],
)
def test_round_graph_metrics_use_recorded_topology(nodes, edges, expected):
    graph = {"node_ids": nodes, "edges": edges}
    round_result = {"mis_compilation_result": {"compiled_job": {"compiled_problem": {"graph": graph}}}}
    metrics = _round_graph_metrics(round_result)
    assert metrics == (
        None if expected is None else dict(zip(
            ("nodes", "edges", "densityPercent", "meanDegree", "maxDegree"), expected, strict=True,
        ))
    )


def test_round_without_compiled_graph():
    assert _round_graph_metrics({"mis_compilation_result": {"compiled_job": None}}) is None