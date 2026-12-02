import io
import json
import os
import sqlite3
import tarfile
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from qreduce.solving.mwis import aws_braket_client as braket

ACCOUNT = "123456789012"
REGION = "us-west-2"
DEVICE = "arn:aws:braket:::device/quantum-simulator/amazon/sv1"
ROLE = f"arn:aws:iam::{ACCOUNT}:role/service-role/BraketExecution"
ARN = f"arn:aws:braket:{REGION}:{ACCOUNT}:job/ptf12/abc"
PAYLOAD = {
    "schema_version": 1,
    "device_arn": DEVICE,
    "qubo": {"linear": [-1.0], "quadratic": [], "offset": 0},
    "config": {"reps": 1, "max_evaluations": 4, "evaluation_shots": 100, "final_shots": 200},
}


@pytest.fixture
def options(tmp_path):
    return braket.BraketJobOptions(DEVICE, ROLE, "qreduce-braket-test", "ptf12", tmp_path / "runs/job.db",
                                   region=REGION, profile="work", max_runtime_seconds=930)


@pytest.fixture
def aws(monkeypatch, options):
    boto = Mock(region_name=REGION)
    boto._session = Mock()
    boto._session.get_scoped_config.return_value = {}
    sts, iam = Mock(), Mock()
    sts.get_caller_identity.return_value = {"Account": ACCOUNT}
    iam.get_role.return_value = {"Role": {"Arn": ROLE}}
    boto.client.side_effect = {"sts": sts, "iam": iam}.__getitem__
    session = Mock(region=REGION, boto_session=boto)
    session.get_default_jobs_role.return_value = ROLE
    session.default_bucket.return_value = options.bucket
    session.braket_client.get_device.return_value = {
        "deviceArn": DEVICE, "deviceStatus": "ONLINE", "deviceType": "SIMULATOR",
    }
    session.s3_client.get_bucket_location.return_value = {"LocationConstraint": REGION}
    jobs = Mock()
    jobs.create.return_value = SimpleNamespace(arn=ARN)
    boto_factory = Mock(return_value=boto)
    session_factory = Mock(return_value=session)
    monkeypatch.setattr(braket, "_sdk", lambda: (boto_factory, SimpleNamespace, jobs, session_factory,
                                                *([SimpleNamespace] * 4)))
    # Do not let a real ~/.cato affect tests.
    monkeypatch.setattr(Path, "home", lambda: options.journal_path.parent)
    return SimpleNamespace(boto=boto, boto_factory=boto_factory, session=session, session_factory=session_factory,
                           jobs=jobs, sts=sts, iam=iam)


def test_submit_packages_only_worker_and_payload_and_persists_arn(aws, options):
    client = braket.BraketJobClient(options.__dict__)
    staged = []

    def create(**kwargs):
        assert not kwargs["wait_until_complete"]
        assert kwargs["role_arn"] == ROLE
        assert kwargs["device"] == DEVICE
        assert kwargs["aws_session"] is aws.session
        assert kwargs["entry_point"] == "qreduce_braket_job.aws_braket_worker:main"
        package = Path(kwargs["source_module"])
        assert sorted(path.name for path in package.iterdir()) == ["aws_braket_worker.py", "qaoa_core.py"]
        inputs = Path(kwargs["input_data"]["payload"])
        assert json.loads((inputs / "payload.json").read_text()) == PAYLOAD
        correlation = kwargs["tags"]["qreduce-correlation-id"]
        prefix = f"s3://{options.bucket}/qreduce/braket/ptf12/{correlation}"
        assert kwargs["code_location"] == f"{prefix}/script"
        assert kwargs["checkpoint_config"].s3Uri == f"{prefix}/checkpoints"
        assert kwargs["output_data_config"].s3Path == f"{prefix}/data"
        assert kwargs["stopping_condition"].maxRuntimeInSeconds == 930
        # A concurrent process sees the intent before the provider call returns.
        with pytest.raises(braket.BraketUncertainSubmission, match=correlation):
            braket.BraketJobClient(options).submit(PAYLOAD)
        staged.extend([package, inputs])
        return SimpleNamespace(arn=ARN)

    aws.jobs.create.side_effect = create
    assert client.submit(PAYLOAD) == ARN
    assert options.journal_path.is_file()
    assert not any(path.exists() for path in staged)
    assert braket.BraketJobClient(options).recover() == ARN
    assert braket.BraketJobClient(options).submit(PAYLOAD) == ARN
    with pytest.raises(braket.BraketClientError, match="different payload"):
        client.submit({**PAYLOAD, "config": {}})
    with pytest.raises(braket.BraketClientError, match="different Braket options"):
        braket.BraketJobClient(replace(options, bucket="another-bucket")).recover()
    aws.jobs.create.assert_called_once()
    aws.boto_factory.assert_called_once_with(profile_name="work", region_name=REGION)
    assert aws.session_factory.call_args.kwargs["default_bucket"] == options.bucket


