"""End-to-end CLI coverage for the optional IBM Aer integration."""

import json
import subprocess
import sys

import pytest


@pytest.mark.parametrize("experiment", ["portfolio_mv", "portfolio_sr", "facility_location"])
def test_ibm_local_cli_end_to_end(experiment, tmp_path):
    pytest.importorskip("qiskit")
    pytest.importorskip("qiskit_aer")
    pytest.importorskip("pyscipopt")
    output = tmp_path / "runs"
    if experiment == "facility_location":
        instance = tmp_path / "instance.txt"
        instance.write_text("3 1 20 1 20 2 20 3 10 1 2 3", encoding="utf-8")
        module = "qreduce.experiments.facility_location.run"
        args = [str(instance), "--rounds", "1", "--mis-solver", "ibm_local_simulator"]
    else:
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


@pytest.mark.parametrize("seed", ["-1", "4294967296"])
def test_facility_cli_rejects_invalid_effective_aer_seed_before_reading_instance(seed):
    result = subprocess.run(
        [sys.executable, "-m", "qreduce.experiments.facility_location.run",
         "missing-instance", "--run-id", "invalid", "--mis-solver", "ibm_local_simulator", "--seed", seed],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode != 0
    assert "error:" in result.stderr
    assert "ibm_seed must be an integer" in result.stderr
    assert "Traceback" not in result.stderr


def test_facility_api_rejects_invalid_effective_aer_seed():
    from qreduce.experiments.facility_location.run import run

    with pytest.raises(ValueError, match="ibm_seed must be an integer"):
        run("missing-instance", "invalid", mis_solver="ibm_local_simulator", seed=-1)


def test_aer_pipeline_processes_all_distinct_samples(tmp_path, monkeypatch):
    """Process all measurements and select by canonical rank, not frequency."""
    from dataclasses import replace
    from types import SimpleNamespace

    qiskit_aer = pytest.importorskip("qiskit_aer")
    pytest.importorskip("pyscipopt")
    from qreduce.experiments.facility_location import run as facility
    from qreduce.solving.mwis import ibm_local_backend

    instance = tmp_path / "instance.txt"
    instance.write_text("3 1 20 1 20 2 20 3 10 1 2 3", encoding="ascii")
    original_runner = facility.run_experiment

    def repair_runner(experiment_id, problem, adapter, config, **kwargs):
        config = replace(config, mis_execution=replace(
            config.mis_execution,
            repair_enabled=True, repair_max_iterations=3,
        ))
        return original_runner(experiment_id, problem, adapter, config, **kwargs)

    def optimized_circuit(qubo, _reps, _maxiter, _seed, shots):
        assert shots == 23
        return len(qubo.node_order), {}

    def run_aer(_self, n, **kwargs):
        assert n == 3
        assert kwargs["shots"] == 23
        # Equal capacities and overlapping profiles form a clique. The cheapest
        # facility has the greatest weight (Aer bitstring 001, canonical 100).
        counts = {"111": 12, "000": 7, "100": 2, "010": 1, "001": 1}
        return SimpleNamespace(result=lambda: SimpleNamespace(get_counts=lambda: counts))

    monkeypatch.setattr(facility, "run_experiment", repair_runner)
    monkeypatch.setattr(ibm_local_backend, "_optimize_qaoa", optimized_circuit)
    monkeypatch.setattr(qiskit_aer.AerSimulator, "run", run_aer)
    experiment = facility.run(instance, "all-samples", output_root=tmp_path, rounds=1,
                              mis_solver="ibm_local_simulator", ibm_shots=23)
    assert experiment.result.run_result.run_status.value == "success"
    result = json.loads((tmp_path / "all-samples" / "round_00_result.json").read_text())
    records = {tuple(record["raw_delta"]): record for record in result["candidate_records"]}
    assert {tuple(sample["delta"]): sample["occurrence_count"]
            for sample in result["mis_execution_result"]["samples"]} == {
        (1, 1, 1): 12, (0, 0, 0): 7, (0, 0, 1): 2, (0, 1, 0): 1, (1, 0, 0): 1,
    }
    winner = records.pop((1, 0, 0))
    assert winner["selection_status"] == "selected"
    assert winner["repair_status"] == "valid_without_repair"
    assert winner["rejection_reason"] is None
    assert winner["occurrence_count"] == 13  # Direct and repaired outcomes coalesce.
    assert records[(1, 1, 1)]["num_violated_edges_before_repair"] == 3
    assert all(record["selection_status"] == "not_selected" for record in records.values())
    assert records[(1, 1, 1)]["repair_status"] == "repaired"
    metrics = result["metrics"]
    assert metrics["effective_mis_reads"] == 23
    assert metrics["received_distinct_sample_count"] == 5
    assert metrics["processed_unique_sample_count"] == 5
    assert metrics["aggregated_candidate_count"] == 1
    assert metrics["repaired_candidate_count"] == 1


@pytest.mark.parametrize("experiment", ["portfolio_mv", "portfolio_sr", "facility_location"])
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
    args = ["--run-id", "invalid", "--output-root", str(output)]
    if experiment == "facility_location":
        module += ".run"
        args += [str(tmp_path / "missing-instance"), "--mis-solver", "ibm_local_simulator"]
    else:
        args += ["--mis-solver-id", "ibm_local_simulator"]
    result = subprocess.run([sys.executable, "-m", module, *args, *options],
                            capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 2, result.stdout + result.stderr
    assert f"error: {diagnostic}" in result.stderr
    assert "Traceback" not in result.stderr
    assert not output.exists()


@pytest.mark.parametrize("experiment", ["portfolio_mv", "portfolio_sr", "facility_location"])
def test_ibm_cli_rejects_options_for_other_solvers(experiment):
    module = f"qreduce.experiments.{experiment}"
    args = ["--run-id", "invalid", "--ibm-seed", "0"]
    if experiment == "facility_location":
        module += ".run"
        args += ["unused"]
    else:
        args += ["--mis-solver-id", "dwave_simulated_annealing"]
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
