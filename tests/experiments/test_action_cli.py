"""Cross-family checks for action scoping, defaults and dependency-free help."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from qreduce.experiments.cli import FAMILIES, parse_args
from qreduce.experiments.mis_options import DWAVE


def _arguments(family):
    args = ["--action", "run", "--run-id", "contract"]
    return args + (
        ["--instance", "not-opened.txt"] if FAMILIES[family].instances else []
    )


@pytest.mark.parametrize("family", FAMILIES)
def test_common_cli_contract(family, capsys):
    args = _arguments(family)
    default = parse_args(family, args[2:])
    assert default.action == "run" and default.max_reduction_rounds == 0
    assert default.mis_solver_id is None
    with pytest.raises(SystemExit):
        parse_args(family, [*args, "--mis-solver-id", DWAVE])
    capsys.readouterr()
    with pytest.raises(SystemExit) as result:
        parse_args(family, [*args, "--max-reduction-rounds", "1"])
    assert result.value.code == 2
    assert "--mis-solver-id" in capsys.readouterr().err

    baseline = parse_args(
        family,
        [
            *args,
            "--max-reduction-rounds",
            "0",
            "--classical-time-limit-seconds",
            "0",
            "--max-end-to-end-runtime-seconds",
            "0",
        ],
    )
    assert baseline.mis_solver_id is None and baseline.classical_solver_id == "scip"
    assert (
        baseline.classical_time_limit_seconds
        == baseline.max_end_to_end_runtime_seconds
        == 0
    )

    reduced = parse_args(
        family,
        [
            *args,
            "--max-reduction-rounds",
            "1",
            "--mis-solver-id",
            DWAVE,
            "--mis-num-reads",
            "10",
            "--mis-num-sweeps",
            "100",
            "--mis-embedding-profile",
            "zephyr_z12",
            "--mis-chain-strength",
            "0.5",
        ],
    )
    assert reduced.mis_num_reads == 10 and reduced.mis_num_sweeps == 100
    assert (
        reduced.mis_embedding_profile == "zephyr_z12"
        and reduced.mis_chain_strength == 0.5
    )


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize(
    "options",
    [
        ["--max-reduction-rounds", "0", "--mis-embedding-profile", "none"],
        ["--max-reduction-rounds", "0", "--mis-solver-id", DWAVE],
        [
            "--max-reduction-rounds",
            "1",
            "--mis-solver-id",
            DWAVE,
            "--mis-chain-strength",
            "1",
        ],
        [
            "--max-reduction-rounds",
            "1",
            "--mis-solver-id",
            DWAVE,
            "--mis-chain-strength",
            "nan",
            "--mis-embedding-profile",
            "pegasus_p16",
        ],
        [
            "--max-reduction-rounds",
            "1",
            "--mis-solver-id",
            DWAVE,
            "--mis-num-sweeps",
            "0",
        ],
        ["--max-reduction-rounds", "0", "--classical-time-limit-seconds", "inf"],
        ["--max-reduction-rounds", "0", "--confirm-remote-submit"],
        ["--max-reduction-rounds", "0", "--model-export-path", "file.lp"],
        ["--max-reduction-rounds", "0", "unexpected-positional"],
    ],
)
def test_rejects_incompatible_common_options(family, options):
    with pytest.raises(SystemExit) as result:
        parse_args(family, [*_arguments(family), *options])
    assert result.value.code == 2


@pytest.mark.parametrize("family", FAMILIES)
def test_catalog_isolated_from_run_options(family):
    for options in (
        ["--run-id", "catalog"],
        ["--mis-solver-id", DWAVE],
        ["--confirm-remote-submit"],
    ):
        with pytest.raises(SystemExit) as result:
            parse_args(family, ["--action", "catalog-runs", *options])
        assert result.value.code == 2


@pytest.mark.parametrize("family", FAMILIES)
def test_help_and_catalog_without_site_packages(family, tmp_path):
    repo = Path(__file__).resolve().parents[2]
    command = [sys.executable, "-S", "-m", f"qreduce.experiments.{family}"]
    env = dict(os.environ, PYTHONPATH=str(repo / "src"))

    def cli(*args):
        result = subprocess.run(
            [*command, *args],
            env=env,
            cwd=tmp_path,
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert result.returncode == 0, result.stderr
        return result.stdout

    assert "Contextual help" in cli("--help")
    run_help = cli("--action", "run", "--mis-solver-id", DWAVE, "--help")
    assert "--mis-chain-strength" in run_help and "--ibm-device" not in run_help
    assert "--confirm-remote-submit" not in run_help
    catalog_help = cli("--action", "catalog-runs", "--help")
    assert "--catalog" in catalog_help and "--run-id" not in catalog_help
    if family == "portfolio_mv":
        recovery_help = cli("--action", "recover", "--provider", "ibm", "--help")
        assert (
            "--ibm-journal" in recovery_help and "--mis-solver-id" not in recovery_help
        )
    assert "0 entries" in cli("--action", "catalog-runs", "--catalog", "catalog.js")
    assert (tmp_path / "catalog.js").is_file()


@pytest.mark.parametrize(
    "options,required",
    [
        ("recover --provider ibm", "--run-id"),
        (
            "recover --provider pasqal",
            "--pasqal-reference --pasqal-batch-id --pasqal-project-id",
        ),
        (
            "recover --provider braket",
            "--run-id --asset-count --max-reduction-rounds --braket-reps",
        ),
        ("cancel --provider braket", "--run-id --braket-round-index --braket-region"),
        (
            "preflight",
            "--mis-solver-id --asset-count --max-reduction-rounds --braket-device-arn",
        ),
        (
            "run --mis-solver-id ibm_cloud_qpu",
            "--confirm-remote-submit --ibm-device --ibm-qaoa-maxiter",
        ),
    ],
)
def test_remote_usage(options, required, capsys):
    with pytest.raises(SystemExit) as result:
        parse_args("portfolio_mv", ["--action", *options.split(), "--help"])
    assert result.value.code == 0
    usage = capsys.readouterr().out.split("\n\n", 1)[0]
    for flag in required.split():
        assert flag in usage and f"[{flag}" not in usage
    if not options.startswith("run"):
        assert "--confirm-remote-submit" not in usage


@pytest.mark.parametrize("flag", ["--ibm-device", "--pasqal-shots", "--braket-region"])
def test_baseline_rejects_backend_flags(flag):
    with pytest.raises(SystemExit) as result:
        parse_args("portfolio_mv", ["--run-id", "baseline", flag, "1"])
    assert result.value.code == 2