def test_ambiguous_submit_requires_exact_paginated_recovery(aws, options):
    client = braket.BraketJobClient(options)
    aws.jobs.create.side_effect = TimeoutError
    with pytest.raises(braket.BraketUncertainSubmission) as exception:
        client.submit(PAYLOAD)
    tags = {"qreduce-correlation-id": exception.value.correlation_id}
    matching = {"jobArn": ARN, "jobName": options.job_name, "tags": tags, "device": DEVICE}
    paginator = aws.session.braket_client.get_paginator.return_value
    paginator.paginate.return_value = [{"jobs": [{**matching, "tags": {}}]}]
    assert client.recover() is None
    with pytest.raises(braket.BraketUncertainSubmission):
        client.submit(PAYLOAD)
    paginator.paginate.return_value = [{"jobs": [{**matching, "device": "other"}]}, {"jobs": [matching]}]
    assert braket.BraketJobClient(options).recover() == ARN
    paginator.paginate.assert_called_with(filters=[{"name": "jobName", "operator": "EQUAL", "values": ["ptf12"]}])
    assert client.submit(PAYLOAD) == ARN
    aws.jobs.create.assert_called_once()


def test_recover_refuses_multiple_matches(aws, options):
    client = braket.BraketJobClient(options)
    aws.jobs.create.side_effect = TimeoutError
    with pytest.raises(braket.BraketUncertainSubmission) as exception:
        client.submit(PAYLOAD)
    record = {"jobArn": ARN, "jobName": options.job_name, "device": DEVICE,
              "tags": {"qreduce-correlation-id": exception.value.correlation_id}}
    aws.session.braket_client.get_paginator.return_value.paginate.return_value = [
        {"jobs": [record, {**record, "jobArn": ARN + "-second"}]},
    ]
    with pytest.raises(braket.BraketClientError, match="multiple"):
        client.recover()


def test_recover_validates_payload_without_reloading_worker(aws, options, monkeypatch):
    client = braket.BraketJobClient(options)
    assert client.submit(PAYLOAD) == ARN
    aws.boto_factory.reset_mock()
    monkeypatch.setattr(braket, "_SOURCE_FILES", ("not-installed-anymore.py",))
    assert client.recover(payload=dict(reversed(list(PAYLOAD.items())))) == ARN
    with pytest.raises(braket.BraketClientError, match="different payload"):
        client.recover(payload={**PAYLOAD, "config": {}})
    aws.boto_factory.assert_not_called()
    aws.jobs.create.assert_called_once()


def test_unresolved_recovery_rejects_mismatched_payload_before_search(aws, options):
    client = braket.BraketJobClient(options)
    aws.jobs.create.side_effect = TimeoutError
    with pytest.raises(braket.BraketUncertainSubmission):
        client.submit(PAYLOAD)
    aws.boto_factory.reset_mock()
    with pytest.raises(braket.BraketClientError, match="different payload"):
        client.recover(payload={**PAYLOAD, "config": {}})
    aws.boto_factory.assert_not_called()
    aws.session.braket_client.get_paginator.assert_not_called()


def test_legacy_journal_requires_explicit_unbound_recovery(aws, options):
    client = braket.BraketJobClient(options)
    assert client.submit(PAYLOAD) == ARN
    with sqlite3.connect(options.journal_path) as db:
        db.execute("ALTER TABLE braket_job DROP COLUMN payload_hash")
    aws.boto_factory.reset_mock()
    assert client.recover() == ARN
    with pytest.raises(braket.BraketClientError, match="no payload digest"):
        client.recover(payload=PAYLOAD)
    aws.boto_factory.assert_not_called()


