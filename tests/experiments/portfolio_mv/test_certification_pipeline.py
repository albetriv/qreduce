"""Check single-solve publication and evidence integrity on small local MV runs."""

import json
import os
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest

from qreduce.experiments import workflow_round
from qreduce.experiments.artifacts import ExperimentArtifactError, load_experiment_run
from qreduce.experiments.portfolio_mv.certification import application, pipeline
from qreduce.experiments.portfolio_mv.certification.interact import LeanSession
from qreduce.experiments.portfolio_mv.certification.prototype import (
    ReferenceUnavailable,
)
from qreduce.experiments.portfolio_mv.certification.quality import QualityRequest
from qreduce.experiments.portfolio_mv.execution import run_portfolio_experiment
from qreduce.experiments.portfolio_mv.inputs import default_reduction_policy
from qreduce.experiments.portfolio_mv.run_catalog import write_catalog
from qreduce.status import ClassicalSolverStatus, TerminalReason


def _run(root, request, **options):
    pytest.importorskip("pyscipopt")
    pytest.importorskip("dwave.samplers")
    run = run_portfolio_experiment(
        "mv_demo",
        output_root=root,
        asset_count=12,
        mis_solver_id="dwave_simulated_annealing",
        certification=request,
        **options,
    )
    return load_experiment_run(run.run_directory)


@pytest.fixture
def solver_calls(monkeypatch):
    original = workflow_round.execute_classical_solver
    calls = []

    def run(*args, **kwargs):
        calls.append(None)
        return original(*args, **kwargs)

    monkeypatch.setattr(workflow_round, "execute_classical_solver", run)
    return calls


def _time_limit(monkeypatch, *, incumbent, expected_limits=None):
    original = workflow_round.execute_classical_solver

    def run(solver, problem, request, **kwargs):
        if expected_limits is not None:
            solver_limit, run_limit = expected_limits
            assert request.time_limit_seconds == solver_limit
            assert request.configured_end_to_end_runtime_seconds == run_limit
            assert solver_limit < request.remaining_end_to_end_seconds <= run_limit
        result = original(solver, problem, request, **kwargs)
        assert result.has_usable_solution
        return replace(
            result,
            is_time_limited=True,
            is_optimal=False,
            terminal_reason=TerminalReason.CLASSICAL_SOLVER_TIME_LIMITED,
            classical_solver_status=(
                ClassicalSolverStatus.TIME_LIMIT_WITH_FEASIBLE_INCUMBENT
                if incumbent
                else ClassicalSolverStatus.TIME_LIMIT_WITHOUT_FEASIBLE_INCUMBENT
            ),
            solver_claimed_feasible=incumbent,
            variable_values=result.variable_values if incumbent else {},
        )

    monkeypatch.setattr(workflow_round, "execute_classical_solver", run)


def test_unrequested_certification_never_starts_lean(tmp_path, monkeypatch):
    def unexpected_session(*args, **kwargs):
        pytest.fail("An ordinary run must not initialize a Lean session")

    monkeypatch.setattr(pipeline, "LeanSession", unexpected_session)
    run = _run(tmp_path, None)
    assert run.manifest["run_status"] == "success"
    assert run.result["metrics"].get("certification") is None


def test_missing_repl_does_not_retry(tmp_path, monkeypatch, solver_calls):
    monkeypatch.setenv("QREDUCE_LEAN_PROJECT", str(tmp_path / "absent"))
    run = _run(tmp_path, QualityRequest(max_absolute_loss="1"))
    report = run.result["metrics"]["certification"]
    assert report["verification_status"] == "verifier_unavailable"
    assert not report["adopted"] and report["upper_bound"] is None
    assert run.result["classical_result"] is None
    assert len(solver_calls) == 1


