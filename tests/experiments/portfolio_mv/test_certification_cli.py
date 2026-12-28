"""Portfolio certification CLI contracts without solver or verifier calls."""

import sys
from fractions import Fraction
from unittest.mock import Mock

import pytest

from qreduce.experiments.portfolio_mv import __main__ as cli
from qreduce.experiments.portfolio_mv import execution
from qreduce.experiments.portfolio_mv.certification.quality import QualityRequest
from qreduce.status import RunStatus

BASE = "--run-id test --max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing"
BOUNDED = "--max-absolute-loss 0.0001"


@pytest.fixture
def runner(monkeypatch):
    runner = Mock()
    runner.return_value.run_directory = "test"
    runner.return_value.result.run_result.run_status = RunStatus.SUCCESS
    runner.return_value.result.metrics = {
        "certification": {"verification_status": "verified", "adopted": True}
    }
    monkeypatch.setattr(execution, "run_portfolio_experiment", runner)
    return runner


def invoke(monkeypatch, options, prefix=BASE):
    monkeypatch.setattr(sys, "argv", ["portfolio_mv", *prefix.split(), *options.split()])
    return cli.main()


def test_default_omits_certification(runner, monkeypatch, capsys):
    assert invoke(monkeypatch, "") == 0
    assert "certification" not in runner.call_args.kwargs
    assert not capsys.readouterr().err


@pytest.mark.parametrize("options", ["", "--certification-time-limit-seconds 0"])
def test_bounded_defaults_and_no_extra_cap(runner, monkeypatch, options):
    assert invoke(monkeypatch, f"{BOUNDED} {options}") == 0
    request = runner.call_args.kwargs["certification"]
    assert request.max_absolute_loss == "0.0001"
    assert request.allowed_absolute_loss == Fraction(1, 10000)
    assert request.time_limit_seconds is None


@pytest.mark.parametrize("loss", ["0.10000000000000000000100", "1e-500"])
def test_bounded_preserves_decimal_and_time_cap(runner, monkeypatch, loss):
    assert invoke(monkeypatch, f"--max-absolute-loss {loss} --certification-time-limit-seconds 2.5") == 0
    assert runner.call_args.kwargs["certification"] == QualityRequest(
        max_absolute_loss=loss, time_limit_seconds=2.5,
    )


def test_certification_time_limit_requires_threshold(runner, monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc:
        invoke(monkeypatch, "--certification-time-limit-seconds 0")
    assert exc.value.code == 2
    assert "requires --max-absolute-loss" in capsys.readouterr().err
    runner.assert_not_called()


@pytest.mark.parametrize(("flag", "value"), [
    ("--certification-mode", "certified_bounded"),
    ("--certification-target", "domain"),
    ("--certification-policy", "strict"),
    ("--uncertified-exclusion-policy", "restore_uncertified"),
])
def test_removed_flags_are_rejected(runner, monkeypatch, flag, value, capsys):
    with pytest.raises(SystemExit) as exc:
        invoke(monkeypatch, f"{BOUNDED} {flag} {value}")
    assert exc.value.code == 2
    assert f"unrecognized arguments: {flag}" in capsys.readouterr().err
    runner.assert_not_called()


@pytest.mark.parametrize("options", [
    *(f"--max-absolute-loss {v}" for v in ("0", "-0.00", "-1", "nan", "inf", "invalid")),
    f"{BOUNDED} --max-reduction-rounds 0", f"{BOUNDED} --max-reduction-rounds 2",
    f"{BOUNDED} --recovery-policy-on-infeasible retry_with_larger_domain --max-recovery-attempts 1",
    f"{BOUNDED} --mis-solver-id aws_braket_hybrid",
    f"{BOUNDED} --model-export", f"{BOUNDED} --model-export-path residual.lp",
    *(f"{BOUNDED} --certification-time-limit-seconds {v}" for v in ("-1", "nan", "inf")),
])
def test_invalid_requests_never_run(runner, monkeypatch, options):
    with pytest.raises(SystemExit) as exc:
        invoke(monkeypatch, options)
    assert exc.value.code == 2
    runner.assert_not_called()


@pytest.mark.parametrize("prefix", [
    "--action recover --provider ibm --run-id test",
    "--action recover --provider pasqal --pasqal-reference test",
    "--action preflight --mis-solver-id aws_braket_hybrid",
])
def test_unsupported_actions_reject_certification(runner, monkeypatch, prefix, capsys):
    with pytest.raises(SystemExit) as exc:
        invoke(monkeypatch, BOUNDED, prefix)
    assert exc.value.code == 2
    assert "unrecognized arguments: --max-absolute-loss" in capsys.readouterr().err
    runner.assert_not_called()


@pytest.mark.parametrize(("adopted", "status", "exit_code"), [
    (True, "verified", 0), (False, "insufficient_bound", 1),
])
def test_reports_decision_and_details(runner, monkeypatch, capsys, adopted, status, exit_code):
    runner.return_value.result.metrics["certification"] = {
        "verification_status": status, "adopted": adopted,
        "upper_bound": "1/3", "lower_bound": "0", "gap": "1/3",
        "max_absolute_loss": "0.5" if adopted else "0.1",
        "diagnostic": None if adopted else "Requested threshold not established",
        "certificate_reference": "digest", "solver_terminal_reason": "time_limit",
    }
    assert invoke(monkeypatch, BOUNDED) == exit_code
    output = capsys.readouterr()
    assert output.out == "test\n"
    assert f"verification_status={status}" in output.err
    assert f"adopted={str(adopted).lower()}" in output.err
    assert "adoption_action" not in output.err
    for field in ("upper_bound", "lower_bound", "gap", "max_absolute_loss", "certificate_reference", "solver_terminal_reason"):
        assert f"{field}={runner.return_value.result.metrics['certification'][field]}" in output.err
    assert ("diagnostic=Requested threshold not established" in output.err) is not adopted


def test_failed_run_is_not_success(runner, monkeypatch):
    runner.return_value.result.run_result.run_status = RunStatus.FAILED
    assert invoke(monkeypatch, BOUNDED) == 1


def test_missing_certification_is_not_success(runner, monkeypatch, capsys):
    runner.return_value.result.metrics = {}
    assert invoke(monkeypatch, BOUNDED) == 1
    assert "missing certification" in capsys.readouterr().err


@pytest.mark.parametrize("adopted", [None, "false", 1])
def test_non_boolean_adoption_is_not_success(runner, monkeypatch, capsys, adopted):
    runner.return_value.result.metrics["certification"]["adopted"] = adopted
    assert invoke(monkeypatch, BOUNDED) == 1
    assert "missing certification result or adoption decision" in capsys.readouterr().err