def test_preflight_is_read_only(aws, options):
    summary = braket.BraketJobClient(options).preflight()
    assert summary == {"region": REGION, "account_id": ACCOUNT, "device_arn": DEVICE,
                       "device_status": "ONLINE", "device_type": "SIMULATOR",
                       "bucket": options.bucket, "bucket_verified": True, "role_arn": ROLE, "qubit_count": None,
                       "shots_range": None, "connectivity": None, "hybrid_jobs_supported": None,
                       "execution_windows": None, "required_gates": None}
    aws.iam.get_role.assert_called_once_with(RoleName="BraketExecution")
    aws.session.s3_client.get_bucket_location.assert_called_once_with(Bucket=options.bucket)
    aws.jobs.create.assert_not_called()
    assert not options.journal_path.exists()


def test_sdk_defaults_and_recovery_keep_original_bucket(aws, options):
    automatic = replace(options, role_arn=None, bucket=None)
    client = braket.BraketJobClient(automatic)
    report = client.preflight()
    assert (report["role_arn"], report["bucket"], report["bucket_verified"]) == (ROLE, None, False)
    aws.session.get_default_jobs_role.assert_called_once()
    aws.session.default_bucket.assert_not_called()
    aws.session.s3_client.get_bucket_location.assert_not_called()
    aws.jobs.create.assert_not_called()
    assert not options.journal_path.exists()

    assert client.submit(PAYLOAD) == ARN
    kwargs = aws.jobs.create.call_args.kwargs
    assert kwargs["role_arn"] == ROLE
    assert kwargs["output_data_config"].s3Path.startswith(f"s3://{options.bucket}/")
    aws.session.default_bucket.assert_called_once()
    aws.session.default_bucket.side_effect = AssertionError("must not resolve defaults during recovery")
    aws.session.get_default_jobs_role.side_effect = AssertionError("must not resolve defaults during recovery")
    restored = braket.BraketJobClient(automatic)
    assert restored.recover(payload=PAYLOAD) == ARN
    aws.session.s3_client.get_object.return_value = {"Body": io.BytesIO(b"{}"), "ContentLength": 2}
    assert restored.partial_evaluations(ARN) == {}
    assert aws.session.s3_client.get_object.call_args.kwargs["Bucket"] == options.bucket
    aws.sts.get_caller_identity.return_value = {"Account": "000000000000"}
    with pytest.raises(braket.BraketClientError, match="caller account differs"):
        restored.cancel(ARN)
    aws.jobs.return_value.cancel.assert_not_called()


def test_legacy_journal_recovers_verified_job_binding(aws, options):
    assert braket.BraketJobClient(options).submit(PAYLOAD) == ARN
    kwargs = aws.jobs.create.call_args.kwargs
    with sqlite3.connect(options.journal_path) as db:
        db.execute("ALTER TABLE braket_job DROP COLUMN resource_binding")
    client = braket.BraketJobClient(replace(options, role_arn=None, bucket=None))
    with pytest.raises(braket.BraketClientError, match="legacy journal requires recovery"):
        client.submit(PAYLOAD)
    job = {"jobArn": ARN, "roleArn": ROLE, "deviceConfig": {"device": DEVICE},
           "tags": kwargs["tags"], "outputDataConfig": {"s3Path": kwargs["output_data_config"].s3Path}}
    aws.session.braket_client.get_job.return_value = {**job, "outputDataConfig": {
        "s3Path": job["outputDataConfig"]["s3Path"].replace(options.bucket, "another-bucket")}}
    with pytest.raises(braket.BraketClientError, match="different Braket options"):
        client.recover(payload=PAYLOAD)
    aws.session.braket_client.get_job.return_value = job
    assert client.recover(payload=PAYLOAD) == ARN
    assert client.submit(PAYLOAD) == ARN
    aws.jobs.create.assert_called_once()
    aws.session.default_bucket.assert_not_called()
    aws.session.get_default_jobs_role.assert_not_called()


@pytest.fixture
def gate_capabilities():
    return {
        "action": {"braket.ir.openqasm.program": {
            "actionType": "braket.ir.openqasm.program",
            "supportedOperations": ["h", "rx", "phaseshift", "cphaseshift"],
        }},
        "paradigm": {"qubitCount": 3, "connectivity": {
            "fullyConnected": False, "connectivityGraph": {"0": ["1"], "1": ["0", "2"], "2": ["1"]},
        }},
        "service": {"shotsRange": [100, 200]},
    }


