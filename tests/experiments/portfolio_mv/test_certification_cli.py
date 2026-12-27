"""Portfolio certification CLI contracts without solver or verifier calls."""

import sys
from unittest.mock import Mock

import pytest

from qreduce.experiments.portfolio_mv import __main__ as cli
from qreduce.experiments.portfolio_mv.certification.quality import QualityRequest
from qreduce.status import RunStatus

BASE = "--run-id test --mis-solver-id dwave_simulated_annealing"
EXACT = "--certification-mode certified_exact"
BOUNDED = "--certification-mode certified_bounded"


@pytest.fixture
def runner(monkeypatch):
    runner = Mock()
    runner.return_value.run_directory = "test"
    runner.return_value.result.run_result.run_status = RunStatus.SUCCESS
    runner.return_value.result.metrics = {
        "certification": {"verification_status": "verified", "adoption_action": "adopt_certified"}
    }
    monkeypatch.setattr(cli, "run_portfolio_experiment", runner)
    monkeypatch.setattr(cli, "_configure_logging", Mock())
    return runner


def invoke(monkeypatch, options, prefix=BASE):
    monkeypatch.setattr(sys, "argv", ["portfolio_mv", *prefix.split(), *options.split()])
    return cli.main()


def test_default_omits_certification(runner, monkeypatch, capsys):
    assert invoke(monkeypatch, "") == 0
    assert "certification" not in runner.call_args.kwargs
    assert not capsys.readouterr().err


@pytest.mark.parametrize("options", ["", "--max-absolute-loss 0 --certification-time-limit-seconds 0"])
def test_exact_defaults_and_no_extra_cap(runner, monkeypatch, options):
    assert invoke(monkeypatch, f"{EXACT} {options}") == 0
    request = runner.call_args.kwargs["certification"]
    assert request.mode == "certified_exact"
    assert request.allowed_absolute_loss == 0
    assert request.target == "domain"
    assert request.policy == "strict"
    assert request.uncertified_exclusion_policy == "restore_uncertified"
    assert request.time_limit_seconds is None


def test_bounded_preserves_decimal_and_explicit_policy(runner, monkeypatch):
    loss = "0.10000000000000000000100"
    assert invoke(monkeypatch, (
        f"{BOUNDED} --max-absolute-loss {loss} --max-reduction-rounds 1 "
        "--certification-target solution --certification-policy best_effort "
        "--uncertified-exclusion-policy allow_heuristic --certification-time-limit-seconds 2.5"
    )) == 0
    assert runner.call_args.kwargs["certification"] == QualityRequest(
        mode="certified_bounded", target="solution", max_absolute_loss=loss,
        policy="best_effort", uncertified_exclusion_policy="allow_heuristic", time_limit_seconds=2.5,
    )


@pytest.mark.parametrize("options", [
    "--certification-target domain", "--certification-policy strict", "--max-absolute-loss 0",
    "--uncertified-exclusion-policy restore_uncertified", "--certification-time-limit-seconds 0",
    "--certification-mode heuristic", BOUNDED,
    *(f"{BOUNDED} --max-absolute-loss {v}" for v in ("0", "-1", "nan", "inf", "invalid")),
    f"{EXACT} --max-absolute-loss 1e-500", f"{EXACT} --uncertified-exclusion-policy allow_heuristic",
    f"{EXACT} --max-reduction-rounds 0", f"{EXACT} --max-reduction-rounds 2",
    f"{EXACT} --model-export", f"{EXACT} --model-export --model-export-path residual.lp",
    *(f"{EXACT} --certification-time-limit-seconds {v}" for v in ("-1", "nan", "inf")),
])
def test_invalid_requests_never_run(runner, monkeypatch, options):
    with pytest.raises(SystemExit) as exc:
        invoke(monkeypatch, options)
    assert exc.value.code == 2
    runner.assert_not_called()


@pytest.mark.parametrize("prefix", [
    "recover-ibm --run-id test", "recover-pasqal --reference test",
    "braket preflight --asset-count 12 --run-id test --device-arn test --region test --remote-runtime-seconds 1",
    "braket ptf12 preflight --run-id test --device-arn test --region test --remote-runtime-seconds 1",
])
def test_unsupported_subcommands_reject_certification(runner, monkeypatch, prefix, capsys):
    with pytest.raises(SystemExit) as exc:
        invoke(monkeypatch, EXACT, prefix)
    assert exc.value.code == 2
    assert "unrecognized arguments: --certification-mode" in capsys.readouterr().err
    runner.assert_not_called()


@pytest.mark.parametrize(("action", "exit_code"), [("fail", 1), ("restore_original", 0)])
def test_reports_decision_separately_from_verification(runner, monkeypatch, capsys, action, exit_code):
    runner.return_value.result.metrics["certification"] = {
        "verification_status": "verifier_unavailable", "adoption_action": action,
    }
    assert invoke(monkeypatch, EXACT) == exit_code
    output = capsys.readouterr()
    assert output.out == "test\n"
    assert "verifier_unavailable" in output.err
    assert f"adoption_action={action}" in output.err


def test_failed_run_is_not_success(runner, monkeypatch):
    runner.return_value.result.run_result.run_status = RunStatus.FAILED
    assert invoke(monkeypatch, EXACT) == 1


def test_missing_certification_is_not_success(runner, monkeypatch, capsys):
    runner.return_value.result.metrics = {}
    assert invoke(monkeypatch, EXACT) == 1
    assert "missing certification" in capsys.readouterr().err