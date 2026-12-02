"""Exercise the local-only Braket configurator in the real portfolio DOM."""

import shlex

import pytest
from test_uix_solver_context import run_steps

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


def test_braket_presets_and_transient_budget_consent():
    sv1_run = "outputs/portfolio mv/verified sv1"
    note = "shot diversi; budget verificato"
    result = run_steps("portfolio", [
        {"set": {"misSolver": BACKEND}, "verify": {
            "braketParams": {"visible": True}, "copyCommand": {"disabled": True},
            "braketBudgetConfirmed": {"disabled": True},
        }},
        {"set": {"braketDevice": "sv1", "runId": "ptf12_new", "assetCount": "1",
                 "maxRounds": "3", "classicalSolver": "scip", "braketRegion": "us-west-2",
                 "braketBucket": "braket-bucket", "braketProfile": "my profile",
                 "braketRoleArn": "arn:aws:iam::123456789012:role/BraketExecution"},
         "verify": {"copyCommand": {"disabled": False}, "braketQpuFields": {"visible": False}}},
        {"set": {"braketBudgetConfirmed": True}, "verify": {"cliPreview": {"includes": "braket submit"}}},
        {"set": {"braketDevice": "ionq"}, "verify": {
            "copyCommand": {"disabled": True}, "braketBudgetConfirmed": False,
            "braketQpuFields": {"visible": True}, "braketRegionField": {"visible": False},
            "braketPresetArn": {"value": IONQ, "attributes": {"readonly": ""}},
            "braketIonqRegion": {"value": "us-east-1", "attributes": {"readonly": ""}},
        }},
        {"set": {"braketSv1Run": sv1_run, "braketQpuBudgetNote": note},
         "verify": {"copyCommand": {"disabled": False}}},
        {"set": {"braketBudgetConfirmed": True, "braketFinalShots": "1100"},
         "verify": {"braketBudgetConfirmed": False, "cliPreview": {"includes": "braket preflight"}}},
        {"set": {"braketDevice": "custom", "braketCustomArn": IONQ},
         "verify": {"copyCommand": {"disabled": True}}},
        {"set": {"braketCustomArn": CUSTOM}, "verify": {"copyCommand": {"disabled": False}}},
        {"set": {"braketBudgetConfirmed": True, "braketDevice": "sv1"},
         "verify": {"braketBudgetConfirmed": False, "braketQpuFields": {"visible": False}}},
        {"set": {"braketBudgetConfirmed": True, "braketMaxEvaluations": "3"},
         "verify": {"copyCommand": {"disabled": True}, "braketBudgetConfirmed": False}},
        {"set": {"braketMaxEvaluations": "12", "braketBudgetConfirmed": True, "maxRounds": "0"},
         "verify": {"braketParams": {"visible": False, "disabled": True}, "braketBudgetConfirmed": False,
                    "cliPreview": {"excludes": ["braket", "--mis-solver-id"]}}},
        {"set": {"maxRounds": "1"}, "verify": {"cliPreview": {"includes": "braket preflight"}}},
        {"set": {"braketBudgetConfirmed": True, "misSolver": "local_greedy"},
         "verify": {"braketParams": {"visible": False}, "braketBudgetConfirmed": False}},
    ])
    for index, action, arn, region, final, hardware in (
        (1, "preflight", SV1, "us-west-2", "1024", False),
        (2, "submit", SV1, "us-west-2", "1024", False),
        (4, "preflight", IONQ, "us-east-1", "1024", True),
        (7, "preflight", CUSTOM, "us-west-2", "1100", True),
        (8, "preflight", SV1, "us-west-2", "1100", False),
    ):
        tokens = shlex.split(result["steps"][index]["command"])
        assert tokens[:7] == ["poetry", "run", "python", "-m", "qreduce.experiments.portfolio_mv", "braket", action]
        if action == "submit":
            assert tokens.pop() == "--confirm-budget"
        assert dict(zip(tokens[7::2], tokens[8::2], strict=True)) == {
            "--run-id": "ptf12_new", "--device-arn": arn, "--region": region,
            "--role-arn": "arn:aws:iam::123456789012:role/BraketExecution",
            "--bucket": "braket-bucket", "--profile": "my profile", "--reps": "1",
            "--max-evaluations": "12", "--evaluation-shots": "128", "--final-shots": final,
            "--local-wait-seconds": "180", "--remote-runtime-seconds": "600",
            **({"--sv1-run": sv1_run, "--qpu-budget-note": note} if hardware else {}),
        }