def test_preflight_reports_online_qpu_metadata(aws, options, gate_capabilities):
    device_arn = f"arn:aws:braket:{REGION}::device/qpu/example/chip"
    get_device = aws.session.braket_client.get_device
    get_device.return_value = {
        "deviceArn": device_arn, "deviceStatus": "ONLINE", "deviceType": "QPU",
        "deviceCapabilities": json.dumps(gate_capabilities),
        "deviceQueueInfo": [{"queue": "JOBS_QUEUE", "queueSize": "0"}],
    }
    summary = braket.BraketJobClient(replace(options, device_arn=device_arn)).preflight(
        qubit_count=3, shots=[100, 200],
    )
    assert summary["device_type"] == "QPU"
    assert summary["qubit_count"] == 3
    assert summary["shots_range"] == [100, 200]
    assert summary["connectivity"] == gate_capabilities["paradigm"]["connectivity"]
    assert summary["hybrid_jobs_supported"] is True
    get_device.assert_called_once_with(deviceArn=device_arn)
    aws.jobs.create.assert_not_called()
    assert not options.journal_path.exists()


def test_ionq_preflight_requires_decomposed_gates(aws, options, gate_capabilities):
    arn = f"arn:aws:braket:{REGION}::device/qpu/ionq/Forte-Enterprise-1"
    device = {"deviceArn": arn, "deviceStatus": "ONLINE", "deviceType": "QPU",
              "deviceCapabilities": gate_capabilities}
    aws.session.braket_client.get_device.return_value = device
    client = braket.BraketJobClient(replace(options, device_arn=arn))
    with pytest.raises(braket.BraketPreflightError, match="required gates: cnot, rz"):
        client.preflight(qubit_count=3, shots=[128, 128])
    gate_capabilities["action"]["braket.ir.openqasm.program"]["supportedOperations"] = ["h", "rx", "rz", "cnot"]
    assert client.preflight(qubit_count=3, shots=[128, 128])["required_gates"] == ["cnot", "h", "rx", "rz"]
    aws.jobs.create.assert_not_called()


@pytest.mark.parametrize(("kwargs", "match"), [
    ({"qubit_count": 4}, "exceed device capacity"),
    ({"shots": (99, 200)}, "outside device range"),
    ({"shots": (100, 201)}, "outside device range"),
])
def test_preflight_rejects_capacity_and_shot_mismatches(aws, options, gate_capabilities, kwargs, match):
    aws.session.braket_client.get_device.return_value["deviceCapabilities"] = json.dumps(gate_capabilities)
    with pytest.raises(braket.BraketPreflightError, match=match) as exception:
        braket.BraketJobClient(options).preflight(**kwargs)
    assert exception.value.step == "Braket device"
    aws.jobs.create.assert_not_called()


@pytest.mark.parametrize(("field", "value", "kwargs", "match"), [
    ("deviceStatus", "OFFLINE", {}, "not online"),
    ("deviceType", None, {}, "valid deviceType"),
    ("deviceCapabilities", "{", {}, "deviceCapabilities JSON"),
    ("deviceCapabilities", "{}", {"qubit_count": 1}, "gate-model circuit action"),
    ("deviceCapabilities", '{"action":{"braket.ir.jaqcd.program":{}}}',
     {"qubit_count": 1}, "OpenQASM"),
])
def test_preflight_rejects_bad_device_metadata(aws, options, field, value, kwargs, match):
    aws.session.braket_client.get_device.return_value[field] = value
    with pytest.raises(braket.BraketPreflightError, match=match) as exception:
        braket.BraketJobClient(options).preflight(**kwargs)
    assert exception.value.step == "Braket device"


@pytest.mark.parametrize(("section", "field", "value", "kwargs", "match"), [
    ("paradigm", "qubitCount", None, {"qubit_count": 1}, "qubit count"),
    ("paradigm", "qubitCount", True, {}, "paradigm.qubitCount"),
    ("paradigm", "connectivity", {"fullyConnected": False}, {}, "connectivityGraph"),
    ("service", "shotsRange", [200, 100], {}, "service.shotsRange"),
    ("service", "shotsRange", None, {"shots": (100, 200)}, "shots range"),
])
def test_preflight_rejects_unverifiable_requirements_and_malformed_limits(
    aws, options, gate_capabilities, section, field, value, kwargs, match,
):
    gate_capabilities[section][field] = value
    aws.session.braket_client.get_device.return_value["deviceCapabilities"] = json.dumps(gate_capabilities)
    with pytest.raises(braket.BraketPreflightError, match=match):
        braket.BraketJobClient(options).preflight(**kwargs)


