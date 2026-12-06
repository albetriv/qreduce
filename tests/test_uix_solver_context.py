"""DOM regressions for contextual solver notices on all experiment pages."""

import json
import re
import shlex
import tomllib
from pathlib import Path

import pytest
from test_uix_js_execution import TestSolverInfoPanelDOMTransitions as _Transitions

PAGES = ("portfolio", "portfolio_sr", "facility_location")


def run_steps(page, steps):
    result = _Transitions().run_transition_test(page, steps)
    failures = [step for step in result["steps"] if any(
        not item["match"] for item in step["verify"]
    )]
    assert result["success"], json.dumps(failures or result, indent=2)
    return result


@pytest.mark.parametrize("page", PAGES)
def test_actual_solver_notices_and_baseline(page):
    rounds = "rounds" if page == "facility_location" else "maxRounds"
    classical = "solver" if page == "facility_location" else "classicalSolver"
    steps = [] if page != "portfolio" else [
        {"set": {rounds: "1", "misSolver": "ibm_local_simulator", classical: "scip"},
         "verify": {
             "misSolverInfoPanel": {"exists": False},
             "ibmShots": {"visible": True, "disabled": False},
             "classicalSolverInfoPanel": {"visible": True, "includes": ["SCIP", "PySCIPOpt"], "excludes": "CPLEX"},
             "embeddingWarningPanel": {"exists": False},
             "misBaselineNotice": {"count": 0},
         }},
    ]
    dwave_step = (
        {"set": {rounds: "1", "misSolver": "dwave_simulated_annealing", classical: "cplex"},
         "verify": {
             "misSolverInfoPanel": {"visible": True, "includes": ["Ocean", "dwave-samplers"],
                                    "excludes": ["Aer", "Pulser"]},
             "classicalSolverInfoPanel": {"visible": True, "includes": ["CPLEX", "licenza"], "excludes": "PySCIPOpt"},
             "embeddingWarningPanel": {"exists": False},
         }}
    )
    if page == "portfolio_sr":
        del dwave_step["set"]["misSolver"]  # Exercise the default selection.
        dwave_step["verify"]["misSolver"] = {"value": "dwave_simulated_annealing"}
    steps.append(dwave_step)
    if page == "portfolio":
        steps.append({"set": {"misSolver": "pasqal_local"}, "verify": {
            "misSolverInfoPanel": {"visible": True,
                                   "includes": ["Pulser/QuTiP", "12 nodi", "poetry install --with experiments"],
                                   "excludes": ["Ocean", "--with pasqal"]},
            "embeddingWarningPanel": {"exists": False},
        }})
    steps.extend([
        {"set": {rounds: "0"}, "verify": {
            "misParamsCard": {"visible": False},
            "misBaselineNotice": {"count": 1, "visible": True, "includes": "backend MIS non viene utilizzato"},
            "misSolverInfoPanel": {"exists": False},
            "embeddingWarningPanel": {"exists": False},
            "misSolverInfoContainer": {"excludes": ["Ocean", "Pulser", "Aer", "minorminer"]},
            "classicalSolverInfoPanel": {"visible": True, "includes": "CPLEX"},
        }},
        {"set": {rounds: "1", "misSolver": ("dwave_simulated_annealing" if page != "portfolio"
                                             else "ibm_local_simulator"), classical: "scip"}, "verify": {
            "misParamsCard": {"visible": True},
            "misBaselineNotice": {"count": 0},
            "misSolverInfoPanel": ({"visible": True, "includes": "Ocean"} if page != "portfolio"
                                   else {"exists": False}),
            "ibmShots": ({"exists": False} if page == "facility_location" else
                         {"visible": page == "portfolio", "disabled": page == "portfolio_sr"}),
            "classicalSolverInfoPanel": {"includes": "SCIP", "excludes": "CPLEX"},
        }},
    ])
    run_steps(page, steps)


@pytest.mark.parametrize("page", PAGES)
def test_panel_nodes_survive_unrelated_changes(page):
    rounds = "rounds" if page == "facility_location" else "maxRounds"
    classical = "solver" if page == "facility_location" else "classicalSolver"
    run_steps(page, [
        {"set": {rounds: "1", "misSolver": "dwave_simulated_annealing", classical: "scip"},
         "remember": ["misSolverInfoPanel", "classicalSolverInfoPanel"]},
        {"set": {"runId": "unrelated_change", rounds: "2"}, "verify": {
            "misSolverInfoPanel": {"sameNode": True},
            "classicalSolverInfoPanel": {"sameNode": True},
        }},
        {"set": {classical: "cplex"}, "verify": {"misSolverInfoPanel": {"sameNode": True}},
         "remember": ["classicalSolverInfoPanel"]},
        {"set": {"misSolver": "ibm_local_simulator"},
         "verify": {"classicalSolverInfoPanel": {"sameNode": True}}},
        {"set": {rounds: "0"}, "remember": ["misBaselineNotice"]},
        {"set": {"runId": "baseline_unrelated", "misSolver": "dwave_simulated_annealing"},
         "verify": {"misBaselineNotice": {"sameNode": True, "count": 1}}},
    ])


