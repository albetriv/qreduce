"""Verify the generic Braket CLI and its per-round binding without network access."""

import json
from dataclasses import replace

import pytest

from qreduce.experiments import workflow_rounds
from qreduce.experiments.artifacts import load_experiment_run
from qreduce.experiments.portfolio_mv import __main__ as cli
from qreduce.experiments.portfolio_mv import braket
from qreduce.solving.mwis.aws_braket_backend import SV1_ARN
from qreduce.status import (
    AdoptionStatus,
    ClassicalSolverStatus,
    PostcheckStatus,
    RunStatus,
    TerminalReason,
)


@pytest.fixture
def invoke(monkeypatch, tmp_path):
    args = [
        "--run-id", "custom_20", "--output-root", str(tmp_path),
        "--asset-count", "20", "--risk-aversion", "0.25", "--generation-seed", "41",
        "--observation-count", "240", "--lower-bound", "0.03", "--upper-bound", "0.5",
        "--min-selected-assets", "3", "--max-selected-assets", "7", "--correlation-threshold", "1",
        "--max-reduction-rounds", "3", "--candidate-domain-max-items", "12",
        "--max-end-to-end-runtime-seconds", "0", "--classical-solver-id", "scip",
        "--braket-device-arn", SV1_ARN, "--braket-region", "us-east-1", "--braket-remote-runtime-seconds", "600",
        "--braket-local-wait-seconds", "180", "--braket-reps", "1", "--braket-max-evaluations", "4",
        "--braket-evaluation-shots", "8", "--braket-final-shots", "32",
    ]

    def run(action, *extra):
        selectors = (
            ["--mis-solver-id", "aws_braket_hybrid"]
            if action in {"run", "preflight"}
            else ["--provider", "braket"]
        )
        if action == "preflight":
            options = args[4:]
        elif action == "cancel":
            options = [*args[:4], *args[args.index("--braket-device-arn"):args.index("--braket-local-wait-seconds")]]
        else:
            options = args
        argv = ["--action", action, *selectors, *options, *extra]
        monkeypatch.setattr("sys.argv", ["portfolio_mv", *argv])
        monkeypatch.setattr("sys.orig_argv", [
            "python", "-m", "qreduce.experiments.portfolio_mv", *argv,
        ])
        return cli.main()

    return run


@pytest.fixture
def transport(monkeypatch):
    prefix = "arn:aws:braket:us-east-1:123456789012:"
    submissions = {}
    calls = []

    class Client:
        def __init__(self, options):
            self.options = options
            self.round = options.journal_path.name
            self.arn = prefix + "job/" + options.job_name

        def preflight(self, *, qubit_count, shots):
            assert shots == (8, 32)
            calls.append(("preflight", self.round, qubit_count))
            return {"device_type": "SIMULATOR"}

        def submit(self, payload):
            assert self.round not in submissions
            submissions[self.round] = payload
            return self.arn

        def recover(self, *, payload=None):
            calls.append(("recover", self.round))
            if self.round not in submissions:
                return None
            if payload is not None:
                assert payload == submissions[self.round]
            return self.arn

        def cancel(self, arn):
            assert arn == self.arn
            calls.append(("cancel", self.round))
            return "CANCELLING"

        def state(self, arn):
            assert arn == self.arn
            return "COMPLETED"

        def describe_job(self, arn):
            return {"job_state": "COMPLETED", "device_arn": SV1_ARN, "device_type": "SIMULATOR"}

        def result(self, arn):
            payload = submissions[self.round]
            initial = payload["config"]["initial_parameters"]
            return {
                "schema_version": 1, "device_arn": SV1_ARN,
                "evaluations": [{"parameters": initial, "objective": -1.0, "shots": 8,
                                 "task_arn": prefix + "quantum-task/iteration"}],
                "best_parameters": initial, "best_objective": -1.0,
                "optimizer_success": False, "optimizer_message": "fake",
                "final_counts": {"1" * len(payload["qubo"]["linear"]): 32}, "final_shots": 32,
                "final_task_arn": prefix + "quantum-task/final",
            }

    monkeypatch.setattr(braket, "BraketJobClient", Client)
    return submissions, calls


def test_preflight_validates_the_actual_problem(invoke, transport, tmp_path, capsys):
    submissions, calls = transport
    assert invoke("preflight") == 0
    report = json.loads(capsys.readouterr().out)
    assert report["asset_count"] == report["first_round_qubit_count"] == 20
    assert report["max_reduction_rounds"] == report["max_jobs"] == 3
    assert report["classical_solver_id"] == "scip"
    assert calls == [("preflight", "round-0.sqlite3", 20)]
    assert not list(tmp_path.iterdir())
    with pytest.raises(SystemExit) as exc:
        invoke("run")
    assert exc.value.code == 2
    assert "--confirm-remote-submit" in capsys.readouterr().err
    assert not submissions


@pytest.mark.parametrize("action", ["preflight", "run", "recover"])
def test_configurable_braket_rejects_removed_generator_option(invoke, monkeypatch, capsys, action):
    def unexpected_call(*args, **kwargs):
        pytest.fail("Generation or Braket backend invoked for a removed option")

    monkeypatch.setattr(braket, "BraketJobClient", unexpected_call)
    monkeypatch.setattr(braket, "build_synthetic_portfolio_inputs", unexpected_call)
    with pytest.raises(SystemExit) as exc:
        invoke(action, "--data-generator-version", "3")
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert "unrecognized arguments: --data-generator-version 3" in error