@pytest.mark.parametrize("kwargs", [
    {"qubit_count": True}, {"qubit_count": 0}, {"qubit_count": 3.5},
    {"shots": 100}, {"shots": []}, {"shots": (100, False)}, {"shots": [100, 0]},
])
def test_preflight_rejects_invalid_requirements_without_aws(aws, options, kwargs):
    with pytest.raises(ValueError):
        braket.BraketJobClient(options).preflight(**kwargs)
    aws.boto_factory.assert_not_called()


class AwsFailure(Exception):
    def __init__(self, code):
        self.response = {"Error": {"Code": code}}


@pytest.mark.parametrize(("code", "category"), [
    ("ExpiredToken", "credentials"), ("403", "permission denied"), ("PermanentRedirect", "region"),
])
def test_preflight_reports_failing_service(aws, options, code, category):
    aws.session.s3_client.get_bucket_location.side_effect = AwsFailure(code)
    with pytest.raises(braket.BraketPreflightError, match=category) as exception:
        braket.BraketJobClient(options).preflight()
    assert exception.value.step == "S3 bucket"


def test_preflight_distinguishes_invalid_cato_ca(monkeypatch, aws, options):
    monkeypatch.delenv("AWS_CA_BUNDLE", raising=False)
    pem = options.journal_path.parent / ".cato/cato-ca.pem"
    pem.parent.mkdir(parents=True)
    pem.write_text("not a TLS certificate")
    with pytest.raises(braket.BraketPreflightError, match="TLS/CA verification failed") as exception:
        braket.BraketJobClient(options).preflight()
    assert exception.value.step == "session"
    aws.session_factory.assert_not_called()


def test_explicit_ca_and_temporary_cato_lifetime(monkeypatch, aws, options):
    from certifi import where

    monkeypatch.delenv("AWS_CA_BUNDLE", raising=False)
    pem = options.journal_path.parent / ".cato/cato-ca.pem"
    pem.parent.mkdir(parents=True)
    pem.write_text(Path(where()).read_text())
    scopes = []

    def inspect_ca(**kwargs):
        bundle = Path(os.environ["AWS_CA_BUNDLE"])
        assert bundle.is_file()
        scopes.append(bundle)
        return aws.session

    aws.session_factory.side_effect = inspect_ca

    def create(**kwargs):
        assert scopes[-1].is_file()
        return SimpleNamespace(arn=ARN)

    aws.jobs.create.side_effect = create
    client = braket.BraketJobClient(options)
    assert client.submit(PAYLOAD) == ARN
    assert not scopes[-1].exists()
    assert "AWS_CA_BUNDLE" not in os.environ

    aws.session_factory.side_effect = None
    aws.boto._session.get_scoped_config.return_value = {"ca_bundle": "profile.pem"}
    aws.jobs.return_value.state.side_effect = lambda: os.environ.get("AWS_CA_BUNDLE") or "profile-ca"
    assert client.state(ARN) == "profile-ca"
    monkeypatch.setenv("AWS_CA_BUNDLE", "explicit.pem")
    assert client.state(ARN) == "explicit.pem"


def _result_archive(path, document):
    data = json.dumps(document).encode()
    with tarfile.open(path, "w:gz") as archive:
        item = tarfile.TarInfo("./results.json")
        item.size = len(data)
        archive.addfile(item, io.BytesIO(data))