@pytest.mark.parametrize("page", PAGES)
def test_solver_panels_follow_reset_and_favorite_restore(page):
    rounds = "rounds" if page == "facility_location" else "maxRounds"
    classical = "solver" if page == "facility_location" else "classicalSolver"
    backend = "pasqal_local" if page == "portfolio" else "dwave_simulated_annealing"
    fields = {rounds: "1", "misSolver": backend, classical: "cplex",
              "favoriteName": "solver context"}
    if page == "portfolio":
        fields.update({"pasqalShots": "321", "maxEndToEndRuntime": "0"})
    steps = [
        {"set": fields, "action": "saveFavorite"},
        {"action": "reset", "verify": {
            "classicalSolverInfoPanel": {"includes": "SCIP", "excludes": "CPLEX"},
        }},
        {"set": {"favoritesList": "solver context"}, "action": "loadFavorite",
         "verify": {
             "misParamsCard": {"visible": True},
             "misSolverInfoPanel": {"includes": "Pulser/QuTiP" if page == "portfolio" else "Ocean"},
             "classicalSolverInfoPanel": {"includes": "CPLEX", "excludes": "PySCIPOpt"},
             "misBaselineNotice": {"count": 0},
         }},
    ]
    result = run_steps(page, steps)
    assert f"--mis-solver-id {backend}" in result["steps"][-1]["command"]



@pytest.mark.parametrize("page", ("portfolio", "portfolio_sr"))
def test_embedding_warnings_and_backend_values_are_retained(page):
    reads = "misNumReads" if page == "portfolio_sr" else "numReads"
    sweeps = "misNumSweeps" if page == "portfolio_sr" else "numSweeps"
    none = "" if page == "portfolio_sr" else "none"
    active = {"embeddingProfile": {"value": "pegasus_p16", "disabled": False},
              reads: {"value": "123", "disabled": False},
              sweeps: {"value": "456", "disabled": False}}
    inactive = {key: {**value, "disabled": True} for key, value in active.items()}
    common_warnings = ["minorminer", "dwave-system", "dwave-graphs", "hardware reale"]
    pegasus_stats = ["Pegasus P16", "5.640 nodi", "40.484 collegamenti", "15 vicini per nodo"]
    zephyr_stats = ["Zephyr Z12", "4.800 nodi", "45.864 collegamenti", "20 vicini per nodo"]
    steps = [
        {"set": {"maxRounds": "1", "misSolver": "dwave_simulated_annealing",
                 "embeddingProfile": "pegasus_p16", reads: "123", sweeps: "456"},
         "verify": {**active, "embeddingWarningPanel": {
             "count": 1, "visible": True, "includes": pegasus_stats + common_warnings,
             "excludes": zephyr_stats}},
         "remember": ["embeddingWarningPanel", "misSolverInfoPanel"]},
        {"set": {"runId": "keep_warning"}, "verify": {
            "embeddingWarningPanel": {"sameNode": True}, "misSolverInfoPanel": {"sameNode": True}}},
        {"set": {"embeddingProfile": "zephyr_z12"}, "verify": {
            **active, "embeddingProfile": {"value": "zephyr_z12", "disabled": False},
            "embeddingWarningPanel": {"count": 1, "visible": True,
                                      "includes": zephyr_stats + common_warnings,
                                      "excludes": pegasus_stats}}},
        {"set": {"embeddingProfile": none}, "verify": {"embeddingWarningPanel": {"exists": False}}},
    ]
    solver_switch = [
        {"set": {"embeddingProfile": "pegasus_p16", "misSolver": "pasqal_local", "pasqalShots": "321"},
         "verify": {**inactive, "embeddingWarningPanel": {"exists": False}}},
        {"set": {"misSolver": "ibm_local_simulator"}, "verify": {
            **inactive, "pasqalShots": {"value": "321", "disabled": True},
            "embeddingWarningPanel": {"exists": False}}},
    ] if page == "portfolio" else []
    baseline_steps = [
        {"set": {"misSolver": "dwave_simulated_annealing", "maxRounds": "0", "embeddingProfile": "pegasus_p16"}, "verify": {
            **inactive, "embeddingWarningPanel": {"exists": False}}},
        {"set": {"maxRounds": "1"}, "verify": {
            **active, "embeddingWarningPanel": {"visible": True, "count": 1,
                                               "includes": pegasus_stats, "excludes": zephyr_stats}}},
    ]
    last_switch = [
        {"set": {"misSolver": "pasqal_local"}, "verify": {
            "pasqalShots": {"value": "321", "disabled": False},
            "embeddingWarningPanel": {"exists": False}}},
    ] if page == "portfolio" else []
    result = run_steps(page, steps + solver_switch + baseline_steps + last_switch)
    assert "--mis-embedding-profile pegasus_p16" in result["steps"][0]["command"]
    assert "--mis-embedding-profile zephyr_z12" in result["steps"][2]["command"]
    assert "--mis-embedding-profile" not in result["steps"][3]["command"]
    baseline_index = len(steps) + len(solver_switch)
    assert "--mis-embedding-profile" not in result["steps"][baseline_index]["command"]
    assert "--mis-embedding-profile pegasus_p16" in result["steps"][baseline_index + 1]["command"]