def test_submit_and_recover_use_configured_inputs(invoke, transport, tmp_path, capsys):
    pytest.importorskip("pyscipopt")
    pytest.importorskip("braket")
    pytest.importorskip("boto3")
    submissions, calls = transport
    assert invoke("run", "--confirm-remote-submit") == 0
    saved = load_experiment_run(tmp_path / "custom_20")
    assert {"command_line.txt", "ui_favorite.json"} <= saved.manifest["files"].keys()
    command = (saved.run_directory / "command_line.txt").read_text()
    assert "--action run" in command and "--confirm-remote-submit" in command
    entry, = json.loads((saved.run_directory / "ui_favorite.json").read_text())["entries"]
    assert "--action preflight" in entry["command"] and "--confirm-remote-submit" not in entry["command"]
    assert entry["fields"]["braketDevice"] == "sv1"
    assert "braketBudgetConfirmed" not in entry["fields"]
    assert len(saved.problem["asset_ids"]) == 20
    from qreduce.experiments.portfolio_mv.generator import default_generation_policy

    expected_generation = default_generation_policy(20, random_seed=41, observation_count=240)
    assert saved.experiment_metadata["generation_policy"] == expected_generation.to_dict()
    assert saved.problem["risk_aversion"] == 0.25
    assert saved.problem["min_selected_assets"] == 3
    assert saved.problem["max_selected_assets"] == 7
    assert saved.config["reduction"]["max_reduction_rounds"] == 3
    assert saved.config["classical_solve"]["classical_solver_id"] == "scip"
    assert len(submissions["round-0.sqlite3"]["qubo"]["linear"]) == 20
    assert invoke("recover", "--classical-solver-id", "cplex") == 1
    assert "different configuration" in capsys.readouterr().err
    assert len(calls) == 1
    assert invoke("recover", "--braket-local-wait-seconds", "200", "--braket-publish-run-id", "recovered") == 0
    recovered = load_experiment_run(tmp_path / "recovered")
    assert "command_line.txt" in recovered.manifest["files"]
    assert "ui_favorite.json" not in recovered.manifest["files"]
    assert recovered.experiment_metadata["problem_identity"] == saved.experiment_metadata["problem_identity"]
    assert calls[-1] == ("recover", "round-0.sqlite3")
    assert invoke("cancel", "--braket-round-index", "0") == 0
    assert calls[-1] == ("cancel", "round-0.sqlite3")


def test_multiple_rounds_have_separate_jobs_and_recover_never_submits(
    invoke, transport, tmp_path, monkeypatch,
):
    pytest.importorskip("pyscipopt")
    pytest.importorskip("braket")
    pytest.importorskip("boto3")
    submissions, calls = transport
    original = workflow_rounds._apply_proposal

    def force_continuation(problem, original_problem, adapter, config, proposal, *args, **kwargs):
        result = original(problem, original_problem, adapter, config, proposal, *args, **kwargs)
        # Emulate an infeasible first residual solve with a valid fixing manifest.
        if proposal.config.round_index == 0:
            assert result.fixing_manifest is not None
            assert result.classical_result is not None
            terminal = TerminalReason.CLASSICAL_SOLVER_INFEASIBLE
            result = replace(
                result,
                run_result=replace(
                    result.run_result, run_status=RunStatus.FAILED,
                    classical_solver_status=ClassicalSolverStatus.INFEASIBLE,
                    postcheck_status=PostcheckStatus.NOT_RUN,
                    adoption_status=AdoptionStatus.NOT_ADOPTED, terminal_reason=terminal,
                ),
                classical_result=replace(
                    result.classical_result,
                    classical_solver_status=ClassicalSolverStatus.INFEASIBLE,
                    terminal_reason=terminal, solver_claimed_feasible=False,
                    is_optimal=False, is_time_limited=False, variable_values={},
                    objective_value=None, best_bound=None, gap=None,
                ),
                postcheck_result=None,
            )
        return result

    monkeypatch.setattr(workflow_rounds, "_apply_proposal", force_continuation)
    policy = ("--recovery-policy-on-infeasible", "retry_with_larger_domain")
    assert invoke("run", *policy, "--confirm-remote-submit") == 0
    assert list(submissions) == ["round-0.sqlite3", "round-1.sqlite3"]
    assert calls == [("preflight", "round-0.sqlite3", 20), ("preflight", "round-1.sqlite3", 12)]
    manifest = json.loads((tmp_path / "custom_20" / "run_manifest.json").read_text())
    jobs = manifest["aws_braket_rounds"]
    assert [job["round_index"] for job in jobs] == [0, 1]
    assert jobs[0]["job_arn"] != jobs[1]["job_arn"]

    assert invoke("recover", *policy) == 0
    assert calls[-2:] == [("recover", "round-0.sqlite3"), ("recover", "round-1.sqlite3")]
    del submissions["round-1.sqlite3"]
    assert invoke("recover", *policy, "--braket-publish-run-id", "missing_round") == 1
    assert calls[-2:] == [("recover", "round-0.sqlite3"), ("recover", "round-1.sqlite3")]
    assert list(submissions) == ["round-0.sqlite3"]