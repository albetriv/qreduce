"""Check publication, restoration and evidence integrity on small local MV runs."""

import json
import os
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

import pytest

from qreduce.experiments.artifacts import ExperimentArtifactError, load_experiment_run
from qreduce.experiments.portfolio_mv.certification import application, pipeline
from qreduce.experiments.portfolio_mv.certification.interact import LeanSession
from qreduce.experiments.portfolio_mv.certification.quality import QualityRequest
from qreduce.experiments.portfolio_mv.certification.quality import (
    VerificationStatus as Status,
)
from qreduce.experiments.portfolio_mv.certification.verifier import Verification
from qreduce.experiments.portfolio_mv.execution import run_portfolio_experiment
from qreduce.experiments.portfolio_mv.run_catalog import write_catalog


def _run(root, request):
    pytest.importorskip("pyscipopt")
    pytest.importorskip("dwave.samplers")
    run = run_portfolio_experiment(
        "mv_demo",
        output_root=root,
        asset_count=12,
        mis_solver_id="dwave_simulated_annealing",
        certification=request,
    )
    return load_experiment_run(run.run_directory)


def test_unrequested_certification_never_starts_lean(tmp_path, monkeypatch):
    def unexpected_session(*args, **kwargs):
        pytest.fail("An ordinary run must not initialize a Lean session")

    monkeypatch.setattr(pipeline, "LeanSession", unexpected_session)
    run = _run(tmp_path, None)
    assert run.manifest["run_status"] == "success"
    assert run.manifest["round_count"] == 1
    assert run.result["metrics"].get("certification") is None


@pytest.mark.parametrize(
    "policy,action",
    [
        ("fail", "fail"),
        ("restore_uncertified", "restore_original"),
        ("allow_heuristic", "adopt_heuristic"),
    ],
)
def test_missing_repl(tmp_path, monkeypatch, policy, action):
    monkeypatch.setenv("QREDUCE_LEAN_PROJECT", str(tmp_path / "absent"))
    request = QualityRequest(
        mode="certified_bounded",
        max_absolute_loss="0.0001",
        uncertified_exclusion_policy=policy,
        policy="best_effort" if policy == "allow_heuristic" else "strict",
    )
    run = _run(tmp_path, request)
    report = run.result["metrics"]["certification"]
    assert report["verification_status"] == "verifier_unavailable"
    assert report["adoption_action"] == action
    assert not report["threshold_met"] and report["certified_domain"] is None
    assert run.manifest["round_count"] == 1
    if action == "restore_original":
        assert report["final_assets"] == 12
        assert report["reinsertions"] == report["proposed_exclusions"] > 0
        assert report["final_solve_seconds"] is not None
        assert run.manifest["fixing_manifest"]["excluded_item_ids"] == []
    elif action == "fail":
        assert run.result["classical_result"] is None
        assert run.manifest["run_status"] == "failed"
    else:
        assert report["final_assets"] == report["candidate_assets"]
        assert report["final_solve_seconds"] is None


def test_solve_timeout_preserves_initial_status(tmp_path, monkeypatch):
    def expire(*args, **kwargs):
        raise TimeoutError("Residual solve expired")

    monkeypatch.setattr(pipeline, "run_workflow", expire)
    monkeypatch.setattr(
        application,
        "verify",
        lambda *a, **k: Verification(Status.VERIFIER_UNAVAILABLE, 0.1),
    )
    run = _run(tmp_path, QualityRequest(mode="certified_bounded", max_absolute_loss="0.0001"))
    report = run.result["metrics"]["certification"]
    assert report["failure_stage"] == "expansion_solve"
    assert report["verification_status"] == "verifier_unavailable"
    assert report["failure_reason"] == "timeout"
    assert report["adoption_action"] == "fail"
    assert not report["solution_witness_adopted"]


@pytest.mark.skipif(
    not os.getenv("QREDUCE_TEST_LEAN_INTERACT"), reason="Prebuilt REPL required"
)
@pytest.mark.parametrize("target", ["domain", "solution"])
def test_lean_solution_catalog_and_tamper(tmp_path, monkeypatch, target):
    monkeypatch.setenv("QREDUCE_LEAN_PROJECT", os.environ["QREDUCE_TEST_LEAN_INTERACT"])
    run = _run(
        tmp_path,
        QualityRequest(
            mode="certified_bounded",
            target=target,
            max_absolute_loss="1",
        ),
    )
    report = run.result["metrics"]["certification"]
    assert report["threshold_met"] and report["adoption_action"] == "adopt_certified"
    assert sum(map(Fraction, report["solution_witness"]["x"])) == 1
    assert report["solution_witness_adopted"] == (target == "solution")
    assert report["certified_max_reference_solution_loss"] is not None
    if target == "solution":
        assert (
            report["certified_max_reference_solution_loss"]
            == report["certified_max_solution_loss"]
        )
    else:
        assert report["certified_max_solution_loss"] is None
    assert Fraction(report["margin"]) == 1 - Fraction(
        report[f"certified_max_{target}_loss"]
    )
    assert report["final_solve_seconds"] is None
    name = "certificate_initial.json"
    data = (run.run_directory / name).read_bytes()
    assert report["certificate_bytes"] == len(data)
    project = Path(os.environ["QREDUCE_TEST_LEAN_INTERACT"])
    binary = (
        project
        / ".lake"
        / "build"
        / "bin"
        / ("repl.exe" if os.name == "nt" else "repl")
    )
    assert report["verifier_sha256"] == sha256(binary.read_bytes()).hexdigest()
    with LeanSession(project) as replay:
        assert replay.check(json.loads(data))["accepted"]
    assert report["certificate_reference"] == run.manifest["files"][name]
    catalog = tmp_path / "catalog.js"
    assert write_catalog(tmp_path, catalog) == (1, [])
    assert report["certificate_reference"] in catalog.read_text(encoding="ascii")
    (run.run_directory / name).write_bytes(b"{}")
    with pytest.raises(ExperimentArtifactError, match="certificate_initial"):
        load_experiment_run(run.run_directory)
    assert write_catalog(tmp_path, catalog)[0] == 0
