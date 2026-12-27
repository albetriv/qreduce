"""Experiment surfaces require explicit MIS selection for reduction."""

import json
import subprocess
import sys

import pytest

from qreduce.experiments.ui_favorite import favorite_from_command


@pytest.mark.parametrize(("module", "flags"), [
    ("portfolio_mv", ["--max-reduction-rounds", "1"]),
    ("portfolio_sr", ["--max-reduction-rounds", "1"]),
    ("facility_location", ["--instance", "not-read.txt", "--max-reduction-rounds", "1"]),
    ("internal_audit", ["--instance", "not-read.txt", "--max-reduction-rounds", "1"]),
])
def test_active_cli_requires_explicit_solver(module, flags, tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", f"qreduce.experiments.{module}", "--run-id", "missing", "--output-root", str(tmp_path), *flags],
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


def test_sampling_budget_roundtrips_into_favorite_fields():
    archive = favorite_from_command(
        "python -m qreduce.experiments.portfolio_sr --run-id sample "
        "--max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing --mis-num-reads 8"
    )
    fields = archive["entries"][0]["fields"]
    assert fields["misNumReads"] == "8"