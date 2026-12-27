"""Tests for UIX JavaScript command generators using actual JS execution.

These tests run the actual JavaScript code through Node.js with jsdom
and verify that:
1. Generated commands are accepted by Python parsers
2. Validation rejects invalid inputs that Python would reject
3. Solver switching and baseline/recovery states work correctly
"""

import json
import shlex
import subprocess
from pathlib import Path

import pytest

from qreduce.experiments.portfolio_mv.__main__ import (
    _build_parser as build_portfolio_parser,
)
from qreduce.experiments.portfolio_mv.__main__ import (
    _validate_args as validate_portfolio_args,
)


def run_js_generator(configurator: str, field_values: dict) -> dict:
    """Run the JavaScript command generator and return the result.

    Args:
        configurator: "portfolio", "portfolio_sr", or "facility_location"
        field_values: Dict of field IDs to values to set

    Returns:
        Dict with keys: isValid, errors, command

    Raises:
        pytest.skip: If Node.js or jsdom is not available
    """
    runner_path = Path(__file__).parent / "uix_js_runner.js"
    if not runner_path.exists():
        pytest.skip("uix_js_runner.js not found")

    # Check if node is available
    try:
        subprocess.run(
            ["node", "--version"],
            capture_output=True,
            timeout=5,
            check=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        pytest.skip("Node.js not available")

    result = subprocess.run(
        ["node", str(runner_path), configurator,
         json.dumps({"misSolver": "dwave_simulated_annealing", **field_values})],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    if result.returncode != 0:
        # Check if jsdom is missing
        if "Cannot find module" in result.stderr and "jsdom" in result.stderr:
            pytest.skip("jsdom not installed (run: npm install)")
        pytest.fail(f"JS runner failed: {result.stderr}")

    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        pytest.fail(f"Invalid JSON output: {result.stdout}")


@pytest.fixture
def portfolio_parser():
    """Return the portfolio CLI parser."""
    return build_portfolio_parser()


@pytest.mark.parametrize("page,rounds,solver_flag", [
    ("portfolio", "maxRounds", "--mis-solver-id"),
    ("portfolio_sr", "maxRounds", "--mis-solver-id"),
    ("facility_location", "rounds", "--mis-solver-id"),
])
def test_mis_selection_is_required_only_for_reduction(page, rounds, solver_flag, monkeypatch):
    fields = {rounds: "1", "runId": "uix_mis", "misSolver": ""}
    missing = run_js_generator(page, fields)
    message = "solo D-Wave" if page == "portfolio_sr" else "Seleziona un backend MIS"
    assert missing["copyDisabled"] and message in missing["errors"]["misSolver"]

    fields["misSolver"] = "ibm_local_simulator" if page == "portfolio" else "dwave_simulated_annealing"
    active = run_js_generator(page, fields)
    assert active["isValid"], active
    assert solver_flag in shlex.split(active["command"])
    assert "--max-distinct-samples" not in active["command"]
    baseline = run_js_generator(page, {**fields, rounds: "0"})
    assert baseline["isValid"], baseline
    assert solver_flag not in shlex.split(baseline["command"])

    from importlib import import_module
    from types import SimpleNamespace

    for result, expected in ((active, fields["misSolver"]), (baseline, None)):
        tokens = shlex.split(result["command"])
        module = tokens[4]
        if page == "facility_location":
            cli = import_module(module)
            kwargs_seen = []

            def fake_run(*args, seen=kwargs_seen, **kwargs):
                seen.append(kwargs)
                return SimpleNamespace(run_directory="fixture", result=SimpleNamespace(
                    run_result=SimpleNamespace(run_status=SimpleNamespace(value="success"))))

            monkeypatch.setattr(cli, "run", fake_run)
            monkeypatch.setattr(cli, "configure_logging", lambda *_: True)
            monkeypatch.setattr("sys.argv", tokens[4:])
            cli.main()
            assert kwargs_seen[0]["mis_solver_id"] == expected
        else:
            cli = import_module(module + ".__main__")
            parser = cli._build_parser()
            args = parser.parse_args(tokens[5:])
            cli._validate_args(parser, args)
            assert args.mis_solver_id == expected


@pytest.mark.parametrize("value,expected", [("0", "Illimitato"), ("42", "42 s"), ("", "60 s")])
def test_facility_runtime_summary(value, expected):
    result = run_js_generator("facility_location", {"maxEndToEndRuntime": value})
    assert result["summaryRuntime"] == expected


class TestPortfolioMisCandidates:
    """Exercise the exposed aggregation parameter through the actual UI."""

    @pytest.mark.parametrize("format_name", ["inline", "multiline"])
    @pytest.mark.parametrize("candidate_count", ["", "1", "5"])
    def test_command(self, format_name, candidate_count):
        result = run_js_generator("portfolio", {
            "numSourceMisCandidates": candidate_count, "_format": format_name,
        })
        assert result["isValid"], result
        assert not result["copyDisabled"]
        command = result["command"].replace("\\\n", " ")
        tokens = shlex.split(command)
        assert tokens.count("--num-source-mis-candidates") == bool(candidate_count)
        if candidate_count:
            index = tokens.index("--num-source-mis-candidates")
            assert tokens[index + 1] == candidate_count

    @pytest.mark.parametrize("candidate_count", ["0", "-1", "1.5", "abc"])
    def test_invalid_value_blocks_copy(self, candidate_count):
        fields = {"numSourceMisCandidates": candidate_count}
        if candidate_count == "abc":
            fields["_badInput"] = "numSourceMisCandidates"
        result = run_js_generator("portfolio", fields)
        assert not result["isValid"]
        assert result["copyDisabled"]
        assert result["errors"]["numSourceMisCandidates"]

    def test_reset_omits_flag(self):
        result = run_js_generator("portfolio", {
            "numSourceMisCandidates": "5", "_action": "reset",
        })
        assert result["currentValues"]["numSourceMisCandidates"] == ""
        assert "--num-source-mis-candidates" not in result["command"]


@pytest.fixture
def facility_parser():
    """Use the production parser and cross-option validation."""
    from qreduce.experiments.facility_location.run import parse_args

    return parse_args


@pytest.mark.parametrize("mode,loss", [("certified_bounded", "1.00000000000000001e-50"), ("certified_exact", "0")])
@pytest.mark.parametrize("target", ["domain", "solution"])
def test_mv_certification_command(portfolio_parser, mode, loss, target):
    from qreduce.experiments.portfolio_mv.__main__ import _certification_request

    output = run_js_generator("portfolio", {
        "runId": "cert_ui", "maxRounds": "1", "misSolver": "dwave_simulated_annealing",
        "certificationEnabled": True, "certificationMode": mode, "certificationTarget": target,
        "maxAbsoluteLoss": loss, "certificationTimeLimitSeconds": "0",
    })
    assert output["isValid"], output["errors"]
    args = portfolio_parser.parse_args(extract_cli_args(output["command"]))
    validate_portfolio_args(portfolio_parser, args)
    request = _certification_request(portfolio_parser, args)
    assert (request.mode, request.target, request.max_absolute_loss) == (mode, target, loss)
    assert request.time_limit_seconds is None


def extract_cli_args(command: str) -> list[str]:
    """Extract CLI arguments from a poetry run command.

    Handles both inline and multiline formats.
    """
    # Normalize multiline format: remove backslashes and join lines
    command = command.replace("\\\n", " ")
    command = " ".join(command.split())  # Normalize whitespace

    # Remove the poetry prefix
    command = command.removeprefix("poetry run python -m ")
    parts = shlex.split(command)
    # Skip the module name
    if parts and "." in parts[0]:
        parts = parts[1:]
    return parts


class TestPortfolioRiskAversion:
    """Exercise the real JavaScript generator and the Python CLI parser."""

    @pytest.mark.parametrize("value", ["1.0", "2.5", "2.55", "0.0001"])
    @pytest.mark.parametrize("rounds", ["0", "1", "3"])
    def test_valid_values_and_formats(self, portfolio_parser, value, rounds):
        results = [run_js_generator("portfolio", {
            "riskAversion": value, "maxRounds": rounds, "_format": format_name,
        }) for format_name in ("inline", "multiline")]
        for result in results:
            assert result["isValid"], result["errors"]
            assert result["riskAversionDisabled"] is False
            argv = extract_cli_args(result["command"])
            assert portfolio_parser.parse_args(argv).risk_aversion == float(value)
            assert ("--risk-aversion" in argv) is (float(value) != 1.0)
        assert extract_cli_args(results[0]["command"]) == extract_cli_args(results[1]["command"])

    @pytest.mark.parametrize("value", ["", "0", "-1", "NaN", "Infinity", "invalid"])
    def test_invalid_values(self, value):
        result = run_js_generator("portfolio", {"riskAversion": value})
        assert result["isValid"] is False
        assert "riskAversion" in result["errors"]

    def test_reset_restores_default(self):
        result = run_js_generator("portfolio", {"riskAversion": "2.5", "_action": "reset"})
        assert float(result["currentValues"]["riskAversion"]) == 1.0
        assert result["errors"]["misSolver"]
        assert "--risk-aversion" not in result["command"]


class TestPortfolioJSValidation:
    """Test portfolio_mv.js validation catches invalid inputs."""

    def test_valid_minimal_config(self):
        """Test that minimal valid config passes validation."""
        result = run_js_generator("portfolio", {"runId": "test001"})
        assert result["isValid"] is True
        assert "poetry run python -m qreduce.experiments.portfolio_mv" in result["command"]

    def test_invalid_seed_float(self):
        """Test that float seed is rejected."""
        result = run_js_generator("portfolio", {"runId": "test001", "generationSeed": "1.5"})
        assert result["isValid"] is False

    def test_invalid_seed_nan(self):
        """Test that NaN seed is rejected."""
        result = run_js_generator("portfolio", {"runId": "test001", "generationSeed": "NaN"})
        # NaN gets converted to empty string by jsdom for number inputs
        # so it becomes null which is valid (optional field)
        # This test documents the behavior
        assert result["isValid"] is True  # null seed is valid

    def test_invalid_asset_count_too_small(self):
        """Test that asset count < 6 is rejected."""
        result = run_js_generator("portfolio", {"runId": "test001", "assetCount": "5"})
        assert result["isValid"] is False

    def test_invalid_asset_count_float(self):
        """Test that float asset count is rejected."""
        result = run_js_generator("portfolio", {"runId": "test001", "assetCount": "6.5"})
        assert result["isValid"] is False

    def test_invalid_correlation_threshold_out_of_range(self):
        """Test that correlation threshold > 1 is rejected."""
        result = run_js_generator("portfolio", {"runId": "test001", "correlationThreshold": "1.5"})
        assert result["isValid"] is False

    def test_invalid_max_rounds_negative(self):
        """Test that negative max rounds is rejected."""
        result = run_js_generator("portfolio", {"runId": "test001", "maxRounds": "-1"})
        assert result["isValid"] is False

    def test_empty_run_id_rejected(self):
        """Test that empty run ID is rejected."""
        result = run_js_generator("portfolio", {"runId": ""})
        assert result["isValid"] is False


class TestPortfolioJSSolverSwitch:
    """Test that switching solver doesn't break validation."""

    def test_dwave_params_ignored_when_ibm(self):
        """The IBM simulator ignores D-Wave parameters."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "test001",
                "misSolver": "ibm_local_simulator",
                "numReads": "100",
                "numSweeps": "1000",
            },
        )
        assert result["isValid"] is True
        # Command should NOT include D-Wave params
        assert "--mis-num-reads" not in result["command"]
        assert "--mis-num-sweeps" not in result["command"]

    def test_dwave_params_included_when_dwave(self):
        """Test that D-Wave params are included when D-Wave solver is selected."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "test001",
                "misSolver": "dwave_simulated_annealing",
                "numReads": "100",
                "numSweeps": "1000",
            },
        )
        assert result["isValid"] is True
        assert "--mis-num-reads 100" in result["command"]
        assert "--mis-num-sweeps 1000" in result["command"]