def test_state_result_and_cancel_never_submit(aws, options):
    client = braket.BraketJobClient(options)
    aws.jobs.return_value.state.return_value = "RUNNING"
    aws.jobs.return_value.cancel.return_value = "CANCELLING"
    aws.jobs.return_value.metadata.return_value = {"status": "RUNNING"}
    assert client.state(ARN) == "RUNNING"
    with pytest.raises(braket.BraketClientError, match="RUNNING"):
        client.result(ARN)
    aws.jobs.return_value.metadata.return_value = {
        "status": "COMPLETED", "outputDataConfig": {"s3Path": "s3://unrelated-bucket/data"},
    }
    with pytest.raises(braket.BraketClientError, match="outside the configured output path"):
        client.result(ARN)
    aws.session.s3_client.download_file.assert_not_called()
    aws.jobs.return_value.cancel.assert_not_called()

    prefix = f"qreduce/braket/ptf12/{'a' * 32}/data"
    aws.jobs.return_value.metadata.return_value = {
        "status": "COMPLETED", "outputDataConfig": {"s3Path": f"s3://{options.bucket}/{prefix}"},
    }
    result = {"schema_version": 1, "device_arn": DEVICE, "final_counts": {"1": 200}}
    document = {"dataFormat": "plaintext", "dataDictionary": result,
                "braketSchemaHeader": {"name": "braket.jobs_data.persisted_job_data", "version": "1"}}

    def download(bucket, key, filename):
        assert bucket == options.bucket
        assert key == f"{prefix}/output/model.tar.gz"
        _result_archive(filename, document)

    aws.session.s3_client.download_file.side_effect = download
    assert client.result(ARN) == result
    document["dataFormat"] = "pickled_v4"
    with pytest.raises(braket.BraketClientError, match="plaintext"):
        client.result(ARN)
    assert client.cancel(ARN) == "CANCELLING"
    aws.jobs.return_value.cancel.assert_called_once()
    aws.jobs.create.assert_not_called()
    assert client.recover() is None
    assert not options.journal_path.exists()


def test_partial_checkpoint_reads_only_journal_bound_key(aws, options):
    client = braket.BraketJobClient(options)
    assert client.submit(PAYLOAD) == ARN
    uri = aws.jobs.create.call_args.kwargs["hyperparameters"]["qreduce_partial_s3_uri"]
    key = uri.removeprefix(f"s3://{options.bucket}/")
    assert key.endswith("/partial-evaluations.json")
    store = aws.session.s3_client
    with pytest.raises(braket.BraketClientError, match="does not match"):
        client.partial_evaluations(ARN + "-unrelated")
    store.get_object.assert_not_called()
    store.get_object.side_effect = AwsFailure("NoSuchKey")
    assert client.partial_evaluations(ARN) is None
    store.get_object.side_effect = AwsFailure("AccessDenied")
    with pytest.raises(AwsFailure):
        client.partial_evaluations(ARN)
    store.get_object.side_effect = None
    body = b'{"scope":"partial_evaluations"}'
    store.get_object.return_value = {"ContentLength": len(body), "Body": io.BytesIO(body)}
    assert client.partial_evaluations(ARN) == {"scope": "partial_evaluations"}
    store.get_object.assert_called_with(Bucket=options.bucket, Key=key)
    store.get_object.return_value = {"ContentLength": braket._MAX_RESULTS_BYTES + 1, "Body": io.BytesIO()}
    with pytest.raises(ValueError, match="checkpoint size"):
        client.partial_evaluations(ARN)
    aws.jobs.create.assert_called_once()


def test_describe_job_is_read_only_even_if_device_retired(aws, options):
    service = aws.session.braket_client
    service.get_job.return_value = {"jobArn": ARN, "status": "COMPLETED", "deviceConfig": {"device": DEVICE}}
    service.get_device.return_value["deviceStatus"] = "RETIRED"
    assert braket.BraketJobClient(options).describe_job(ARN) == {
        "job_state": "COMPLETED", "device_arn": DEVICE, "device_type": "SIMULATOR",
    }
    aws.boto_factory.assert_called_once_with(profile_name="work", region_name=REGION)
    service.get_job.assert_called_once_with(jobArn=ARN)
    service.get_device.assert_called_once_with(deviceArn=DEVICE)
    aws.jobs.create.assert_not_called()
    assert not options.journal_path.exists()


@pytest.mark.parametrize(("update", "match"), [
    ({"jobArn": ARN + "-other"}, "requested job ARN"),
    ({"status": "ERROR"}, "valid job status"),
    ({"deviceConfig": {"device": "other"}}, "does not match the configured device ARN"),
    ({"deviceConfig": None}, "does not match the configured device ARN"),
])
def test_describe_job_rejects_invalid_get_job_metadata(aws, options, update, match):
    service = aws.session.braket_client
    service.get_job.return_value = {
        "jobArn": ARN, "status": "RUNNING", "deviceConfig": {"device": DEVICE}, **update,
    }
    with pytest.raises(braket.BraketClientError, match=match):
        braket.BraketJobClient(options).describe_job(ARN)
    service.get_device.assert_not_called()


