import json
import subprocess
import sys
from pathlib import Path
from shutil import copytree, which
from types import SimpleNamespace

import pytest

from qreduce.experiments.artifacts import load_experiment_run
from qreduce.experiments.internal_audit import benchmark as benchmark_cli
from qreduce.experiments.internal_audit.adapter import InternalAuditAdapter
from qreduce.experiments.internal_audit.analysis import summary
from qreduce.experiments.internal_audit.benchmark import benchmark
from qreduce.experiments.internal_audit.catalog import (
    INSTANCE_DIRECTORY,
    write_instance_catalog,
    write_run_catalog,
)
from qreduce.experiments.internal_audit.datasets import parse_or_library
from qreduce.experiments.internal_audit.formulation import audit_id
from qreduce.experiments.internal_audit.graph_policy import InternalAuditGraphPolicy
from qreduce.experiments.internal_audit.postcheck import validate_solution
from qreduce.experiments.internal_audit.run import run

TRIANGLE = "3 3\n2 5 1\n2 1 2\n2 1 3\n2 2 3\n"
TOL = SimpleNamespace(primal_feasibility_tolerance=1e-6, integrality_tolerance=1e-6,
                      objective_recomputation_absolute_tolerance=1e-6,
                      objective_recomputation_relative_tolerance=1e-6)


@pytest.mark.parametrize(('text', 'message'), [
    ('1 2 1', 'Truncated'), ('1 1 1 1', 'Truncated'), ('0 1', 'positive'),
    ('1 1 nan 1 1', 'nonnegative'), ('1 1 -1 1 1', 'nonnegative'),
    ('1 1 inf 1 1', 'nonnegative'), ('1 1 cost 1 1', 'Invalid cost'),
    ('1 2 1 1 2 1 1', 'Duplicate'), ('1 1 1 1 0', 'out of range'),
    ('1 1 1 1 2', 'out of range'), ('1 1 1 0', 'no coverage'),
    ('1 1 1 1 1 more', 'trailing'),
])
def test_parser_rejects_malformed_input(text, message):
    with pytest.raises(ValueError, match=message):
        parse_or_library(text)


def test_graph_and_cumulative_fixings():
    problem = parse_or_library("3 5\n2 8 3 4 5\n1 1\n3 2 3 4\n2 4 5")
    adapter = InternalAuditAdapter(InternalAuditGraphPolicy(0.5))
    ids = tuple(map(audit_id, range(5)))
    graph = adapter.build_conflict_graph(problem)
    assert graph.node_ids == ids
    assert graph.node_weights[ids[0]] > graph.node_weights[ids[1]]
    assert graph.edges == ((ids[1], ids[2]), (ids[1], ids[3]), (ids[2], ids[3]), (ids[3], ids[4]))
    assert adapter.declare_protected_items(problem) == (ids[0],)
    assert adapter.validate_candidate_domain(problem, ids[:1]).failure_reasons == (
        "uncovered:area_2", "uncovered:area_3")
    with pytest.raises(ValueError, match="area_2"):
        adapter.build_fixing_manifest(problem, ids[:1])
    current = problem
    for keep in ((ids[0], ids[1], ids[3]), (ids[0], ids[3])):
        manifest = adapter.build_fixing_manifest(current, keep)
        current = adapter.restrict_problem(current, keep, manifest)
        assert adapter.declare_protected_items(current) == (ids[0], ids[3])
    assert current.excluded_audits == (1, 2, 4)
    full_manifest = adapter.build_fixing_manifest(problem, keep)
    full = dict.fromkeys(ids, 0.0) | {ids[0]: 1.0, ids[3]: 1.0}
    assert adapter.validate_final_solution(problem, full, full_manifest, TOL, 6).postcheck_feasible
    invalid = adapter.validate_final_solution(problem, full | {ids[2]: 1.0}, full_manifest, TOL, 6)
    assert not invalid.fixed_variable_compliance and not invalid.solver_objective_compliance
    assert not validate_solution(problem, full | {ids[0]: 0.5, ids[3]: 0}, (), TOL).postcheck_feasible
    assert not validate_solution(problem, {}, (), TOL).postcheck_feasible