def test_pasqal_runtime_error_is_accessible_at_runtime_field():
    runtime_field = "maxEndToEndRuntime"
    in_runtime_field = f"css:.field:has(#{runtime_field}) #pasqalRuntimeError"
    invalid = {"attributes": {"aria-invalid": "true"}}
    # aria-describedby may also name a help paragraph or a tooltip.
    described = f'css:#{runtime_field}[aria-describedby~="pasqalRuntimeError"]'
    result = run_steps("portfolio", [
        {"set": {"runId": "budget_accessibility", "maxRounds": "1",
                 "misSolver": "pasqal_local", runtime_field: "60"}, "verify": {
            "pasqalRuntimeError": {"count": 1, "visible": True, "includes": "0"},
            in_runtime_field: {"count": 1, "visible": True},
            described: {"count": 1}, runtime_field: invalid,
        }},
        {"set": {runtime_field: "0"}, "verify": {
            "pasqalRuntimeError": {"visible": False},
            f'css:#{runtime_field}[aria-invalid="true"]': {"count": 0},
        }},
        {"set": {runtime_field: "60"}, "verify": {"pasqalRuntimeError": {"visible": True}, runtime_field: invalid}},
        {"set": {"misSolver": "ibm_local_simulator"}, "verify": {
            "pasqalRuntimeError": {"visible": False},
            f'css:#{runtime_field}[aria-invalid="true"]': {"count": 0},
        }},
        {"set": {"misSolver": "pasqal_local", "maxRounds": "0"}, "verify": {
            "pasqalRuntimeError": {"visible": False},
            f'css:#{runtime_field}[aria-invalid="true"]': {"count": 0},
        }},
        {"set": {"maxRounds": "1"}, "verify": {"pasqalRuntimeError": {"visible": True}, runtime_field: invalid}},
    ])
    assert result["steps"][0]["copyDisabled"] is True
    assert result["steps"][1]["copyDisabled"] is False



@pytest.mark.parametrize("page", PAGES)
def test_experiment_pulser_installation_instructions(page):
    filename = {"portfolio": "experiment_portfolio_mv.html",
                "portfolio_sr": "experiment_portfolio_sr.html",
                "facility_location": "experiment_facility_location.html"}[page]
    uix = Path(__file__).resolve().parents[1] / "uix"
    sources = [uix / filename, uix / "assets" / "solver_info.js"]
    if page != "portfolio_sr":
        sources.append(uix / "assets" / ("portfolio_mv.js" if page == "portfolio" else "facility_location.js"))
    for source in sources:
        instructions = re.findall(r"poetry install[^<\n\"']*", source.read_text())
        for instruction in instructions:
            if "pasqal" in instruction.lower() or "pulser" in instruction.lower():
                pytest.fail(f"{source}: obsolete installation instruction: {instruction}")


def test_pulser_dependency_belongs_to_experiments():
    root = Path(__file__).resolve().parents[1]
    config = tomllib.loads((root / "pyproject.toml").read_text())
    assert "pulser-simulation (==1.10.1)" in config["dependency-groups"]["experiments"]
    assert "pasqal" not in config["dependency-groups"]
    locked = tomllib.loads((root / "poetry.lock").read_text())
    pulser = next(p for p in locked["package"] if p["name"] == "pulser-simulation")
    assert "experiments" in pulser["groups"]
    assert "pasqal" not in pulser["groups"]


