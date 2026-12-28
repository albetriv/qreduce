import json
import shutil
import subprocess
from pathlib import Path

import pytest

from qreduce.experiments.ui_favorite import favorite_from_command

ROOT = Path(__file__).resolve().parents[1]
FACILITY_INSTANCE = "data/benchmarks/or_library/capacitated_facility_location/cap41.txt"
MV_BASELINE_COMMAND = "python -m qreduce.experiments.portfolio_mv --run-id daily --max-reduction-rounds 0"
MV_SINGLE = "python -m qreduce.experiments.portfolio_mv --run-id lean --max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing"


def test_windows_certification_favorite():
    command = MV_SINGLE.replace("python", r"'D:\My Project\.venv\Scripts\python.exe'", 1)
    entry = favorite_from_command(command + " --max-absolute-loss=1e-500")["entries"][0]
    assert entry["fields"]["certificationEnabled"] is True
    assert entry["fields"]["maxAbsoluteLoss"] == "1e-500"


def test_certification_favorite():
    fields = favorite_from_command(
        MV_SINGLE + " --max-absolute-loss 0.00010000000000000001"
        " --certification-time-limit-seconds 0"
    )["entries"][0]["fields"]
    assert fields["certificationEnabled"] is True
    assert fields["maxAbsoluteLoss"] == "0.00010000000000000001"
    assert fields["certificationTimeLimitSeconds"] == "0"
    assert {name for name in fields if "certification" in name.lower()} == {
        "certificationEnabled", "certificationTimeLimitSeconds",
    }
    assert not favorite_from_command(MV_BASELINE_COMMAND)["entries"][0]["fields"]["certificationEnabled"]


@pytest.mark.parametrize("options", [
    "--max-absolute-loss 0", "--certification-time-limit-seconds 1",
    "--max-absolute-loss 1 --certification-target domain",
    "--max-absolute-loss 1 --certification-policy strict",
    "--max-absolute-loss 1 --certification-mode certified_bounded",
    "--max-absolute-loss 1 --model-export-path stale.lp",
    "--max-absolute-loss 1 --model-export",
    "--max-absolute-loss 1 --uncertified-exclusion-policy allow_heuristic",
    "--max-absolute-loss 1 --certification-time-limit-seconds inf",
])
def test_invalid_certification_favorite(options):
    with pytest.raises(ValueError):
        favorite_from_command(f"{MV_SINGLE} {options}")


BRAKET_COMMAND = (
    "poetry run python -m qreduce.experiments.portfolio_mv --action run --max-reduction-rounds 1 --mis-solver-id aws_braket_hybrid"
    " --run-id ptf_12_reduce_aws_sv1 --asset-count 12 --risk-aversion 0.1"
    " --observation-count 120 --lower-bound 0.04 --upper-bound 0.3"
    " --min-selected-assets 4 --max-selected-assets 7 --max-end-to-end-runtime-seconds 0"
    " --classical-time-limit-seconds 0 --graph-edge-mode correlation_only"
    " --correlation-threshold 0.88 --candidate-domain-min-items 1 --candidate-domain-max-items 7"
    " --target-binary-variables 3 --min-reduction-ratio 0.1 --num-source-mis-candidates 1"
    " --classical-solver-id cplex --braket-device-arn arn:aws:braket:::device/quantum-simulator/amazon/sv1"
    " --braket-region us-east-1 --braket-reps 2 --braket-max-evaluations 25 --braket-evaluation-shots 512"
    " --braket-final-shots 1024 --braket-local-wait-seconds 600 --braket-remote-runtime-seconds 600 --confirm-remote-submit"
)