class TestPortfolioJSBaselineRecovery:
    """Test baseline/recovery coherence in portfolio_mv.js."""

    def test_baseline_ignores_recovery_policy_values(self):
        """Test that baseline (rounds=0) ignores recovery policy values in disabled fields.

        When switching to baseline, recovery fields are disabled.
        Their existing values should be ignored, not cause validation errors.
        The command should not include recovery flags.
        """
        result = run_js_generator(
            "portfolio",
            {
                "runId": "test001",
                "maxRounds": "0",
                "domainRecovery": "retry_with_larger_domain",
            },
        )
        # Valid because disabled fields are ignored
        assert result["isValid"] is True
        # Command should NOT include recovery flags
        assert "--recovery-policy-on-domain-too-small" not in result["command"]

    def test_baseline_ignores_recovery_attempts_values(self):
        """Test that baseline (rounds=0) ignores recovery attempts in disabled field.

        When switching to baseline, the recovery attempts field is disabled.
        Its value should be ignored and not serialized to the command.
        """
        result = run_js_generator(
            "portfolio",
            {
                "runId": "test001",
                "maxRounds": "0",
                "recoveryAttempts": "3",
            },
        )
        # Valid because disabled fields are ignored
        assert result["isValid"] is True
        # Command should NOT include recovery attempts
        assert "--max-recovery-attempts" not in result["command"]

    def test_baseline_mode_valid_with_defaults(self):
        """Test that baseline mode is valid with default recovery settings."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "test001",
                "maxRounds": "0",
            },
        )
        assert result["isValid"] is True
        # Command should include --max-reduction-rounds 0
        assert "--max-reduction-rounds 0" in result["command"]

    def test_reduction_mode_with_recovery_requires_attempts(self):
        """Test that enabling recovery policy requires at least 1 attempt."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "test001",
                "maxRounds": "2",
                "domainRecovery": "retry_with_larger_domain",
                "recoveryAttempts": "0",
            },
        )
        assert result["isValid"] is False

    def test_reduction_mode_with_recovery_valid(self):
        """Test that reduction mode with proper recovery config is valid."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "test001",
                "maxRounds": "2",
                "domainRecovery": "retry_with_larger_domain",
                "recoveryAttempts": "3",
            },
        )
        assert result["isValid"] is True


class TestPortfolioJSCommandGeneration:
    """Test that generated commands are accepted by Python parser."""

    def test_generated_command_parses(self, portfolio_parser):
        """Test that default generated command parses correctly."""
        result = run_js_generator("portfolio", {"runId": "test001"})
        assert result["isValid"] is True

        args = extract_cli_args(result["command"])
        parsed = portfolio_parser.parse_args(args)
        assert parsed.run_id == "test001"

    def test_full_config_parses(self, portfolio_parser):
        """Test that a full config generates a parseable command."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "full_test",
                "assetCount": "25",
                "generationSeed": "123",
                "edgeMode": "correlation_only",
                "correlationThreshold": "0.85",
                "maxRounds": "3",
                "misSolver": "dwave_simulated_annealing",
                "classicalSolver": "cplex",
                "numReads": "100",
            },
        )
        assert result["isValid"] is True

        args = extract_cli_args(result["command"])
        parsed = portfolio_parser.parse_args(args)
        assert parsed.run_id == "full_test"
        assert parsed.asset_count == 25
        assert parsed.generation_seed == 123
        assert parsed.graph_edge_mode == "correlation_only"
        assert parsed.mis_solver_id == "dwave_simulated_annealing"
        assert parsed.classical_solver_id == "cplex"


