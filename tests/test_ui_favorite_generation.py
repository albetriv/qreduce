import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from qreduce.experiments.ui_favorite import favorite_from_command

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("family", "command", "expected"),
    [
        (
            "portfolio_mv",
            "poetry run python -m qreduce.experiments.portfolio_mv --run-id 'my run' --asset-count=12 --max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing --mis-embedding-profile pegasus_p16 --mis-chain-strength 2",
            {"assetCount": "12", "chainStrengthMode": "manual"},
        ),
        (
            "portfolio_mv",
            "python -m qreduce.experiments.portfolio_mv --run-id qpu --mis-solver-id ibm_cloud_qpu --ibm-device device --ibm-qaoa-reps 3 --ibm-qaoa-maxiter=12",
            {"ibmQaoaReps": "3", "ibmQaoaMaxiter": "12"},
        ),
        (
            "portfolio_sr",
            "python -m qreduce.experiments.portfolio_sr --run-id sr --explicit-tickers AAPL,MSFT --max-selected-assets 2 --mis-solver-id dwave_simulated_annealing",
            {"selectionMode": "explicit", "maxPositions": "2"},
        ),
        (
            "facility_location",
            "python3 -m qreduce.experiments.facility_location.run 'path with spaces.txt' --run-id f --protect-all --rounds 1 --mis-solver dwave_simulated_annealing --mis-num-reads 32",
            {"instancePath": "path with spaces.txt", "protectAll": True, "numReads": "32"},
        ),
    ],
)
def test_archive_imports_in_actual_ui(family, command, expected):
    if not shutil.which("node") or not (ROOT / "node_modules" / "jsdom").exists():
        pytest.skip("Node.js and jsdom are required for UI integration")
    archive = favorite_from_command(command)
    assert archive["family"] == family
    assert archive["entries"][0]["fields"].items() >= expected.items()
    script = r"""
const fs = require('fs'), {JSDOM} = require('jsdom');
const archive = JSON.parse(fs.readFileSync(0, 'utf8')), family = archive.family;
const root = process.cwd() + '/uix/';
const dom = new JSDOM(fs.readFileSync(root + 'experiment_' + family + '.html', 'utf8'), {url:'http://localhost',runScripts:'outside-only'});
const w = dom.window;
w.eval(fs.readFileSync(root + 'assets/common.js','utf8'));
w.eval(fs.readFileSync(root + 'assets/solver_info.js','utf8'));
if (family === 'portfolio_sr') [...w.document.querySelectorAll('script:not([src])')].filter(s => s.textContent.includes('DOMContentLoaded')).forEach(s => w.eval(s.textContent));
else w.eval(fs.readFileSync(root + 'assets/' + family + '.js','utf8'));
w.document.dispatchEvent(new w.Event('DOMContentLoaded'));
const file = new w.File([JSON.stringify(archive)], 'favorite.json', {type:'application/json'});
const input = w.document.getElementById('favoritesFile');
Object.defineProperty(input, 'files', {value:[file]});
input.dispatchEvent(new w.Event('change'));
setTimeout(() => {
  const msg = w.document.getElementById('favoritesMessage').textContent;
  if (!msg.includes('Importati 1')) { console.error(msg); process.exitCode=1; }
  const list = w.document.getElementById('favoritesList');
  list.value = archive.entries[0].name;
  list.dispatchEvent(new w.Event('change'));
  w.document.getElementById('loadFavorite').click();
  for (const [id, value] of Object.entries(archive.entries[0].fields)) {
    const field = w.document.getElementById(id);
    if ((field.type === 'checkbox' ? field.checked : field.value) !== value) {
      console.error('restore mismatch', id); process.exitCode=1;
    }
  }
  dom.window.close();
}, 100);
"""
    subprocess.run(
        ["node", "-e", script],
        cwd=ROOT,
        input=json.dumps(archive),
        text=True,
        check=True,
    )


