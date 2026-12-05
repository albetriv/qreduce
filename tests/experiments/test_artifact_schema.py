"""Verify the active experiment artifact contract independently of solver execution."""

import json

import pytest

from qreduce.artifacts.metadata import sha256_hex
from qreduce.experiments.artifacts import (
    ARTIFACT_SCHEMA_VERSION,
    ExperimentArtifactError,
    first_round_canonical_problem,
    load_experiment_run,
)


@pytest.fixture
def published_run(tmp_path):
    compiled = {"graph": {"node_ids": ["asset-a"], "edges": []}}
    round_zero = {
        "round_index": 0,
        "mis_compilation_result": {"compiled_job": {"compiled_problem": compiled}},
    }
    payloads = {
        "config_used.json": {"reduction": {"max_reduction_rounds": 1}},
        "experiment_metadata.json": {"description": "schema test"},
        "problem.json": {"asset_ids": ["asset-a"]},
        "run_result.json": {"final_retained_item_ids": ["asset-a"]},
        "round_00_result.json": round_zero,
    }
    manifest = {
        "artifact_schema_version": ARTIFACT_SCHEMA_VERSION,
        "experiment_id": "synthetic-portfolio",
        "run_id": "current",
        "created_at": "2026-01-01T00:00:00Z",
        "round_count": 1,
        "is_classical_only": False,
        "has_reduction": True,
        "files": {name: sha256_hex(value) for name, value in payloads.items()},
    }
    for name, value in {**payloads, "run_manifest.json": manifest}.items():
        (tmp_path / name).write_text(json.dumps(value), encoding="utf-8")
    return tmp_path, manifest, payloads, compiled


def test_current_schema_reads_payload_without_legacy_sidecar(published_run):
    directory, manifest, payloads, compiled = published_run
    # Unpublished legacy files are not part of this run's active schema.
    (directory / "canonical_mwis_problem.json").write_text("not JSON", encoding="utf-8")
    loaded = load_experiment_run(directory)
    assert loaded.schema_version == ARTIFACT_SCHEMA_VERSION
    assert loaded.manifest == manifest
    assert loaded.config == payloads["config_used.json"]
    assert loaded.experiment_metadata == payloads["experiment_metadata.json"]
    assert loaded.problem == payloads["problem.json"]
    assert loaded.result == payloads["run_result.json"]
    assert loaded.round_results == (payloads["round_00_result.json"],)
    assert first_round_canonical_problem(loaded) == compiled
    assert loaded.reduction_round_count == 1
    assert loaded.has_reduction and not loaded.is_classical_only


@pytest.mark.parametrize("version", ["1.0", "99", None, 1.1])
def test_loader_rejects_noncurrent_versions_before_reading_payloads(published_run, version):
    directory, manifest, _, _ = published_run
    if version is None:
        del manifest["artifact_schema_version"]
    else:
        manifest["artifact_schema_version"] = version
    (directory / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (directory / "run_result.json").write_text("not JSON", encoding="utf-8")
    with pytest.raises(ExperimentArtifactError, match=r"Unsupported artifact schema version .*expected '1\.1'"):
        load_experiment_run(directory)


@pytest.mark.parametrize("field", ["round_count", "is_classical_only"])
def test_loader_requires_active_manifest_fields(published_run, field):
    directory, manifest, _, _ = published_run
    del manifest[field]
    (directory / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ExperimentArtifactError, match=field):
        load_experiment_run(directory)


def _write_payload(directory, manifest, filename, value):
    (directory / filename).write_text(json.dumps(value), encoding="utf-8")
    manifest["files"][filename] = sha256_hex(value)


@pytest.mark.parametrize("round_count", [0, 2])
def test_round_count_must_match_published_rounds(published_run, round_count):
    directory, manifest, _, _ = published_run
    manifest.update(round_count=round_count, has_reduction=round_count > 0)
    (directory / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ExperimentArtifactError, match="round_count"):
        load_experiment_run(directory)


@pytest.mark.parametrize("filename, round_index", [
    ("round_00_result.json", 1),
    ("round_00_result.json", False),
    ("round_00_result.json", 0.0),
    ("round_01_result.json", 1),
])
def test_round_indices_must_match_payload_and_start_at_zero(published_run, filename, round_index):
    directory, manifest, _, _ = published_run
    del manifest["files"]["round_00_result.json"]
    _write_payload(directory, manifest, filename, {"round_index": round_index})
    (directory / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ExperimentArtifactError, match="round_index|round indices"):
        load_experiment_run(directory)


@pytest.mark.parametrize("filename", ["round_0_result.json", "round_02_result.json"])
def test_round_indices_must_be_contiguous_and_unique(published_run, filename):
    directory, manifest, _, _ = published_run
    _write_payload(directory, manifest, filename, {"round_index": int(filename.split("_")[1])})
    manifest["round_count"] = 2
    (directory / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ExperimentArtifactError, match="round indices"):
        load_experiment_run(directory)


@pytest.mark.parametrize("field, value", [("is_classical_only", True), ("has_reduction", False), ("has_reduction", 1)])
def test_loader_rejects_flags_inconsistent_with_a_published_round(published_run, field, value):
    directory, manifest, _, _ = published_run
    manifest[field] = value
    (directory / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ExperimentArtifactError, match=field):
        load_experiment_run(directory)


@pytest.mark.parametrize("max_rounds, is_classical_only", [(0, True), (1, False), (False, False)])
def test_zero_rounds_do_not_determine_baseline_mode(published_run, max_rounds, is_classical_only):
    directory, manifest, _, _ = published_run
    del manifest["files"]["round_00_result.json"]
    (directory / "round_00_result.json").unlink()
    _write_payload(directory, manifest, "config_used.json", {"reduction": {"max_reduction_rounds": max_rounds}})
    manifest.update(round_count=0, is_classical_only=is_classical_only, has_reduction=False)
    manifest_path = directory / "run_manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    loaded = load_experiment_run(directory)
    assert loaded.is_classical_only is is_classical_only
    assert not loaded.has_reduction

    manifest["is_classical_only"] = not is_classical_only
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ExperimentArtifactError, match="is_classical_only"):
        load_experiment_run(directory)