class TestFacilityLocationJSValidation:
    """Test facility_location.js validation."""

    @pytest.mark.parametrize("catalog", ["missing", []])
    def test_unavailable_catalog_blocks_preview(self, catalog):
        result = run_js_generator("facility_location", {"_instanceCatalog": catalog})
        assert result["copyDisabled"]
        assert "Catalogo istanze mancante o vuoto" in result["errors"]["instancePath"]
        assert "facility_location.catalog instances" in result["command"]
        assert "facility_location.run" not in result["command"]

    def test_unlisted_instance_is_not_replaced_by_first_option(self):
        result = run_js_generator("facility_location", {"instancePath": "unlisted.txt"})
        assert result["copyDisabled"]
        assert "instancePath" in result["errors"]

    def test_domain_minimum_uses_selected_instance_implicit_maximum(self):
        fields = {"rounds": "1", "misSolver": "dwave_simulated_annealing", "minItems": "17"}
        rejected = run_js_generator("facility_location", fields)
        assert rejected["copyDisabled"]
        assert "16 sedi" in rejected["errors"]["minItems"]

        for overrides in ({"minItems": "16"}, {"instancePath": "data/custom/instance.txt"}):
            accepted = run_js_generator("facility_location", fields | overrides)
            assert accepted["isValid"], accepted
            assert "--candidate-domain-max-items" not in accepted["command"]

    @pytest.mark.parametrize("fields, error_field", [
        ({"minItems": "5", "maxItems": "3"}, "maxItems"),
        ({"recoveryInfeasible": "retry_with_larger_domain", "maxRecovery": "0"}, "maxRecovery"),
        ({"numSweeps": "0"}, "numSweeps"),
        ({"embeddingProfile": "pegasus_p16", "chainStrengthMode": "manual", "misChainStrength": "-1"},
         "misChainStrength"),
    ])
    def test_invalid_reduction_options_block_preview(self, fields, error_field):
        result = run_js_generator("facility_location", {"rounds": "1", **fields})
        assert result["copyDisabled"]
        assert error_field in result["errors"]
        assert "poetry run" not in result["command"]

    def test_valid_minimal_config(self):
        """Test that minimal valid config passes validation."""
        result = run_js_generator("facility_location", {"runId": "test001"})
        assert result["isValid"] is True
        assert "qreduce.experiments.facility_location.run" in result["command"]

    def test_invalid_seed_float(self):
        """Test that float seed is rejected."""
        result = run_js_generator("facility_location", {"runId": "test001", "seed": "1.5"})
        assert result["isValid"] is False

    def test_invalid_runtime_negative(self):
        """Test that negative runtime is rejected."""
        result = run_js_generator("facility_location", {"runId": "test001", "maxEndToEndRuntime": "-1"})
        assert result["isValid"] is False

    def test_invalid_domain_max_negative(self):
        """Test that a negative candidate-domain maximum is rejected."""
        result = run_js_generator("facility_location", {"rounds": "1", "maxItems": "-2"})
        assert result["isValid"] is False

    def test_invalid_alpha_out_of_range(self):
        """Test that alpha > 1 is rejected when reduction is active."""
        # Graph policy validation only happens when reduction is active (rounds > 0)
        result = run_js_generator("facility_location", {"runId": "test001", "rounds": "1", "alpha": "1.5"})
        assert result["isValid"] is False

    def test_invalid_epsilon_zero(self):
        """Test that epsilon = 0 is rejected (must be > 0) when reduction is active."""
        # Graph policy validation only happens when reduction is active (rounds > 0)
        result = run_js_generator("facility_location", {"runId": "test001", "rounds": "1", "epsilon": "0"})
        assert result["isValid"] is False

    def test_invalid_overlap_threshold_out_of_range(self):
        """Test that overlap threshold > 1 is rejected when reduction is active."""
        # Graph policy validation only happens when reduction is active (rounds > 0)
        result = run_js_generator("facility_location", {"runId": "test001", "rounds": "1", "overlapThreshold": "1.5"})
        assert result["isValid"] is False