@pytest.mark.parametrize(
    "failure",
    ["no_incumbent", "reconstruction", "deadline", "certification_cap", "domain"],
)
def test_diagnostics_without_usable_witness(
    tmp_path, monkeypatch, solver_calls, failure
):
    def unexpected_verify(*args, **kwargs):
        pytest.fail("Lean must not receive unusable or expired evidence")

    monkeypatch.setattr(application, "verify", unexpected_verify)
    request = QualityRequest(max_absolute_loss="1")
    if failure == "no_incumbent":
        _time_limit(monkeypatch, incumbent=False)
        status = "candidate_unavailable"
    elif failure == "reconstruction":

        def unavailable(*args, **kwargs):
            raise ReferenceUnavailable("Exact budget could not be reconstructed")

        monkeypatch.setattr(application, "evaluate", unavailable)
        status = "reference_unavailable"
    elif failure == "deadline":
        original = pipeline.process_candidate

        def expired(problem, adapter, request, candidate, started):
            reduction = replace(
                candidate.resolved_config.reduction,
                max_end_to_end_runtime_seconds=0.001,
            )
            config = replace(candidate.resolved_config, reduction=reduction)
            return original(
                problem,
                adapter,
                request,
                replace(candidate, resolved_config=config),
                started - 1,
            )

        monkeypatch.setattr(pipeline, "process_candidate", expired)
        status = "end_to_end_timeout"
    elif failure == "certification_cap":
        request = replace(request, time_limit_seconds=1e-12)
        status = "generation_timeout"
    else:
        original = pipeline.process_candidate

        def altered(problem, adapter, request, candidate, started):
            return original(
                problem,
                adapter,
                request,
                replace(candidate, final_retained_item_ids=problem.asset_ids),
                started,
            )

        monkeypatch.setattr(pipeline, "process_candidate", altered)
        status = "domain_mismatch"
    run = _run(tmp_path, request)
    report = run.result["metrics"]["certification"]
    assert report["verification_status"] == status and report["diagnostic"]
    assert not report["adopted"] and report["upper_bound"] is None
    assert "witness" not in report and "certificate.json" not in run.manifest["files"]
    assert run.result["classical_result"] is None
    assert len(solver_calls) == 1
    if failure == "no_incumbent":
        assert report["solver_terminal_reason"] == "classical_solver_time_limited"


@pytest.mark.skipif(
    not os.getenv("QREDUCE_TEST_LEAN_INTERACT"), reason="Prebuilt REPL required"
)
@pytest.mark.parametrize("loss,adopt", [("1", True), ("1e-50", False)])
def test_lean_checks_the_timeout_witness_once(
    tmp_path, monkeypatch, solver_calls, loss, adopt
):
    project = Path(os.environ["QREDUCE_TEST_LEAN_INTERACT"])
    monkeypatch.setenv("QREDUCE_LEAN_PROJECT", str(project))
    solver_limit, run_limit = 10, 60
    _time_limit(monkeypatch, incumbent=True, expected_limits=(solver_limit, run_limit))
    verifications = []
    check = LeanSession.check

    def counted(self, *args, **kwargs):
        verifications.append(None)
        return check(self, *args, **kwargs)

    monkeypatch.setattr(LeanSession, "check", counted)
    run = _run(
        tmp_path,
        QualityRequest(max_absolute_loss=loss, time_limit_seconds=30),
        classical_time_limit_seconds=solver_limit,
        reduction_policy=replace(
            default_reduction_policy(12), max_end_to_end_runtime_seconds=run_limit
        ),
    )
    assert len(verifications) == len(solver_calls) == 1
    report = run.result["metrics"]["certification"]
    assert report["adopted"] is adopt
    assert report["verification_status"] == (
        "verified" if adopt else "insufficient_bound"
    )
    assert report["solver_time_limited"]
    assert report["solver_terminal_reason"] == "classical_solver_time_limited"
    assert Fraction(report["gap"]) == Fraction(report["upper_bound"]) - Fraction(
        report["lower_bound"]
    )
    name = "certificate.json"
    data = (run.run_directory / name).read_bytes()
    assert report["certificate_bytes"] == len(data)
    assert {
        file for file in run.manifest["files"] if file.startswith("certificate")
    } == {name}
    with LeanSession(project) as replay:
        assert replay.check(json.loads(data))["accepted"] is adopt
    assert report["certificate_reference"] == run.manifest["files"][name]
    if adopt:
        body = json.loads(data)
        witness = report["witness"]
        assert witness["asset_ids"] == body["assets"]
        assert list(map(Fraction, witness["x"])) == list(map(Fraction, body["x"]))
        assert witness["delta"] == list(map(Fraction, body["delta"]))
        assert sum(map(Fraction, witness["x"])) == 1
        assert run.result["classical_result"]["is_time_limited"]
        assert not run.result["classical_result"]["is_optimal"]
        assert (
            run.result["run_result"]["terminal_reason"]
            == report["solver_terminal_reason"]
        )
    else:
        assert "witness" not in report and run.result["classical_result"] is None
        assert "threshold not established" in report["diagnostic"].lower()
    catalog = tmp_path / "catalog.js"
    assert write_catalog(tmp_path, catalog) == (1, [])
    assert report["certificate_reference"] in catalog.read_text(encoding="ascii")
    (run.run_directory / name).write_bytes(b"{}")
    with pytest.raises(ExperimentArtifactError, match="certificate.json"):
        load_experiment_run(run.run_directory)
