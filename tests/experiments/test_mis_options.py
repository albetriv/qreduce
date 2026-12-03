"""Experiment surfaces keep sampling budget and processing limit independent."""

import json
import subprocess
import sys

import pytest

from qreduce.experiments.portfolio_mv.inputs import build_synthetic_portfolio_inputs
from qreduce.experiments.ui_favorite import favorite_from_command


@pytest.mark.parametrize("limit", [None, 2])
def test_mv_resolves_sampling_budget_and_processing_cap_separately(limit):
    options = build_synthetic_portfolio_inputs(
        "reads", mis_solver_id="dwave_simulated_annealing", mis_num_reads=7,
        max_distinct_samples=limit,
    ).config.mis_execution
    assert options.provider_parameters["num_reads"] == 7
    assert options.max_distinct_samples == (7 if limit is None else 2)


@pytest.mark.parametrize("limit", [True, 0, -1, 1.5])
def test_api_rejects_non_positive_or_non_integral_processing_cap(limit):
    with pytest.raises(ValueError, match="positive integer"):
        build_synthetic_portfolio_inputs(
            "invalid", mis_solver_id="dwave_simulated_annealing", max_distinct_samples=limit,
        )


@pytest.mark.parametrize(("module", "flags"), [
    ("portfolio_mv", []),
    ("portfolio_sr", []),
    ("facility_location.run", ["not-read.txt", "--rounds", "1"]),
])
def test_active_cli_requires_explicit_solver(module, flags):
    result = subprocess.run(
        [sys.executable, "-m", f"qreduce.experiments.{module}", "--run-id", "missing", *flags],
        capture_output=True, text=True, timeout=15, check=False,
    )
    assert result.returncode == 2, result.stderr
    assert "required when reduction is active" in result.stderr


def test_classical_cli_publishes_null_mis_configuration(tmp_path):
    pytest.importorskip("pyscipopt")
    result = subprocess.run(
        [sys.executable, "-m", "qreduce.experiments.portfolio_mv", "--run-id", "classical",
         "--asset-count", "6", "--max-reduction-rounds", "0", "--output-root", str(tmp_path)],
        capture_output=True, text=True, timeout=20, check=False,
    )
    assert result.returncode == 0, result.stderr
    config = json.loads((tmp_path / "classical" / "config_used.json").read_text())
    assert config["mis_solver_id"] is None
    assert config["mis_execution"] is None


def test_processing_limit_roundtrips_into_favorite_fields():
    archive = favorite_from_command(
        "python -m qreduce.experiments.portfolio_sr --run-id sample "
        "--mis-solver-id dwave_simulated_annealing --mis-num-reads 8 --max-distinct-samples 2"
    )
    fields = archive["entries"][0]["fields"]
    assert fields["maxDistinctSamples"] == "2"
    assert fields["misNumReads"] == "8"