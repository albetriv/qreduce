"""Portfolio MV local IBM QAOA configuration."""

import pytest

from qreduce.experiments.portfolio_mv.__main__ import _build_parser, _validate_args
from qreduce.experiments.portfolio_mv.inputs import build_synthetic_portfolio_inputs


def test_local_defaults_and_overrides():
    default = build_synthetic_portfolio_inputs("default", mis_solver_id="ibm_local_simulator")
    assert default.config.mis_execution.provider_parameters == {
        "shots": 100, "qaoa_reps": 2, "qaoa_maxiter": 100,
    }
    custom = build_synthetic_portfolio_inputs(
        "custom", mis_solver_id="ibm_local_simulator", ibm_shots=23, ibm_seed=5,
        ibm_qaoa_reps=3, ibm_qaoa_maxiter=40,
    )
    assert custom.config.mis_execution.provider_parameters == {
        "shots": 23, "qaoa_reps": 3, "qaoa_maxiter": 40,
    }
    assert custom.config.mis_execution.random_seed == 5


@pytest.mark.parametrize("name,value", [("ibm_qaoa_reps", 0), ("ibm_qaoa_maxiter", -1), ("ibm_qaoa_reps", True)])
def test_invalid_api_values(name, value):
    with pytest.raises(ValueError, match=name):
        build_synthetic_portfolio_inputs("invalid", mis_solver_id="ibm_local_simulator", **{name: value})


def test_cloud_unchanged_and_rejects_local_options():
    cloud = build_synthetic_portfolio_inputs("cloud", mis_solver_id="ibm_cloud_qpu", ibm_device="device")
    assert cloud.config.mis_execution.provider_parameters == {"shots": 1024}
    with pytest.raises(ValueError, match="require ibm_local_simulator"):
        build_synthetic_portfolio_inputs("cloud", mis_solver_id="ibm_cloud_qpu", ibm_device="device", ibm_qaoa_reps=2)


def test_cli_parsing_and_validation():
    parser = _build_parser()
    args = parser.parse_args(["--run-id", "test", "--mis-solver-id", "ibm_local_simulator", "--ibm-qaoa-reps", "3", "--ibm-qaoa-maxiter", "42"])
    _validate_args(parser, args)
    assert (args.ibm_qaoa_reps, args.ibm_qaoa_maxiter) == (3, 42)
    args.mis_solver_id = "local_greedy"
    with pytest.raises(SystemExit):
        _validate_args(parser, args)


def test_execution_propagates_to_runner(monkeypatch):
    from qreduce.experiments.portfolio_mv import execution

    monkeypatch.setattr(execution, "run_experiment", lambda *args, **kwargs: args[3])
    config = execution.run_portfolio_experiment(
        "test", mis_solver_id="ibm_local_simulator", ibm_qaoa_reps=4, ibm_qaoa_maxiter=25,
    )
    assert config.mis_execution.provider_parameters == {
        "shots": 100, "qaoa_reps": 4, "qaoa_maxiter": 25,
    }