def test_baseline_and_catalogs(tmp_path, monkeypatch):
    pytest.importorskip("pyscipopt")
    folder = tmp_path / INSTANCE_DIRECTORY
    folder.mkdir(parents=True)
    file = folder / "a.txt"
    file.write_text(TRIANGLE)
    (folder / "b.txt").write_text(TRIANGLE)
    (folder / "invalid.txt").write_text("1 1 2")
    (folder / "rail1.txt").write_text(TRIANGLE)
    dest = tmp_path / "instances.js"
    assert write_instance_catalog(tmp_path, dest) == 2
    assert [r["id"] for r in json.loads(dest.read_text().split(" = ")[1].removesuffix(";\n"))] == ["a", "b"]

    def unexpected(*args):
        pytest.fail("Baseline must not construct the graph")

    monkeypatch.setattr(InternalAuditAdapter, "build_conflict_graph", unexpected)
    root = tmp_path / "runs"
    result = run(file, "baseline", output_root=root)
    row = summary(result.run_directory)
    assert row["objective"] == 3 and row["classical_result"]["gap"] == 0
    assert row["graph_build_seconds"] == 0 and row["rounds"] == 0
    assert row["selected_audits"] == [audit_id(0), audit_id(2)]
    assert row["covered_areas"] == 3
    for alias in ("invalid", "wrong_family"):
        monkeypatch_path = root / alias
        monkeypatch_path.mkdir()
        if alias == "wrong_family":
            copytree(result.run_directory, monkeypatch_path, dirs_exist_ok=True)
            manifest = monkeypatch_path / "run_manifest.json"
            data = json.loads(manifest.read_text()) | {"experiment_id": "other", "run_id": alias}
            manifest.write_text(json.dumps(data))
        else:
            (monkeypatch_path / "run_manifest.json").write_text("{}")
    assert write_run_catalog(root, tmp_path / "runs.js")[0] == 1


@pytest.mark.requires_dwave_simulator
@pytest.mark.parametrize(('cap', 'attempts', 'works'), [(3, 1, True), (1, 1, False), (3, 0, False)])
def test_recovery(tmp_path, cap, attempts, works):
    pytest.importorskip("pyscipopt")
    pytest.importorskip("dwave.samplers")
    file = tmp_path / "triangle.txt"
    file.write_text(TRIANGLE)
    report = benchmark(file, "pair", output_root=tmp_path, overlap_threshold=0.3,
                       candidate_domain_max_items=cap, max_recovery_attempts=attempts)
    baseline, reduced = (report["results"][role] for role in ("baseline", "reduced"))
    assert baseline["objective"] == 3
    assert reduced["postcheck_passed"] is works
    assert reduced["instance_hash"] == baseline["instance_hash"]
    records = reduced["recovery_attempts"]
    if works:
        assert len(records) == 1 and records[0]["expanded_domain_size"] == 2
        assert reduced["residual_binary_free"] == 2 and reduced["covered_areas"] == 3
        assert reduced["difference_from_baseline"] == reduced["objective"] - 3
    else:
        assert reduced["objective"] is None and reduced["selected_audits"] is None
        assert "uncovered:area_" in reduced["diagnostic"]
        assert load_experiment_run(tmp_path / "pair-reduced").result["classical_result"] is None
        assert len(records) == attempts
        if records:
            assert records[0]["outcome"] == "exhausted"


@pytest.mark.parametrize(("baseline", "reduced", "code"), [
    ("success", "success", 0),
    ("success", "partial_success", 0),
    ("failed", "success", 1),
    ("success", "failed", 1),
])
def test_benchmark_cli_exit_status(monkeypatch, capsys, baseline, reduced, code):
    results = {"baseline": {"status": baseline}, "reduced": {"status": reduced}}
    monkeypatch.setattr(benchmark_cli, "benchmark", lambda **kwargs: {"results": results})

    assert benchmark_cli.main(["fixture.txt", "--prefix", "pair"]) == code
    assert json.loads(capsys.readouterr().out) == {"baseline": baseline, "reduced": reduced}


def test_removed_file_cli(tmp_path):
    entry = tmp_path / "removed.txt"
    result = subprocess.run([sys.executable, "-m", "qreduce.experiments.internal_audit.run",
                             str(entry), "--run-id", "removed"], check=False, capture_output=True, text=True, timeout=30)
    assert result.returncode == 1 and f"Instance file not found: {entry}" in result.stderr


def test_uix():
    if not which("node"):
        pytest.skip("Node.js is required for UIX tests")
    script = Path(__file__).resolve().parents[2] / "uix_internal_audit.test.js"
    result = subprocess.run(["node", "--test", str(script)], check=False, capture_output=True, text=True, timeout=30)
    if "Cannot find module 'jsdom'" in result.stdout + result.stderr:
        pytest.skip("jsdom is required for UIX tests")
    assert result.returncode == 0, result.stdout + result.stderr