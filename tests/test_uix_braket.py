"""Exercise the local-only Braket configurator in the real portfolio DOM."""

import shlex

import pytest
from test_uix_solver_context import run_steps

from qreduce.experiments.cli import parse_args

SV1 = "arn:aws:braket:::device/quantum-simulator/amazon/sv1"
IONQ = "arn:aws:braket:us-east-1::device/qpu/ionq/Forte-Enterprise-1"
CUSTOM = "arn:aws:braket:us-west-2::device/qpu/example/chip"
BACKEND = "aws_braket_hybrid"


@pytest.mark.parametrize("page", ("portfolio", "portfolio_sr", "facility_location"))
def test_braket_catalog_scope(page):
    run_steps(page, [{"verify": {
        f'css:#misSolver option[value="{BACKEND}"]': {"count": int(page == "portfolio")},
        "braketParams": {"visible": False},
    }}])


def test_braket_presets_and_transient_budget_consent(capsys):
    result = run_steps("portfolio", [
        {"set": {"maxRounds": "1", "misSolver": BACKEND}, "verify": {
            "braketParams": {"visible": True}, "copyCommand": {"disabled": True},
            "braketBudgetConfirmed": {"disabled": True},
            "css:#braketRoleArn, #braketBucket, #braketSv1Run, #braketQpuBudgetNote": {"count": 0},
        }},
        {"set": {"braketDevice": "sv1", "runId": "portfolio_new", "assetCount": "20",
                 "maxRounds": "3", "classicalSolver": "scip", "riskAversion": "0.25",
                 "maxItems": "12", "braketRegion": "us-west-2",
                 "braketProfile": "my profile"},
         "verify": {"copyCommand": {"disabled": False}, "summaryAssets": {"includes": "20"},
                    "summaryReduction": {"includes": "3 round"}, "summaryClassical": {"includes": "scip"},
                    "misSolverInfoContainer": {"includes": "esecuzione remota", "excludes": "PTF12"}}},
        {"set": {"braketBudgetConfirmed": True}, "verify": {"cliPreview": {"includes": "--action run"}}},
        {"set": {"braketDevice": "ionq"}, "verify": {
            "copyCommand": {"disabled": False}, "braketBudgetConfirmed": False,
            "braketRegionField": {"visible": False},
            "braketPresetArn": {"value": IONQ, "attributes": {"readonly": ""}},
            "braketIonqRegion": {"value": "us-east-1", "attributes": {"readonly": ""}},
        }},
        {"set": {"braketBudgetConfirmed": True}, "verify": {"cliPreview": {"includes": "--action run"}}},
        {"set": {"braketBudgetConfirmed": True, "braketFinalShots": "1100"},
         "verify": {"braketBudgetConfirmed": False, "cliPreview": {"includes": "--action preflight"}}},
        {"set": {"braketDevice": "custom", "braketCustomArn": IONQ},
         "verify": {"copyCommand": {"disabled": True}}},
        {"set": {"braketCustomArn": CUSTOM}, "verify": {"copyCommand": {"disabled": False}}},
        {"set": {"braketBudgetConfirmed": True, "braketDevice": "sv1"},
         "verify": {"braketBudgetConfirmed": False}},
        {"set": {"braketBudgetConfirmed": True, "braketMaxEvaluations": "3"},
         "verify": {"copyCommand": {"disabled": True}, "braketBudgetConfirmed": False}},
        {"set": {"braketMaxEvaluations": "12", "braketBudgetConfirmed": True, "maxRounds": "0"},
         "verify": {"braketParams": {"visible": False, "disabled": True}, "braketBudgetConfirmed": False,
                    "cliPreview": {"excludes": ["braket", "--mis-solver-id"]}}},
        {"set": {"maxRounds": "1"}, "verify": {"cliPreview": {"includes": "--action preflight"}}},
        {"set": {"braketBudgetConfirmed": True, "misSolver": "ibm_local_simulator"},
         "verify": {"braketParams": {"visible": False}, "braketBudgetConfirmed": False}},
        {"set": {"maxRounds": "1", "misSolver": BACKEND, "assetCount": "1"},
         "verify": {"copyCommand": {"disabled": True}, "braketBudgetConfirmed": {"disabled": True}}},
        {"set": {"assetCount": "20", "braketBudgetConfirmed": True}},
        {"set": {"braketBudgetConfirmed": True, "classicalSolver": "cplex"},
         "verify": {"braketBudgetConfirmed": False,
                    "cliPreview": {"includes": ["--action preflight", "--classical-solver-id cplex"]}}},
        {"set": {"braketBudgetConfirmed": True, "generationSeed": "43"},
         "verify": {"braketBudgetConfirmed": False,
                    "cliPreview": {"includes": ["--action preflight", "--generation-seed 43"]}}},
    ])
    for index, action, arn, region, final in (
        (1, "preflight", SV1, "us-west-2", "1024"),
        (2, "run", SV1, "us-west-2", "1024"),
        (3, "preflight", IONQ, "us-east-1", "1024"),
        (4, "run", IONQ, "us-east-1", "1024"),
        (7, "preflight", CUSTOM, "us-west-2", "1100"),
        (8, "preflight", SV1, "us-west-2", "1100"),
    ):
        tokens = shlex.split(result["steps"][index]["command"])
        assert tokens[:7] == ["poetry", "run", "python", "-m", "qreduce.experiments.portfolio_mv", "--action", action]
        options = parse_args("portfolio_mv", tokens[5:])
        assert options.mis_solver_id == BACKEND
        assert options.run_id == ("portfolio_new" if action == "run" else None)
        assert options.confirm_remote_submit is (action == "run")
        assert (options.braket_device_arn, options.braket_region, options.braket_final_shots) == (arn, region, int(final))
        assert options.braket_profile == "my profile"
        assert options.braket_instance_type == "ml.m5.large"
        assert options.braket_s3_prefix == "qreduce/braket"
        assert options.asset_count == 20
        assert options.max_reduction_rounds == 3

    preflight = shlex.split(result["steps"][1]["command"])[5:]
    with pytest.raises(SystemExit) as exc:
        parse_args("portfolio_mv", [*preflight, "--data-generator-version=3"])
    assert exc.value.code == 2
    assert "unrecognized arguments: --data-generator-version=3" in capsys.readouterr().err