@pytest.mark.parametrize(
    "suffix",
    [
        "--unknown x",
        "--run-id again",
        "--asset-count",
        "--mis-solver-id unknown",
        "--graph-edge-mode invalid",
        "--model-export=true",
    ],
)
def test_rejects_unrepresentable_options(suffix):
    with pytest.raises(ValueError):
        favorite_from_command(
            "python -m qreduce.experiments.portfolio_mv --run-id x " + suffix
        )


def test_cli_writes_json(tmp_path):
    out = tmp_path / "favorite.json"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "qreduce.experiments.ui_favorite",
            "-o",
            str(out),
            "python -m qreduce.experiments.portfolio_sr --run-id example --max-reduction-rounds 0",
        ],
        check=True,
    )
    assert json.loads(out.read_text())["entries"][0]["name"] == "example"


def test_facility_runtime_generates_current_favorite_field():
    archive = favorite_from_command(
        "python -m qreduce.experiments.facility_location.run instance.txt "
        "--run-id example --max-end-to-end-runtime-seconds 12"
    )
    fields = archive["entries"][0]["fields"]
    assert fields["maxEndToEndRuntime"] == "12"
    assert "budget" not in fields


def test_facility_rejects_removed_runtime_option():
    with pytest.raises(ValueError, match="Option not supported by the UI: --budget"):
        favorite_from_command(
            "python -m qreduce.experiments.facility_location.run instance.txt "
            "--run-id example --budget 1"
        )


@pytest.mark.parametrize("solver,options", [
    ("dwave_simulated_annealing", ""),
    ("ibm_local_simulator", ""),
    ("ibm_cloud_qpu", "--ibm-device device"),
])
def test_mv_qaoa_defaults_are_empty_for_historical_favorites(solver, options):
    archive = favorite_from_command(
        "python -m qreduce.experiments.portfolio_mv --run-id historical "
        f"--mis-solver-id {solver} {options}"
    )
    fields = archive["entries"][0]["fields"]
    assert fields["ibmQaoaReps"] == ""
    assert fields["ibmQaoaMaxiter"] == ""


@pytest.mark.parametrize("solver,options", [
    ("ibm_local_simulator", ""),
    ("ibm_cloud_qpu", "--ibm-device device"),
])
def test_mv_qaoa_flags_map_to_favorite_fields(solver, options):
    archive = favorite_from_command(
        "python -m qreduce.experiments.portfolio_mv --run-id variational "
        f"--mis-solver-id {solver} {options} --ibm-qaoa-reps=4 --ibm-qaoa-maxiter 25"
    )
    fields = archive["entries"][0]["fields"]
    assert fields["ibmQaoaReps"] == "4"
    assert fields["ibmQaoaMaxiter"] == "25"


@pytest.mark.parametrize("flag", ["ibm-qaoa-reps", "ibm-qaoa-maxiter"])
@pytest.mark.parametrize("family,arguments", [
    ("portfolio_sr", ""),
    ("facility_location.run", "instance.txt"),
])
def test_qaoa_flags_are_mv_only(flag, family, arguments):
    with pytest.raises(ValueError, match="Option not supported by the UI"):
        favorite_from_command(
            f"python -m qreduce.experiments.{family} {arguments} --run-id test "
            f"--{flag} 2"
        )


@pytest.mark.parametrize("flag", ["ibm-qaoa-reps", "ibm-qaoa-maxiter"])
def test_mv_qaoa_flags_require_ibm_solver(flag):
    with pytest.raises(ValueError, match="IBM options require an IBM solver"):
        favorite_from_command(
            f"python -m qreduce.experiments.portfolio_mv --run-id test --mis-solver-id dwave_simulated_annealing --{flag} 2"
        )


def test_historical_cloud_favorite_with_depth_does_not_invent_budget():
    archive = favorite_from_command(
        "python -m qreduce.experiments.portfolio_mv --run-id historical "
        "--mis-solver-id ibm_cloud_qpu --ibm-device device --ibm-qaoa-reps 3"
    )
    fields = archive["entries"][0]["fields"]
    assert fields["ibmQaoaReps"] == "3"
    assert fields["ibmQaoaMaxiter"] == ""