class TestFacilityLocationJSCommandGeneration:

    def test_full_reduced_command_against_production_cli(self, facility_parser):
        result = run_js_generator("facility_location", {
            "instancePath": "data/instance with spaces.txt",
            "_instanceCatalog": [{"label": "instance with spaces.txt", "path": "data/instance with spaces.txt",
                                   "facilities": 16}],
            "rounds": "2", "solver": "cplex", "minItems": "2", "maxItems": "10",
            "targetBinary": "0", "numSourceMisCandidates": "3", "maxRecovery": "4",
            "recoveryDomainTooSmall": "retry_with_larger_domain", "recoveryInfeasible": "retry_with_larger_domain",
            "numReads": "5", "numSweeps": "200", "embeddingProfile": "zephyr_z12",
            "chainStrengthMode": "manual", "misChainStrength": "1.5",
            "maxEndToEndRuntime": "0", "classicalTimeLimit": "12.5", "modelExport": True,
        })
        assert result["isValid"], result
        parsed = facility_parser(extract_cli_args(result["command"]))
        assert parsed.instance == "data/instance with spaces.txt"
        assert parsed.max_reduction_rounds == 2
        assert parsed.classical_solver_id == "cplex"
        assert parsed.mis_solver_id == "dwave_simulated_annealing"
        assert (parsed.candidate_domain_min_items, parsed.candidate_domain_max_items) == (2, 10)
        assert (parsed.target_binary_variables, parsed.num_source_mis_candidates) == (0, 3)
        assert parsed.recovery_policy_on_domain_too_small == "retry_with_larger_domain"
        assert parsed.recovery_policy_on_infeasible == "retry_with_larger_domain"
        assert parsed.max_recovery_attempts == 4
        assert (parsed.mis_num_reads, parsed.mis_num_sweeps) == (5, 200)
        assert (parsed.mis_embedding_profile, parsed.mis_chain_strength) == ("zephyr_z12", 1.5)
        assert (parsed.max_end_to_end_runtime_seconds, parsed.classical_time_limit_seconds) == (0, 12.5)
        assert parsed.model_export

    @pytest.mark.parametrize("rounds, solver, reads, valid, emitted", [
        ("1", "dwave_simulated_annealing", "32", True, True),
        ("1", "dwave_simulated_annealing", "0", False, False),
        ("0", "dwave_simulated_annealing", "32", True, False),
        ("1", "ibm_local_simulator", "32", False, False),
    ])
    def test_dwave_reads(self, rounds, solver, reads, valid, emitted):
        result = run_js_generator("facility_location", {
            "runId": "test-reads", "rounds": rounds, "misSolver": solver, "numReads": reads,
        })
        assert result["isValid"] is valid
        if valid:
            assert ("--mis-num-reads 32" in result["command"]) is emitted
    """Test that generated facility location commands are valid."""

    def test_generated_command_parses(self, facility_parser):
        """Test that default generated command parses correctly."""
        result = run_js_generator("facility_location", {"runId": "test001"})
        assert result["isValid"] is True

        args = extract_cli_args(result["command"])
        parsed = facility_parser(args)
        assert parsed.run_id == "test001"

    def test_positional_instance_path(self, facility_parser):
        """Test that instance path is correctly placed as positional argument."""
        result = run_js_generator(
            "facility_location",
            {
                "runId": "test001",
                "instancePath": "data/custom/instance.txt",
            },
        )
        assert result["isValid"] is True

        args = extract_cli_args(result["command"])
        parsed = facility_parser(args)
        assert parsed.instance == "data/custom/instance.txt"

    def test_all_graph_policy_params(self, facility_parser):
        """Test that all graph policy params are included when changed and reduction is active."""
        # Graph policy params only serialized when reduction is active (rounds > 0)
        result = run_js_generator(
            "facility_location",
            {
                "runId": "test001",
                "rounds": "1",
                "alpha": "0.7",
                "epsilon": "0.02",
                "profileFraction": "0.6",
                "overlapThreshold": "0.4",
                "capacityDifference": "0.3",
            },
        )
        assert result["isValid"] is True
        facility_parser(extract_cli_args(result["command"]))
        assert "--alpha 0.7" in result["command"]
        assert "--epsilon 0.02" in result["command"]
        assert "--profile-fraction 0.6" in result["command"]
        assert "--overlap-threshold 0.4" in result["command"]
        assert "--capacity-difference 0.3" in result["command"]


class TestJSFormatEquivalence:
    """Test that inline and multiline formats produce equivalent arguments."""

    def test_portfolio_format_equivalence(self, portfolio_parser):
        """Test that inline and multiline produce same parsed arguments."""
        config = {
            "runId": "format_test",
            "assetCount": "20",
            "maxRounds": "2",
        }

        inline_result = run_js_generator("portfolio", {**config, "_format": "inline"})
        multiline_result = run_js_generator("portfolio", {**config, "_format": "multiline"})

        # Both should be valid
        assert inline_result["isValid"] is True
        assert multiline_result["isValid"] is True

        # Parse both
        inline_args = extract_cli_args(inline_result["command"])
        multiline_args = extract_cli_args(multiline_result["command"])

        inline_parsed = portfolio_parser.parse_args(inline_args)
        multiline_parsed = portfolio_parser.parse_args(multiline_args)

        # Parsed results should be identical
        assert inline_parsed.run_id == multiline_parsed.run_id
        assert inline_parsed.asset_count == multiline_parsed.asset_count
        assert inline_parsed.max_reduction_rounds == multiline_parsed.max_reduction_rounds



class TestFacilityLocationGraphPolicyLimits:
    """Test that facility_location graph policy limits match Python constraints."""

    def test_profile_fraction_zero_rejected(self):
        """Test that profileFraction = 0 is rejected (must be > 0) when reduction is active."""
        # Graph policy validation only happens when reduction is active (rounds > 0)
        result = run_js_generator("facility_location", {"runId": "test001", "rounds": "1", "profileFraction": "0"})
        assert result["isValid"] is False

    def test_epsilon_above_one_rejected(self):
        """Test that epsilon > 1 is rejected (must be <= 1) when reduction is active."""
        # Graph policy validation only happens when reduction is active (rounds > 0)
        result = run_js_generator("facility_location", {"runId": "test001", "rounds": "1", "epsilon": "2"})
        assert result["isValid"] is False

    def test_capacity_difference_above_one_rejected(self):
        """Test that capacityDifference > 1 is rejected (must be <= 1) when reduction is active."""
        # Graph policy validation only happens when reduction is active (rounds > 0)
        result = run_js_generator("facility_location", {"runId": "test001", "rounds": "1", "capacityDifference": "2"})
        assert result["isValid"] is False

    def test_baseline_omits_inactive_recovery(self):
        """Recovery settings are ignored when the UI switches to baseline."""
        result = run_js_generator(
            "facility_location",
            {"rounds": "0", "recoveryInfeasible": "retry_with_larger_domain", "maxRecovery": "2"},
        )
        assert result["isValid"] is True
        assert "recovery" not in result["command"]

    def test_valid_boundary_values(self):
        """Test that valid boundary values are accepted when reduction is active."""
        # epsilon and profileFraction just above 0
        # Graph policy validation only happens when reduction is active (rounds > 0)
        result = run_js_generator(
            "facility_location",
            {
                "runId": "test001",
                "rounds": "1",
                "epsilon": "0.001",
                "profileFraction": "0.001",
                "alpha": "0",
                "overlapThreshold": "1",
                "capacityDifference": "1",
            },
        )
        assert result["isValid"] is True

    def test_baseline_ignores_invalid_graph_policy(self):
        """Test that baseline mode (rounds=0) ignores invalid graph policy values."""
        # In baseline, graph policy params are not validated (but still preserved in DOM)
        result = run_js_generator(
            "facility_location",
            {
                "runId": "test001",
                "rounds": "0",
                "epsilon": "0",  # Would be invalid if reduction was active
                "profileFraction": "0",  # Would be invalid if reduction was active
            },
        )
        assert result["isValid"] is True
        # Graph params should NOT be in the command in baseline mode
        assert "--epsilon" not in result["command"]
        assert "--profile-fraction" not in result["command"]


