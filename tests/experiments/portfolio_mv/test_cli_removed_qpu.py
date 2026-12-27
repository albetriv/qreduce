"""Portfolio CLI rejects retired hardware paths without starting execution."""

import pytest

from qreduce.experiments.portfolio_mv import __main__ as cli
from qreduce.experiments.portfolio_mv import _cli, default_reduction_policy, execution
from qreduce.experiments.portfolio_mv.inputs import build_synthetic_portfolio_inputs


@pytest.mark.parametrize("arguments", [
    ["--run-id", "test", "--mis-solver-id", "pasqal_qpu"],
    ["--run-id", "test", "--pasqal-device-id", "old-device"],
    ["--run-id", "test", "--pasqal-cost-consent"],
    ["preflight", "--discover"],
    ["submit-preflight"],
])
def test_removed_cli_paths_are_rejected(monkeypatch, arguments):
    monkeypatch.setattr("sys.argv", ["portfolio_mv", *arguments])
    monkeypatch.setattr(execution, "run_portfolio_experiment", lambda **kwargs: pytest.fail("execution started"))
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2


def test_cli_help_lists_only_supported_pasqal_solvers(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--action", "run", "--help"])
    assert exc.value.code == 0
    help_text = capsys.readouterr().out
    assert "pasqal_local" in help_text
    assert "pasqal_cloud_emulator" in help_text
    assert "pasqal_qpu" not in help_text
    assert "--pasqal-device-id" not in help_text
    assert "--pasqal-cost-consent" not in help_text


def test_removed_solver_is_rejected_by_inputs():
    with pytest.raises(ValueError, match="Unsupported MIS solver"):
        build_synthetic_portfolio_inputs("test", mis_solver_id="pasqal_qpu")


def test_baseline_rejects_even_the_explicit_none_embedding_profile():
    from dataclasses import replace

    baseline = replace(default_reduction_policy(6), max_reduction_rounds=0)
    with pytest.raises(ValueError, match="--mis-embedding-profile requires active reduction"):
        build_synthetic_portfolio_inputs(
            "baseline", asset_count=6, reduction_policy=baseline, mis_embedding_profile="none",
        )


def test_recovery_dispatch_remains_available(monkeypatch):
    def recover(args):
        assert str(args.pasqal_reference) == "historic.json"
        return 17

    monkeypatch.setattr(_cli, "_recover_pasqal", recover)
    assert cli.main(["--action", "recover", "--provider", "pasqal", "--pasqal-reference", "historic.json"]) == 17


def test_historical_reference_recovery_is_read_only(monkeypatch, tmp_path, capsys):
    import json

    from qreduce.solving.mwis import pasqal_cloud_persistence as persistence

    reference_path = tmp_path / "historical.json"
    payload = {
        "schema_version": "1.2", "batch_id": "batch-123", "project_id": "project",
        "emulator_service": "qpu", "target_type": "qpu", "device_id": "OLD_DEVICE",
        "compiled_job_id": "compiled", "run_id": "run", "round_index": 0,
        "node_order": ["A"], "shots": 10, "atom_to_node_map": {"q0": "A"},
        "submission_timestamp": "2024-01-01", "pasqal_profile": "default",
        "sdk_version": "old", "job_ids": None,
    }
    reference_path.write_text(json.dumps(payload))
    original = reference_path.read_bytes()
    seen = {}

    def recover(batch_id, **kwargs):
        seen.update(batch_id=batch_id, **kwargs)
        return persistence.JobRecoveryResult(
            batch_id, "completed", True, True, {"1": 10}, ("A",), 10, 10,
            atom_order=("q0",),
        )

    monkeypatch.setattr(persistence, "_recover_batch", recover)
    assert cli.main(["--action", "recover", "--provider", "pasqal", "--pasqal-reference", str(reference_path)]) == 0
    assert seen["expected_device_type"] == "OLD_DEVICE"
    assert seen["project_id"] == "project"
    assert json.loads(capsys.readouterr().out)["counts"] == {"1": 10}
    assert reference_path.read_bytes() == original
