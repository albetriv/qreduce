"""Security regressions for read-only historical Pasqal references."""

import json

import pytest

from qreduce.solving.mwis import pasqal_cloud_persistence as persistence


def reference_data():
    return {
        "schema_version": "1.2", "batch_id": "batch-123", "project_id": "project",
        "emulator_service": "qpu", "target_type": "qpu", "device_id": "DEVICE",
        "compiled_job_id": "compiled", "run_id": "run", "round_index": 0,
        "node_order": ["A", "B"], "shots": 10,
        "atom_to_node_map": {"q0": "A", "q1": "B"},
        "submission_timestamp": "2024-01-01", "pasqal_profile": "default",
        "sdk_version": "old", "job_ids": None,
    }


@pytest.mark.parametrize("schema", ["1.0", "1.1", "1.2", "1.3"])
def test_missing_mapping_is_never_invented(tmp_path, schema):
    data = reference_data()
    data["schema_version"] = schema
    del data["atom_to_node_map"]
    path = tmp_path / "reference.json"
    path.write_text(json.dumps(data))
    with pytest.raises(persistence.PasqalCloudJobPersistenceError):
        persistence.load_job_reference(path)


@pytest.mark.parametrize("mapping", [{"q0": "A", "q1": "A"}, {"q0": "A"}, {"q0": "A", "q1": []}])
def test_invalid_mapping_rejected(mapping):
    data = reference_data()
    data["atom_to_node_map"] = mapping
    with pytest.raises(ValueError):
        persistence.PasqalCloudJobReference.from_dict(data)


@pytest.mark.parametrize("job_ids", [[], "job", [""], [1]])
def test_invalid_job_ids_not_silently_discarded(job_ids):
    data = reference_data()
    data["job_ids"] = job_ids
    with pytest.raises(ValueError):
        persistence.PasqalCloudJobReference.from_dict(data)


def test_explicit_conflicting_target_rejected_before_network(monkeypatch):
    data = reference_data()
    data["target_type"] = "emulator"
    reference = persistence.PasqalCloudJobReference.from_dict(data)
    monkeypatch.setattr(persistence, "_recover_batch", lambda *a, **kw: pytest.fail("network reached"))
    with pytest.raises(persistence.PasqalCloudJobRecoveryError):
        persistence.recover_job_results(reference)


def test_historical_recovery_uses_provider_atom_order(monkeypatch):
    reference = persistence.PasqalCloudJobReference.from_dict(reference_data())
    monkeypatch.setattr(persistence, "_recover_batch", lambda batch_id, **kwargs:
        persistence.JobRecoveryResult(batch_id, "completed", True, True, {"10": 10},
                                      reference.node_order, 10, 10, atom_order=("q1", "q0")))
    samples, _ = persistence.recover_job_to_samples(
        reference, compiled_job_id="compiled", compilation_params={}, weight_encoding_mode="classical_ranking")
    assert samples[0].delta == (0, 1)
    assert samples[0].source_backend_id == "pasqal_qpu"