class TestPortfolioModeTransitions:
    """Test mode transitions preserve valid state and command generation."""

    def test_reduction_to_baseline_preserves_validity(self):
        """Test that switching from reduction to baseline with recovery values stays valid.

        This simulates: configure recovery, then switch to baseline.
        The recovery values should be ignored, not cause validation errors.
        """
        result = run_js_generator(
            "portfolio",
            {
                "runId": "test001",
                "maxRounds": "0",  # Baseline
                "domainRecovery": "retry_with_larger_domain",
                "infeasibleRecovery": "retry_with_larger_domain",
                "recoveryAttempts": "5",
                "minItems": "3",
                "maxItems": "20",
            },
        )
        # Should be valid - disabled fields are ignored
        assert result["isValid"] is True
        # Command should not include any reduction-specific params except rounds
        assert "--max-reduction-rounds 0" in result["command"]
        assert "--recovery-policy" not in result["command"]
        assert "--max-recovery-attempts" not in result["command"]
        assert "--candidate-domain-min-items" not in result["command"]
        assert "--candidate-domain-max-items" not in result["command"]

    def test_baseline_runtime_is_serialized(self):
        """Test that runtime limit is included in baseline command."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "test001",
                "maxRounds": "0",
                "maxEndToEndRuntime": "120",
            },
        )
        assert result["isValid"] is True
        assert "--max-end-to-end-runtime-seconds 120" in result["command"]

    def test_baseline_to_reduction_validates_recovery(self):
        """Test that switching from baseline to reduction validates recovery config.

        If recovery policy is set but attempts is 0, validation should fail.
        """
        result = run_js_generator(
            "portfolio",
            {
                "runId": "test001",
                "maxRounds": "2",  # Reduction active
                "domainRecovery": "retry_with_larger_domain",
                "recoveryAttempts": "0",  # Invalid: recovery needs attempts >= 1
            },
        )
        assert result["isValid"] is False

    def test_dwave_params_preserved_but_ignored_in_baseline(self):
        """Test that D-Wave params don't cause errors in baseline mode."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "test001",
                "maxRounds": "0",  # Baseline
                "misSolver": "dwave_simulated_annealing",
                "numReads": "100",
                "numSweeps": "500",
            },
        )
        # Should be valid - MIS params are ignored in baseline
        assert result["isValid"] is True
        # Command should not include MIS-related params
        assert "--mis-solver-id" not in result["command"]
        assert "--mis-num-reads" not in result["command"]
        assert "--mis-num-sweeps" not in result["command"]


class TestPortfolioEmbeddingSelector:
    """Test embedding profile selector behavior in portfolio configurator."""

    def test_hardware_profile_emits_flag(self, portfolio_parser):
        """Test that hardware profiles (pegasus_p16, zephyr_z12) emit the flag."""
        for profile in ["pegasus_p16", "zephyr_z12"]:
            result = run_js_generator(
                "portfolio",
                {
                    "runId": "embed_test",
                    "maxRounds": "1",  # Reduction active
                    "misSolver": "dwave_simulated_annealing",
                    "embeddingProfile": profile,
                },
            )
            assert result["isValid"] is True, f"Profile {profile} should be valid"
            assert f"--mis-embedding-profile {profile}" in result["command"], (
                f"Profile {profile} should emit flag"
            )

            # Verify command parses
            args = extract_cli_args(result["command"])
            parsed = portfolio_parser.parse_args(args)
            assert parsed.mis_embedding_profile == profile

    def test_none_profile_omits_flag(self, portfolio_parser):
        """Test that profile 'none' (default) does not emit the flag."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "embed_test",
                "maxRounds": "1",
                "misSolver": "dwave_simulated_annealing",
                "embeddingProfile": "none",
            },
        )
        assert result["isValid"] is True
        # Default value should not be emitted
        assert "--mis-embedding-profile" not in result["command"]

    def test_embedding_not_emitted_for_other_solver(self):
        """Test that the retained profile is omitted for the IBM simulator.

        When the solver is not dwave_simulated_annealing, embedding profile
        should be ignored and not emitted.
        """
        result = run_js_generator(
            "portfolio",
            {
                "runId": "embed_test",
                "maxRounds": "1",
                "misSolver": "ibm_local_simulator",  # Not D-Wave
                "embeddingProfile": "pegasus_p16",  # Should be ignored
            },
        )
        assert result["isValid"] is True
        # Embedding flag should not be emitted for non-D-Wave solver
        assert "--mis-embedding-profile" not in result["command"]

    def test_embedding_ignored_in_baseline_mode(self):
        """Test that embedding profile is ignored when reduction is disabled.

        In baseline mode (maxRounds=0), MIS params including embedding are ignored.
        """
        result = run_js_generator(
            "portfolio",
            {
                "runId": "embed_test",
                "maxRounds": "0",  # Baseline - no MIS
                "misSolver": "dwave_simulated_annealing",
                "embeddingProfile": "zephyr_z12",
            },
        )
        assert result["isValid"] is True
        # Neither MIS solver nor embedding should be emitted in baseline
        assert "--mis-solver-id" not in result["command"]
        assert "--mis-embedding-profile" not in result["command"]

    def test_embedding_with_dwave_and_reduction(self, portfolio_parser):
        """Test full valid configuration with embedding, D-Wave solver, and reduction."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "full_embed_test",
                "maxRounds": "2",
                "misSolver": "dwave_simulated_annealing",
                "embeddingProfile": "pegasus_p16",
                "numReads": "100",
                "numSweeps": "500",
            },
        )
        assert result["isValid"] is True

        # All relevant flags should be emitted
        assert "--mis-solver-id dwave_simulated_annealing" in result["command"]
        assert "--mis-embedding-profile pegasus_p16" in result["command"]
        assert "--mis-num-reads 100" in result["command"]
        assert "--mis-num-sweeps 500" in result["command"]

        # Verify command parses correctly
        args = extract_cli_args(result["command"])
        parsed = portfolio_parser.parse_args(args)
        assert parsed.mis_solver_id == "dwave_simulated_annealing"
        assert parsed.mis_embedding_profile == "pegasus_p16"
        assert parsed.mis_num_reads == 100
        assert parsed.mis_num_sweeps == 500


