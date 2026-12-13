"""Exercise the local-only Braket configurator in the real portfolio DOM."""

import shlex

import pytest
from test_uix_solver_context import run_steps

from qreduce.experiments.portfolio_mv.__main__ import _build_parser, _validate_args
from qreduce.experiments.portfolio_mv.braket import braket_main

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
        {"set": {"misSolver": BACKEND}, "verify": {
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
        {"set": {"braketBudgetConfirmed": True}, "verify": {"cliPreview": {"includes": "braket submit"}}},
        {"set": {"braketDevice": "ionq"}, "verify": {
            "copyCommand": {"disabled": False}, "braketBudgetConfirmed": False,
            "braketRegionField": {"visible": False},
            "braketPresetArn": {"value": IONQ, "attributes": {"readonly": ""}},
            "braketIonqRegion": {"value": "us-east-1", "attributes": {"readonly": ""}},
        }},
        {"set": {"braketBudgetConfirmed": True}, "verify": {"cliPreview": {"includes": "braket submit"}}},
        {"set": {"braketBudgetConfirmed": True, "braketFinalShots": "1100"},
         "verify": {"braketBudgetConfirmed": False, "cliPreview": {"includes": "braket preflight"}}},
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
        {"set": {"maxRounds": "1"}, "verify": {"cliPreview": {"includes": "braket preflight"}}},
        {"set": {"braketBudgetConfirmed": True, "misSolver": "ibm_local_simulator"},
         "verify": {"braketParams": {"visible": False}, "braketBudgetConfirmed": False}},
        {"set": {"misSolver": BACKEND, "assetCount": "1"},
         "verify": {"copyCommand": {"disabled": True}, "braketBudgetConfirmed": {"disabled": True}}},
        {"set": {"assetCount": "20", "braketBudgetConfirmed": True}},
        {"set": {"braketBudgetConfirmed": True, "classicalSolver": "cplex"},
         "verify": {"braketBudgetConfirmed": False,
                    "cliPreview": {"includes": ["braket preflight", "--classical-solver-id cplex"]}}},
        {"set": {"braketBudgetConfirmed": True, "generationSeed": "43"},
         "verify": {"braketBudgetConfirmed": False,
                    "cliPreview": {"includes": ["braket preflight", "--generation-seed 43"]}}},
    ])
    for index, action, arn, region, final in (
        (1, "preflight", SV1, "us-west-2", "1024"),
        (2, "submit", SV1, "us-west-2", "1024"),
        (3, "preflight", IONQ, "us-east-1", "1024"),
        (4, "submit", IONQ, "us-east-1", "1024"),
        (7, "preflight", CUSTOM, "us-west-2", "1100"),
        (8, "preflight", SV1, "us-west-2", "1100"),
    ):
        tokens = shlex.split(result["steps"][index]["command"])
        assert tokens[:7] == ["poetry", "run", "python", "-m", "qreduce.experiments.portfolio_mv", "braket", action]
        if action == "submit":
            assert tokens.pop() == "--confirm-budget"
        assert dict(zip(tokens[7::2], tokens[8::2], strict=True)) == {
            "--run-id": "portfolio_new", "--asset-count": "20", "--risk-aversion": "0.25",
            "--candidate-domain-max-items": "12",
            "--max-reduction-rounds": "3",
            "--device-arn": arn, "--region": region,
            "--profile": "my profile", "--reps": "1",
            "--max-evaluations": "12", "--evaluation-shots": "128", "--final-shots": final,
            "--local-wait-seconds": "180", "--remote-runtime-seconds": "600",
        }
        # Exercise the real portfolio parser without invoking Braket preflight or submission.
        parser = _build_parser(braket=True)
        options, dedicated = parser.parse_known_args(tokens[7:])
        _validate_args(parser, options)
        assert options.mis_solver_id == BACKEND
        assert "--device-arn" in dedicated

    def must_not_reach_execution(*args, **kwargs):
        pytest.fail("The removed selector must be rejected during argument parsing")

    preflight = shlex.split(result["steps"][1]["command"])[6:]
    with pytest.raises(SystemExit) as exc:
        braket_main(
            [*preflight, "--data-generator-version=3"],
            build_parser=_build_parser,
            validate_args=must_not_reach_execution,
            portfolio_run_kwargs=must_not_reach_execution,
            configure_logging=must_not_reach_execution,
        )
    assert exc.value.code == 2
    assert "unrecognized arguments: --data-generator-version=3" in capsys.readouterr().err