@pytest.mark.parametrize("page", ("portfolio", "portfolio_sr"))
def test_contextual_commands_pass_full_cli_validation(page):
    if page == "portfolio":
        from qreduce.experiments.portfolio_mv.__main__ import (
            _build_parser,
            _validate_args,
        )
    else:
        from qreduce.experiments.portfolio_sr.__main__ import (
            _build_parser,
            _validate_args,
        )
    steps = [
        {"set": {"maxRounds": "1", "misSolver": "pasqal_local", "maxEndToEndRuntime": "0", "pasqalShots": "123"}},
    ] if page == "portfolio" else []
    result = run_steps(page, steps + [
        {"set": {"maxRounds": "1", "misSolver": "dwave_simulated_annealing"}},
        {"set": {"maxRounds": "0"}},
    ])
    for step in result["steps"]:
        tokens = shlex.split(step["command"])
        parser = _build_parser()
        args = parser.parse_args(tokens[tokens.index("-m") + 2:])
        _validate_args(parser, args)


@pytest.mark.parametrize("page", ("portfolio", "portfolio_sr"))
def test_chain_strength_context_and_cli_roundtrip(page):
    if page == "portfolio":
        from qreduce.experiments.portfolio_mv.__main__ import (
            _build_parser,
            _validate_args,
        )
    else:
        from qreduce.experiments.portfolio_sr.__main__ import (
            _build_parser,
            _validate_args,
        )

    hidden = {"chainStrengthControls": {"visible": False}, "misChainStrength": {"disabled": True}}
    steps = [
        {"set": {"runId": "strength", "maxRounds": "1", "misSolver": "dwave_simulated_annealing"},
         "verify": hidden},
        {"set": {"embeddingProfile": "pegasus_p16"}, "verify": {
            "chainStrengthControls": {"visible": True}, "chainStrengthMode": {"value": "auto"},
            "misChainStrength": {"visible": False, "disabled": True},
        }},
        {"set": {"chainStrengthMode": "manual"}, "verify": {
            "misChainStrength": {"visible": True, "disabled": False, "attributes": {"aria-invalid": "true"}},
        }},
        {"set": {"misChainStrength": "0"}},
        {"set": {"misChainStrength": "-2"}},
        {"set": {"misChainStrength": "0.75"}},
        {"set": {"embeddingProfile": "zephyr_z12"}},
        {"set": {"embeddingProfile": "none" if page == "portfolio" else ""}, "verify": hidden},
    ]
    if page == "portfolio":
        steps.append({"set": {"embeddingProfile": "pegasus_p16", "misSolver": "ibm_local_simulator"}, "verify": hidden})
    result = run_steps(page, steps + [
        {"set": {"misSolver": "dwave_simulated_annealing", "embeddingProfile": "pegasus_p16", "maxRounds": "0"}, "verify": hidden},
        {"set": {"maxRounds": "1", "chainStrengthMode": "auto"}},
    ])
    for index, step in enumerate(result["steps"]):
        if index in (2, 3, 4):
            assert step["copyDisabled"] is True
            assert "-m qreduce" not in step["command"]
            continue
        assert step["copyDisabled"] is False
        tokens = shlex.split(step["command"])
        parser = _build_parser()
        args = parser.parse_args(tokens[tokens.index("-m") + 2:])
        _validate_args(parser, args)
        assert args.mis_chain_strength == (0.75 if index in (5, 6) else None)


@pytest.mark.parametrize("module", ["portfolio_sr", "portfolio_mv"])
@pytest.mark.parametrize("extra_args", [
    ["--mis-chain-strength=nan"], ["--mis-chain-strength=inf"],
    ["--mis-chain-strength=0"], ["--mis-chain-strength=-1"], ["--mis-chain-strength=True"],
    ["--mis-chain-strength=0.75", "--mis-embedding-profile=none"],
    ["--mis-chain-strength=0.75", "--mis-solver-id=ibm_local_simulator"],
    ["--mis-chain-strength=0.75", "--max-reduction-rounds=0"],
])
def test_cli_rejects_invalid_chain_strength(module, extra_args, capsys):
    from importlib import import_module

    cli = import_module(f"qreduce.experiments.{module}.__main__")
    parser = cli._build_parser()
    with pytest.raises(SystemExit) as error:
        args = parser.parse_args([
            "--run-id=test", "--mis-solver-id=dwave_simulated_annealing",
            "--mis-embedding-profile=pegasus_p16", *extra_args,
        ])
        cli._validate_args(parser, args)
    assert error.value.code == 2
    assert "--mis-chain-strength:" in capsys.readouterr().err