@pytest.mark.parametrize(("update", "match"), [
    ({"deviceArn": DEVICE + "-other"}, "configured device ARN"),
    ({"deviceType": "OTHER"}, "valid deviceType"),
])
def test_describe_job_rejects_invalid_get_device_metadata(aws, options, update, match):
    service = aws.session.braket_client
    service.get_job.return_value = {"jobArn": ARN, "status": "FAILED", "deviceConfig": {"device": DEVICE}}
    service.get_device.return_value.update(update)
    with pytest.raises(braket.BraketClientError, match=match):
        braket.BraketJobClient(options).describe_job(ARN)


def test_describe_job_rejects_incompatible_arn_before_aws(aws, options):
    with pytest.raises(ValueError, match="configured AWS partition, account, and region"):
        braket.BraketJobClient(options).describe_job(ARN.replace(REGION, "us-east-1"))
    aws.boto_factory.assert_not_called()


def test_invalid_options_and_payload_do_not_start_aws(aws, options):
    for bad in [{"bucket": "s3://existing-bucket"}, {"role_arn": ""}, {"max_runtime_seconds": True}]:
        with pytest.raises(ValueError):
            replace(options, **bad)
    client = braket.BraketJobClient(options)
    with pytest.raises(ValueError, match="device_arn"):
        client.submit({**PAYLOAD, "device_arn": "wrong"})
    with pytest.raises(ValueError, match="schema_version"):
        client.submit({**PAYLOAD, "schema_version": True})
    with pytest.raises(ValueError, match="Out of range"):
        client.submit({**PAYLOAD, "config": {"bad": float("nan")}})
    aws.boto_factory.assert_not_called()


def test_sdk_prepares_uploads_and_job_request_without_network(monkeypatch, options):
    pytest.importorskip("braket.aws")
    sdk = braket._sdk()
    boto_factory, config, job_class, session_class, *configs = sdk
    no_network = Mock(side_effect=AssertionError("unexpected AWS network request"))
    botocore_client = pytest.importorskip("botocore.client")
    monkeypatch.setattr(botocore_client.BaseClient, "_make_api_call", no_network)
    monkeypatch.setattr(Path, "home", lambda: options.journal_path.parent)
    boto = boto_factory(aws_access_key_id="unused", aws_secret_access_key="unused", region_name=REGION)
    monkeypatch.setattr(braket, "_sdk", lambda: (Mock(return_value=boto), config, job_class, session_class, *configs))
    monkeypatch.setattr(braket.BraketJobClient, "_caller", lambda *_: {"Account": ACCOUNT})
    monkeypatch.setattr(session_class, "get_device", lambda *_: {"deviceArn": DEVICE, "deviceStatus": "ONLINE"})
    uploads = {}
    create = Mock(return_value=ARN)

    def upload(self, filename, uri):
        uploads[uri] = Path(filename).read_bytes()

    monkeypatch.setattr(session_class, "upload_to_s3", upload)
    monkeypatch.setattr(session_class, "create_job", create)
    client = braket.BraketJobClient(options)
    monkeypatch.setattr(client, "_device", lambda *_: None)
    assert client.submit(PAYLOAD) == ARN
    request = create.call_args.kwargs
    model = boto._session.get_service_model("braket").operation_model("CreateJob")
    # Botocore inserts the idempotency token on the real API call, which is mocked out here.
    token = "12345678-1234-1234-1234-123456789012"
    pytest.importorskip("botocore.validate").validate_parameters({"clientToken": token, **request}, model.input_shape)
    assert request["roleArn"] == ROLE
    script = request["algorithmSpecification"]["scriptModeConfig"]
    assert script["entryPoint"] == "qreduce_braket_job.aws_braket_worker:main"
    with tarfile.open(fileobj=io.BytesIO(uploads[script["s3Uri"]]), mode="r:gz") as archive:
        assert sorted(archive.getnames()) == [
            "qreduce_braket_job",
            "qreduce_braket_job/aws_braket_worker.py", "qreduce_braket_job/qaoa_core.py",
        ]
    channel, = request["inputDataConfig"]
    assert channel["channelName"] == "payload"
    input_uri = channel["dataSource"]["s3DataSource"]["s3Uri"]
    assert input_uri.startswith(f"s3://{options.bucket}/")
    assert json.loads(uploads[f"{input_uri}/payload.json"]) == PAYLOAD
    second_client = braket.BraketJobClient(replace(options, job_name="second", journal_path=options.journal_path.with_name("second.db")))
    monkeypatch.setattr(second_client, "_device", lambda *_: None)
    assert second_client.submit(PAYLOAD) == ARN
    no_network.assert_not_called()