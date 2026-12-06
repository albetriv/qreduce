"""End-to-end CLI coverage for the optional IBM Aer integration."""

import json
import subprocess
import sys

import pytest


@pytest.mark.parametrize("experiment", ["portfolio_mv", "portfolio_sr"])
def test_ibm_local_cli_end_to_end(experiment, tmp_path):
    pytest.importorskip("qiskit")
    pytest.importorskip("qiskit_aer")
    pytest.importorskip("pyscipopt")
    output = tmp_path / "runs"
    module = f"qreduce.experiments.{experiment}"
    args = [
        "--asset-count", "6", "--min-selected-assets", "1",
        "--max-selected-assets", "2", "--max-reduction-rounds", "1",
        "--mis-solver-id", "ibm_local_simulator",
    ]
    result = subprocess.run(
        [sys.executable, "-m", module, "--run-id", "aer", "--output-root", str(output), "--ibm-shots", "23", "--ibm-seed", "123", *args],
        capture_output=True, text=True, timeout=90, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    round_result = json.loads((output / "aer" / "round_00_result.json").read_text())
    execution = round_result["mis_execution_result"]
    assert execution["completion_status"] == "completed"
    assert execution["effective_provider_id"] == "ibm"
    assert execution["effective_backend_id"] == "local_simulator"
    assert execution["effective_execution_parameters"]["shots"] == 23
    assert execution["effective_execution_parameters"]["seed_simulator"] == 123
    assert execution["samples"]
    config = json.loads((output / "aer" / "config_used.json").read_text())
    assert config["mis_execution"]["provider_parameters"]["shots"] == 23
    assert sum(sample["occurrence_count"] for sample in execution["samples"]) == 23
    assert round_result["classical_result"] is not None
    run_result = json.loads((output / "aer" / "run_result.json").read_text())["run_result"]
    assert run_result["run_status"] == "success"
    assert run_result["terminal_reason"] is None


@pytest.mark.parametrize("experiment", ["portfolio_mv", "portfolio_sr"])
@pytest.mark.parametrize("options,diagnostic", [
    (["--ibm-shots", "0"], "ibm_shots must be an integer between 1 and 100000"),
    (["--ibm-shots", "100001"], "ibm_shots must be an integer between 1 and 100000"),
    (["--ibm-seed", "-1"], "ibm_seed must be an integer between 0 and 4294967295"),
    (["--ibm-seed", "4294967296"], "ibm_seed must be an integer between 0 and 4294967295"),
    (["--ibm-shots", "1.5"], "argument --ibm-shots: invalid int value: '1.5'"),
])
def test_ibm_cli_rejects_invalid_options(experiment, options, diagnostic, tmp_path):
    module = f"qreduce.experiments.{experiment}"
    output = tmp_path / "runs"
    args = ["--run-id", "invalid", "--output-root", str(output), "--mis-solver-id", "ibm_local_simulator"]
    result = subprocess.run([sys.executable, "-m", module, *args, *options],
                            capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 2, result.stdout + result.stderr
    assert f"error: {diagnostic}" in result.stderr
    assert "Traceback" not in result.stderr
    assert not output.exists()


@pytest.mark.parametrize("experiment", ["portfolio_mv", "portfolio_sr"])
def test_ibm_cli_rejects_options_for_other_solvers(experiment):
    module = f"qreduce.experiments.{experiment}"
    args = ["--run-id", "invalid", "--ibm-seed", "0", "--mis-solver-id", "dwave_simulated_annealing"]
    result = subprocess.run([sys.executable, "-m", module, *args],
                            capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode != 0
    assert "require ibm_local_simulator" in result.stderr


@pytest.mark.parametrize("shots", [1, 100000])
@pytest.mark.parametrize("seed", [0, 4294967295])
def test_ibm_api_accepts_option_boundaries(shots, seed):
    from qreduce.experiments.ibm_options import validate_ibm_options

    validate_ibm_options("ibm_local_simulator", shots, seed)


@pytest.mark.parametrize("shots,seed", [(100001, None), (True, None), (1.5, None), (None, False), (None, -1)])
def test_ibm_api_options_validation(shots, seed):
    from qreduce.experiments.ibm_options import validate_ibm_options

    with pytest.raises(ValueError):
        validate_ibm_options("ibm_local_simulator", shots, seed)