@pytest.mark.parametrize(
    ("family", "command", "expected"),
    [
        ("portfolio_mv", MV_BASELINE_COMMAND, {"maxRounds": "0"}),
        (
            "portfolio_mv", MV_SINGLE + " --max-absolute-loss=1.00000000000000001e-500",
            {"certificationEnabled": True, "maxAbsoluteLoss": "1.00000000000000001e-500"},
        ),
        (
            "portfolio_mv", BRAKET_COMMAND,
            {"misSolver": "aws_braket_hybrid", "braketDevice": "sv1", "braketReps": "2"},
        ),
        (
            "portfolio_mv",
            "poetry run python -m qreduce.experiments.portfolio_mv --run-id 'my run' --asset-count=12 --max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing --mis-embedding-profile pegasus_p16 --mis-chain-strength 2",
            {"assetCount": "12", "chainStrengthMode": "manual"},
        ),
        (
            "portfolio_mv",
            "python -m qreduce.experiments.portfolio_mv --run-id qpu --max-reduction-rounds 1 --mis-solver-id ibm_cloud_qpu --ibm-device device --ibm-qaoa-reps 3 --ibm-qaoa-maxiter=12 --confirm-remote-submit",
            {"ibmQaoaReps": "3", "ibmQaoaMaxiter": "12"},
        ),
        (
            "portfolio_sr",
            "python -m qreduce.experiments.portfolio_sr --run-id sr --explicit-tickers AAPL,MSFT --max-selected-assets 2 --max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing",
            {"selectionMode": "explicit", "maxPositions": "2"},
        ),
        (
            "facility_location",
            (
                f"python3 -m qreduce.experiments.facility_location --instance {FACILITY_INSTANCE} --run-id f "
                "--protect-all --max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing "
                "--mis-num-reads 32 --mis-num-sweeps 100 --mis-embedding-profile zephyr_z12 "
                "--mis-chain-strength 1.5 --candidate-domain-max-items 20 "
                "--recovery-policy-on-infeasible retry_with_larger_domain --max-recovery-attempts 2"
            ),
            {"instancePath": FACILITY_INSTANCE, "protectAll": True, "numReads": "32", "numSweeps": "100",
             "maxItems": "20", "chainStrengthMode": "manual", "maxRecovery": "2"},
        ),
    ],
)
def test_archive_imports_in_actual_ui(family, command, expected):
    if not shutil.which("node") or subprocess.run(
        ["node", "-e", "require.resolve('jsdom')"], cwd=ROOT, capture_output=True, check=False,
    ).returncode:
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
if (family === 'facility_location') {
  const path = archive.entries[0].fields.instancePath;
  w.QReduceFacilityLocationInstances = [{path, label: path.split('/').pop(), facilities: 16}];
}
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
  if (archive.entries[0].fields.misSolver === 'aws_braket_hybrid') {
    const get = id => w.document.getElementById(id);
    if (get('copyCommand').disabled || get('braketBudgetConfirmed').checked) process.exitCode = 1;
    console.log(get('cliPreview').textContent);
  }
  dom.window.close();
}, 100);
"""
    result = subprocess.run(
        ["node", "-e", script],
        cwd=ROOT,
        input=json.dumps(archive),
        text=True,
        capture_output=True,
        check=True,
    )
    if command == BRAKET_COMMAND:
        regenerated, = favorite_from_command(result.stdout)["entries"]
        exported, = archive["entries"]
        assert regenerated["fields"] | {"runId": exported["fields"]["runId"]} == exported["fields"]
        assert "--action preflight" in result.stdout
        assert "--confirm-remote-submit" not in result.stdout + exported["command"]
        assert "braketBudgetConfirmed" not in exported["fields"]


@pytest.mark.parametrize("suffix", ["--instance-type ml.m5.xlarge", "--s3-prefix custom"])
def test_braket_rejects_options_the_ui_cannot_restore(suffix):
    with pytest.raises(ValueError, match="Option not supported"):
        favorite_from_command(f"{BRAKET_COMMAND} {suffix}")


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


@pytest.mark.parametrize("command", [MV_BASELINE_COMMAND, BRAKET_COMMAND])
def test_mv_favorite_has_no_generator_selector(command):
    entry, = favorite_from_command(command)["entries"]
    assert "dataGeneratorVersion" not in entry["fields"]
    assert "--data-generator-version" not in entry["command"]


@pytest.mark.parametrize("command", [MV_BASELINE_COMMAND, BRAKET_COMMAND])
@pytest.mark.parametrize("option", ["--data-generator-version 1", "--data-generator-version=3"])
def test_mv_favorite_rejects_removed_generator_selector(command, option):
    with pytest.raises(ValueError, match="Removed option --data-generator-version:.*cannot be reproduced"):
        favorite_from_command(f"{command} {option}")


def test_archive_is_json_serializable():
    archive = favorite_from_command(MV_BASELINE_COMMAND)
    assert json.loads(json.dumps(archive))["entries"][0]["name"] == "daily"


def test_multiline_ui_command():
    command = "poetry run python -m qreduce.experiments.internal_audit \\\n  --action run \\\n  --run-id audit \\\n  --instance 'data/my instance.txt' \\\n  --max-reduction-rounds 0"
    entry, = favorite_from_command(command)["entries"]
    assert entry["format"] == "multiline"
    assert entry["fields"]["instancePath"] == "data/my instance.txt"


def test_facility_runtime_generates_current_favorite_field():
    archive = favorite_from_command(
        "python -m qreduce.experiments.facility_location --instance instance.txt "
        "--run-id example --max-end-to-end-runtime-seconds 12"
    )
    fields = archive["entries"][0]["fields"]
    assert fields["maxEndToEndRuntime"] == "12"
    assert "budget" not in fields


@pytest.mark.parametrize("options, diagnostic", [
    ("--ibm-shots 3", "Option not supported by the UI"),
    ("--mis-num-sweeps 5", "requires active reduction"),
    ("--max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing --mis-chain-strength 2",
     "chain_strength requires active reduction"),
])
def test_facility_favorite_rejects_invalid_mis_options(options, diagnostic):
    with pytest.raises(ValueError, match=diagnostic):
        favorite_from_command(
            "python -m qreduce.experiments.facility_location --instance instance.txt "
            f"--run-id example {options}"
        )


@pytest.mark.parametrize("solver,options", [
    ("dwave_simulated_annealing", ""),
    ("ibm_local_simulator", ""),
])
def test_mv_qaoa_defaults_are_empty(solver, options):
    archive = favorite_from_command(
        "python -m qreduce.experiments.portfolio_mv --run-id historical "
        f"--max-reduction-rounds 1 --mis-solver-id {solver} {options}"
    )
    fields = archive["entries"][0]["fields"]
    assert fields["ibmQaoaReps"] == ""
    assert fields["ibmQaoaMaxiter"] == ""


@pytest.mark.parametrize("solver,options", [
    ("ibm_local_simulator", ""),
    ("ibm_cloud_qpu", "--ibm-device device --confirm-remote-submit"),
])
def test_mv_qaoa_flags_map_to_favorite_fields(solver, options):
    archive = favorite_from_command(
        "python -m qreduce.experiments.portfolio_mv --run-id variational "
        f"--max-reduction-rounds 1 --mis-solver-id {solver} {options} --ibm-qaoa-reps=4 --ibm-qaoa-maxiter 25"
    )
    fields = archive["entries"][0]["fields"]
    assert fields["ibmQaoaReps"] == "4"
    assert fields["ibmQaoaMaxiter"] == "25"


@pytest.mark.parametrize("flag", ["ibm-qaoa-reps", "ibm-qaoa-maxiter"])
@pytest.mark.parametrize("family,arguments", [
    ("portfolio_sr", ""),
    ("facility_location", "--instance instance.txt"),
])
def test_qaoa_flags_are_mv_only(flag, family, arguments):
    with pytest.raises(ValueError, match="Option not supported by the UI"):
        favorite_from_command(
            f"python -m qreduce.experiments.{family} {arguments} --run-id test "
            f"--{flag} 2"
        )


@pytest.mark.parametrize("flag", ["ibm-qaoa-reps", "ibm-qaoa-maxiter"])
def test_mv_qaoa_flags_require_ibm_solver(flag):
    with pytest.raises(ValueError, match="unrecognized arguments"):
        favorite_from_command(
            f"python -m qreduce.experiments.portfolio_mv --run-id test --max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing --{flag} 2"
        )


def test_cloud_favorite_requires_explicit_budget():
    with pytest.raises(ValueError, match="ibm_qaoa_maxiter"):
        favorite_from_command(
            "python -m qreduce.experiments.portfolio_mv --run-id cloud "
            "--max-reduction-rounds 1 --mis-solver-id ibm_cloud_qpu --ibm-device device --ibm-qaoa-reps 3 --confirm-remote-submit"
        )