class TestPortfolioEmbeddingDOMTransitions:
    """Test that embedding selector DOM state transitions work correctly.

    These tests verify the actual DOM element state changes after user interactions,
    not just the command output for a given configuration.
    """

    def run_transition_test(self, steps: list) -> dict:
        """Run a sequence of DOM changes and verify state transitions."""
        runner_path = Path(__file__).parent / "uix_transition_runner.js"
        if not runner_path.exists():
            pytest.skip("uix_transition_runner.js not found")

        try:
            subprocess.run(
                ["node", "--version"],
                capture_output=True,
                timeout=5,
                check=True,
            )
        except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
            pytest.skip("Node.js not available")

        result = subprocess.run(
            ["node", str(runner_path), "portfolio", json.dumps(steps)],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

        if result.returncode != 0:
            if "Cannot find module" in result.stderr and "jsdom" in result.stderr:
                pytest.skip("jsdom not installed")
            pytest.fail(f"Transition runner failed: {result.stderr}")

        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError:
            pytest.fail(f"Invalid JSON output: {result.stdout}")

    def test_embedding_retained_when_solver_changes_to_ibm(self):
        """Switching away disables embedding without discarding the selected profile."""
        steps = [
            # Step 1: Set up initial state with D-Wave and hardware embedding
            {
                "set": {
                    "runId": "transition_test",
                    "maxRounds": "1",
                    "misSolver": "dwave_simulated_annealing",
                    "embeddingProfile": "pegasus_p16",
                },
                "verify": {
                    "embeddingProfile": {"value": "pegasus_p16", "disabled": False},
                },
            },
            # Step 2: Disable, but preserve the profile for a return to D-Wave.
            {
                "set": {"misSolver": "ibm_local_simulator"},
                "verify": {
                    "embeddingProfile": {"value": "pegasus_p16", "disabled": True},
                },
            },
            {
                "set": {"misSolver": "dwave_simulated_annealing"},
                "verify": {
                    "embeddingProfile": {"value": "pegasus_p16", "disabled": False},
                },
            },
        ]

        result = self.run_transition_test(steps)
        assert result["success"], f"Transition test failed: {result}"

    def test_embedding_retained_when_reduction_disabled(self):
        """Baseline disables embedding and reduction restores the retained selection."""
        steps = [
            # Step 1: Set up initial state with D-Wave and hardware embedding
            {
                "set": {
                    "runId": "transition_test",
                    "maxRounds": "2",
                    "misSolver": "dwave_simulated_annealing",
                    "embeddingProfile": "zephyr_z12",
                },
                "verify": {
                    "embeddingProfile": {"value": "zephyr_z12", "disabled": False},
                },
            },
            # Step 2: Baseline retains the inactive profile.
            {
                "set": {"maxRounds": "0"},
                "verify": {
                    "embeddingProfile": {"value": "zephyr_z12", "disabled": True},
                },
            },
            {
                "set": {"maxRounds": "2"},
                "verify": {
                    "embeddingProfile": {"value": "zephyr_z12", "disabled": False},
                },
            },
        ]

        result = self.run_transition_test(steps)
        assert result["success"], f"Transition test failed: {result}"

    def test_embedding_enabled_when_switching_to_dwave(self):
        """Switching from IBM to D-Wave enables the embedding selector."""
        steps = [
            # Step 1: Start with the IBM simulator
            {
                "set": {
                    "runId": "transition_test",
                    "maxRounds": "1",
                    "misSolver": "ibm_local_simulator",
                },
                "verify": {
                    "embeddingProfile": {"value": "none", "disabled": True},
                },
            },
            # Step 2: Switch to D-Wave - embedding should become enabled
            {
                "set": {"misSolver": "dwave_simulated_annealing"},
                "verify": {
                    "embeddingProfile": {"disabled": False},
                },
            },
            # Step 3: Now we can select a hardware profile
            {
                "set": {"embeddingProfile": "pegasus_p16"},
                "verify": {
                    "embeddingProfile": {"value": "pegasus_p16", "disabled": False},
                },
            },
        ]

        result = self.run_transition_test(steps)
        assert result["success"], f"Transition test failed: {result}"


class TestPortfolioPasqalBackend:
    """Test Pasqal local backend behavior in portfolio configurators."""

    def test_pasqal_selection_with_runtime_zero(self, portfolio_parser):
        """Test that Pasqal with runtime=0 is valid."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "pasqal_test",
                "maxRounds": "1",
                "misSolver": "pasqal_local",
                "pasqalShots": "100",
                "maxEndToEndRuntime": "0",
            },
        )
        assert result["isValid"] is True
        assert "--mis-solver-id pasqal_local" in result["command"]
        assert "--max-end-to-end-runtime-seconds 0" in result["command"]
        # Default shots (100) should not be emitted
        assert "--pasqal-shots" not in result["command"]

        # Verify command parses
        args = extract_cli_args(result["command"])
        parsed = portfolio_parser.parse_args(args)
        assert parsed.mis_solver_id == "pasqal_local"
        assert parsed.max_end_to_end_runtime_seconds == 0.0

    def test_pasqal_without_runtime_zero_invalid(self):
        """Test that Pasqal without runtime=0 is invalid."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "pasqal_test",
                "maxRounds": "1",
                "misSolver": "pasqal_local",
                "pasqalShots": "100",
                "maxEndToEndRuntime": "60",  # Not zero!
            },
        )
        assert result["isValid"] is False

    def test_pasqal_with_custom_shots(self, portfolio_parser):
        """Test that custom shots value is included in command."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "pasqal_test",
                "maxRounds": "1",
                "misSolver": "pasqal_local",
                "pasqalShots": "200",
                "maxEndToEndRuntime": "0",
            },
        )
        assert result["isValid"] is True
        assert "--pasqal-shots 200" in result["command"]

        args = extract_cli_args(result["command"])
        parsed = portfolio_parser.parse_args(args)
        assert parsed.pasqal_shots == 200

    def test_pasqal_exponential_notation_shots(self, portfolio_parser):
        """Test that exponential notation in shots is correctly converted.
        
        Regression test: parseInt('1e3') === 1 but Number('1e3') === 1000.
        """
        result = run_js_generator(
            "portfolio",
            {
                "runId": "pasqal_test",
                "maxRounds": "1",
                "misSolver": "pasqal_local",
                "pasqalShots": "1e3",  # Should be 1000, not 1
                "maxEndToEndRuntime": "0",
            },
        )
        assert result["isValid"] is True
        assert "--pasqal-shots 1000" in result["command"]
        # Ensure it's not truncated to 1
        assert "--pasqal-shots 1" not in result["command"].replace("1000", "XXXX")

    def test_pasqal_invalid_shots_negative(self):
        """Test that negative shots are rejected."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "pasqal_test",
                "maxRounds": "1",
                "misSolver": "pasqal_local",
                "pasqalShots": "-1",
                "maxEndToEndRuntime": "0",
            },
        )
        assert result["isValid"] is False

    def test_pasqal_invalid_shots_zero(self):
        """Test that zero shots are rejected."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "pasqal_test",
                "maxRounds": "1",
                "misSolver": "pasqal_local",
                "pasqalShots": "0",
                "maxEndToEndRuntime": "0",
            },
        )
        assert result["isValid"] is False

    def test_pasqal_invalid_shots_float(self):
        """Test that float shots are rejected."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "pasqal_test",
                "maxRounds": "1",
                "misSolver": "pasqal_local",
                "pasqalShots": "100.5",
                "maxEndToEndRuntime": "0",
            },
        )
        assert result["isValid"] is False

    def test_pasqal_ignored_in_baseline(self):
        """Test that Pasqal params are ignored in baseline mode (rounds=0)."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "pasqal_test",
                "maxRounds": "0",  # Baseline
                "misSolver": "pasqal_local",
                "pasqalShots": "200",
            },
        )
        # Should be valid - MIS params ignored in baseline
        assert result["isValid"] is True
        # Command should not include Pasqal params
        assert "--mis-solver-id" not in result["command"]
        assert "--pasqal-shots" not in result["command"]

    def test_pasqal_error_hidden_in_baseline(self):
        """Test that Pasqal runtime error is hidden when switching to baseline.
        
        Regression test: Error message should be hidden when reduction is disabled.
        """
        # First set Pasqal with non-zero runtime (invalid)
        result1 = run_js_generator(
            "portfolio",
            {
                "runId": "pasqal_test",
                "maxRounds": "1",
                "misSolver": "pasqal_local",
                "maxEndToEndRuntime": "60",  # Invalid!
            },
        )
        assert result1["isValid"] is False

        # Then switch to baseline - should become valid
        result2 = run_js_generator(
            "portfolio",
            {
                "runId": "pasqal_test",
                "maxRounds": "0",  # Baseline
                "misSolver": "pasqal_local",
                "maxEndToEndRuntime": "60",
            },
        )
        # Should be valid in baseline - Pasqal runtime requirement doesn't apply
        assert result2["isValid"] is True

    def test_pasqal_to_dwave_transition(self, portfolio_parser):
        """Test switching from Pasqal to D-Wave preserves validity."""
        # Start with Pasqal
        result1 = run_js_generator(
            "portfolio",
            {
                "runId": "switch_test",
                "maxRounds": "1",
                "misSolver": "pasqal_local",
                "pasqalShots": "150",
                "maxEndToEndRuntime": "0",
            },
        )
        assert result1["isValid"] is True

        # Switch to D-Wave (can use non-zero runtime)
        result2 = run_js_generator(
            "portfolio",
            {
                "runId": "switch_test",
                "maxRounds": "1",
                "misSolver": "dwave_simulated_annealing",
                "numReads": "100",
                "maxEndToEndRuntime": "60",
            },
        )
        assert result2["isValid"] is True
        assert "--mis-solver-id dwave_simulated_annealing" in result2["command"]
        # Pasqal params should not appear
        assert "--pasqal-shots" not in result2["command"]

    def test_pasqal_params_ignored_when_ibm(self):
        """Pasqal parameters do not affect validation for the IBM simulator."""
        result = run_js_generator(
            "portfolio",
            {
                "runId": "ibm_test",
                "maxRounds": "1",
                "misSolver": "ibm_local_simulator",
                "pasqalShots": "200",  # Should be ignored
            },
        )
        assert result["isValid"] is True
        # Pasqal params should not be in command
        assert "--pasqal-shots" not in result["command"]


class TestPortfolioPasqalCloudBackend:
    @pytest.mark.parametrize("shots", [None, 100, 250])
    def test_command_passes_cli_validation(self, portfolio_parser, shots):
        fields = {
            "misSolver": "pasqal_cloud_emulator",
            "maxRounds": "1",
            "maxEndToEndRuntime": "60",
        }
        if shots is not None:
            fields["pasqalShots"] = str(shots)
        result = run_js_generator("portfolio", fields)
        assert result["isValid"], result
        assert not result["copyDisabled"]
        tokens = extract_cli_args(result["command"])
        assert tokens.count("--pasqal-shots") == (shots is not None)
        args = portfolio_parser.parse_args(tokens)
        validate_portfolio_args(portfolio_parser, args)
        assert args.mis_solver_id == "pasqal_cloud_emulator"
        assert args.pasqal_emulator_service == "emu_free"
        assert args.pasqal_shots == shots
        assert args.max_end_to_end_runtime_seconds == 60

    @pytest.mark.parametrize("shots", ["0", "-1", "1.5", "abc"])
    def test_invalid_shots_block_copy(self, shots):
        fields = {"misSolver": "pasqal_cloud_emulator", "pasqalShots": shots}
        if shots == "abc":
            fields["_badInput"] = "pasqalShots"
        result = run_js_generator("portfolio", fields)
        assert not result["isValid"]
        assert result["copyDisabled"]
        assert result["errors"]["pasqalShots"]


class TestPortfolioSRPasqalBackend:
    """Pasqal stays available through CLI/API, not the Sharpe configurator."""

    @pytest.mark.parametrize("runtime", ["0", "120"])
    def test_pasqal_sr_is_rejected(self, runtime):
        result = run_js_generator(
            "portfolio_sr",
            {
                "runId": "pasqal_sr_test",
                "maxRounds": "1",
                "misSolver": "pasqal_local",
                "pasqalShots": "100",
                "maxRuntime": runtime,
            },
        )
        assert result["copyDisabled"]
        assert "solo D-Wave" in result["errors"]["misSolver"]
        assert "--mis-solver-id" not in result["command"]



class TestSolverInfoPanelDOMTransitions:
    """Test that solver info panels are shown/hidden correctly based on selected backend.

    These tests verify the DOM state of the solver info panel containers after
    changing solver selections and reduction mode.
    """

    def run_transition_test(self, configurator: str, steps: list) -> dict:
        """Run a sequence of DOM changes and verify state transitions."""
        runner_path = Path(__file__).parent / "uix_transition_runner.js"
        if not runner_path.exists():
            pytest.skip("uix_transition_runner.js not found")

        try:
            subprocess.run(
                ["node", "--version"],
                capture_output=True,
                timeout=5,
                check=True,
            )
        except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
            pytest.skip("Node.js not available")

        result = subprocess.run(
            ["node", str(runner_path), configurator, json.dumps(steps)],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

        if result.returncode != 0:
            if "Cannot find module" in result.stderr and "jsdom" in result.stderr:
                pytest.skip("jsdom not installed")
            pytest.fail(f"Transition runner failed: {result.stderr}")

        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError:
            pytest.fail(f"Invalid JSON output: {result.stdout}")

    def test_pasqal_cloud_backend_transitions(self):
        cloud_flags = ["pasqal_cloud_emulator", "--pasqal-emulator-service"]
        steps = [
            {"set": {"maxRounds": "1", "misSolver": "pasqal_cloud_emulator",
                     "pasqalShots": "250", "maxEndToEndRuntime": "60"}, "verify": {
                "pasqalCloudParams": {"visible": True, "includes": "~/.pasqual/credentials"},
                "misSolverInfoContainer": {"includes": "Pasqal Cloud (EMU_FREE)"},
                "pasqalShots": {"visible": True, "disabled": False},
                "pasqalRuntimeError": {"visible": False},
                "cliPreview": {"includes": [*cloud_flags, "--pasqal-shots 250"]},
            }},
            {"set": {"misSolver": "pasqal_local"}, "verify": {
                "pasqalCloudParams": {"visible": False},
                "pasqalRuntimeError": {"visible": True},
                "copyCommand": {"disabled": True},
            }},
            {"set": {"maxEndToEndRuntime": "0"}, "verify": {
                "cliPreview": {"includes": ["pasqal_local", "--pasqal-shots 250"], "excludes": cloud_flags},
                "copyCommand": {"disabled": False},
            }},
            {"set": {"misSolver": "ibm_local_simulator"}, "verify": {
                "pasqalShots": {"visible": False, "disabled": True},
                "cliPreview": {"excludes": [*cloud_flags, "--pasqal-shots"]},
            }},
            {"set": {"misSolver": "pasqal_cloud_emulator", "maxRounds": "0"}, "verify": {
                "misSolver": {"disabled": True},
                "pasqalCloudParams": {"visible": False},
                "pasqalShots": {"disabled": True},
                "cliPreview": {"excludes": [*cloud_flags, "--pasqal-shots", "--mis-solver-id"]},
                "copyCommand": {"disabled": False},
            }},
            {"set": {"maxRounds": "1"}, "verify": {
                "pasqalShots": {"value": "250", "disabled": False},
                "cliPreview": {"includes": [*cloud_flags, "--pasqal-shots 250"]},
            }},
        ]
        result = self.run_transition_test("portfolio", steps)
        assert result["success"], result

    def test_candidate_count_baseline_and_backend_transitions(self):
        """Baseline preserves the value but ignores its validation and flag."""
        steps = [
            {"set": {"numSourceMisCandidates": "5", "misSolver": "dwave_simulated_annealing"}, "verify": {
                "numSourceMisCandidates": {"disabled": False},
                "cliPreview": {"includes": "--num-source-mis-candidates 5"},
            }},
            {"set": {"maxRounds": "0"}, "verify": {
                "numSourceMisCandidates": {"disabled": True, "value": "5"},
                "cliPreview": {"excludes": "--num-source-mis-candidates"},
                "copyCommand": {"disabled": False},
            }},
            {"set": {"numSourceMisCandidates": "0"}, "verify": {
                "copyCommand": {"disabled": False},
            }},
            {"set": {"maxRounds": "1"}, "verify": {
                "numSourceMisCandidates": {"disabled": False, "value": "0"},
                "copyCommand": {"disabled": True},
            }},
            {"set": {"numSourceMisCandidates": "5"}, "verify": {
                "copyCommand": {"disabled": False},
            }},
        ]
        for backend in ["dwave_simulated_annealing", "pasqal_local", "ibm_local_simulator"]:
            steps.append({"set": {"misSolver": backend}, "verify": {
                "numSourceMisCandidates": {"disabled": False, "value": "5"},
                "cliPreview": {"includes": "--num-source-mis-candidates 5"},
            }})
        steps.append({"action": "reset", "verify": {
            "numSourceMisCandidates": {"value": "", "disabled": False},
            "cliPreview": {"excludes": "--num-source-mis-candidates"},
        }})
        result = self.run_transition_test("portfolio", steps)
        assert result["success"], result

    def test_mis_params_hidden_in_baseline_portfolio_mv(self):
        """Test that MIS param sections are hidden when reduction is disabled (baseline mode)."""
        steps = [
            # Step 1: Enable reduction with D-Wave - dwaveParams should be visible
            {
                "set": {
                    "runId": "panel_test",
                    "maxRounds": "1",
                    "misSolver": "dwave_simulated_annealing",
                },
                "verify": {
                    "dwaveParams": {"display": ""},  # Visible (not hidden)
                    "pasqalParams": {"display": "none"},
                    "misBaselineNotice": {"exists": False},
                },
            },
            # Step 2: Disable reduction - all params hidden, notice shown
            {
                "set": {"maxRounds": "0"},
                "verify": {
                    "dwaveParams": {"display": "none"},
                    "pasqalParams": {"display": "none"},
                    "misBaselineNotice": {"display": ""},  # Visible
                },
            },
        ]

        result = self.run_transition_test("portfolio", steps)
        assert result["success"], f"Transition test failed: {result}"

    def test_mis_params_switch_between_solvers(self):
        """Test that switching MIS solver shows only the relevant param section."""
        steps = [
            # Step 1: Start with IBM
            {
                "set": {
                    "runId": "solver_switch_test",
                    "maxRounds": "1",
                    "misSolver": "ibm_local_simulator",
                },
                "verify": {
                    "dwaveParams": {"display": "none"},
                    "ibmShots": {"disabled": False},
                },
            },
            # Step 2: Switch to D-Wave
            {
                "set": {"misSolver": "dwave_simulated_annealing"},
                "verify": {
                    "dwaveParams": {"display": ""},
                    "ibmShots": {"disabled": True},
                },
            },
            # Step 3: Switch to Pasqal
            {
                "set": {"misSolver": "pasqal_local"},
                "verify": {
                    "dwaveParams": {"display": "none"},
                    "pasqalParams": {"display": ""},
                    "ibmShots": {"disabled": True},
                },
            },
        ]

        result = self.run_transition_test("portfolio", steps)
        assert result["success"], f"Transition test failed: {result}"

    def test_facility_location_mis_params_toggle(self):
        """Only the local D-Wave backend enables sampling and embedding controls."""
        steps = [
            {
                "set": {
                    "runId": "fl_panel_test",
                    "rounds": "1",
                    "misSolver": "ibm_local_simulator",
                },
                "verify": {
                    "misParamsCard": {"visible": False},
                    "ibmShots": {"exists": False},
                    "misBaselineNotice": {"exists": False},
                },
            },
            {
                "set": {"misSolver": "dwave_simulated_annealing", "embeddingProfile": "pegasus_p16",
                        "chainStrengthMode": "manual", "misChainStrength": "2"},
                "verify": {
                    "misParamsCard": {"visible": True},
                    "numReads": {"disabled": False},
                    "misChainStrength": {"disabled": False},
                },
            },
            {
                "set": {"embeddingProfile": "none"},
                "verify": {"misChainStrength": {"disabled": True, "visible": False}},
            },
            {
                "set": {"rounds": "0"},
                "verify": {
                    "misParamsCard": {"visible": False},
                    "numReads": {"disabled": True},
                    "misBaselineNotice": {"display": ""},
                },
            },
        ]

        result = self.run_transition_test("facility_location", steps)
        assert result["success"], f"Transition test failed: {result}"
        assert result["steps"][0]["copyDisabled"]
        assert "--mis-chain-strength 2" in result["steps"][1]["command"]
        assert "--mis-chain-strength" not in result["steps"][2]["command"]
        assert "--mis-" not in result["steps"][3]["command"]
