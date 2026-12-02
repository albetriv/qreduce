"""Local control plane for one Amazon Braket Hybrid Job per durable journal."""

import json
import re
import sqlite3
import tarfile
from collections.abc import Mapping
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from qreduce.cloud_tls import CloudTLSConfigurationError, cloud_ca_environment

from .aws_braket_worker import uses_ionq_gate_set

_PACKAGE = "qreduce_braket_job"
_ENTRY = f"{_PACKAGE}.aws_braket_worker:main"
_SOURCE_FILES = ("aws_braket_worker.py", "qaoa_core.py")
_TAG = "qreduce-correlation-id"
_DEVICE_ARN = re.compile(r"arn:(aws[a-z-]*):braket:([a-z0-9-]*):[0-9]*:device/.+")
_ROLE_ARN = re.compile(r"arn:(aws[a-z-]*):iam::([0-9]{12}):role/[\w+=,.@/-]+", re.ASCII)
_BUCKET_NAME = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
_JOB_ARN = re.compile(r"arn:(aws[a-z-]*):braket:([a-z0-9-]+):([0-9]{12}):job/[^\s]+")
_DEVICE_TYPES = ("QPU", "SIMULATOR")
_JOB_STATES = ("QUEUED", "RUNNING", "COMPLETED", "FAILED", "CANCELLING", "CANCELLED")
_OPENQASM_ACTION = "braket.ir.openqasm.program"
_MAX_RESULTS_BYTES = 16 * 1024 * 1024
_PARTIAL_PARAMETER = "qreduce_partial_s3_uri"


@dataclass(frozen=True)
class BraketJobOptions:
    """Hold job settings; omitted resources use the SDK defaults."""

    device_arn: str
    role_arn: str | None
    bucket: str | None
    job_name: str
    journal_path: str | Path
    region: str | None = None
    profile: str | None = None
    s3_prefix: str = "qreduce/braket"
    image_uri: str | None = None
    instance_type: str = "ml.m5.large"
    max_runtime_seconds: int = 3600

    def __post_init__(self):
        device = _DEVICE_ARN.fullmatch(self.device_arn)
        role = _ROLE_ARN.fullmatch(self.role_arn or "")
        if not device or (self.role_arn is not None and (not role or device[1] != role[1])):
            raise ValueError("device_arn and role_arn must be Braket and IAM ARNs in the same partition")
        if self.region and device[2] and self.region != device[2]:
            raise ValueError("region does not match the device ARN")
        if self.bucket is not None and not _BUCKET_NAME.fullmatch(self.bucket):
            raise ValueError("bucket must be an S3 bucket name, not a URI")
        if not re.fullmatch(r"(?!-)[A-Za-z0-9-]{1,50}(?<!-)", self.job_name):
            raise ValueError("job_name is not a valid Braket job name")
        if not all(re.fullmatch(r"[A-Za-z0-9_.-]+", part) and part not in {".", ".."}
                   for part in self.s3_prefix.split("/")):
            raise ValueError("s3_prefix must be a nonempty relative key prefix")
        if not self.journal_path or Path(self.journal_path).is_dir():
            raise ValueError("journal_path must identify a file")
        if type(self.max_runtime_seconds) is not int or self.max_runtime_seconds < 1:
            raise ValueError("max_runtime_seconds must be a positive integer")
        for field in ("profile", "region", "image_uri", "instance_type"):
            value = getattr(self, field)
            if (value is not None or field == "instance_type") and (
                not isinstance(value, str) or not value or value != value.strip()
            ):
                raise ValueError(f"{field} must be a nonempty trimmed string")


class BraketClientError(RuntimeError):
    """Report a local or AWS Braket control-plane failure."""


class BraketPreflightError(BraketClientError):
    """Report the failing read-only check and its diagnostic category."""

    def __init__(self, step: str, category: str):
        """Initialize an actionable diagnostic without copying AWS credentials."""
        self.step = step
        self.category = category
        super().__init__(f"Braket preflight {step}: {category}")


class BraketUncertainSubmission(BraketClientError):
    """Block new submission when an intent lacks a persisted job ARN."""

    def __init__(self, correlation_id: str, *, job_arn: str | None = None):
        """Attach the correlation ID and any ARN observed before failure."""
        self.correlation_id = correlation_id
        self.job_arn = job_arn
        super().__init__(f"Braket submission unresolved ({correlation_id}); use recover(), not resubmission")


def _json_bytes(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _sdk():
    try:
        import boto3
        from botocore.config import Config
        from braket.aws import AwsQuantumJob, AwsSession
        from braket.jobs.config import (
            CheckpointConfig,
            InstanceConfig,
            OutputDataConfig,
            StoppingCondition,
        )
    except ImportError as error:
        raise BraketClientError("Install the optional amazon-braket-sdk dependency to use AWS Braket") from error
    return (boto3.Session, Config, AwsQuantumJob, AwsSession,
            CheckpointConfig, InstanceConfig, OutputDataConfig, StoppingCondition)


def _error_code(error):
    response = getattr(error, "response", None)
    details = response.get("Error") if isinstance(response, Mapping) else None
    code = details.get("Code") if isinstance(details, Mapping) else None
    return code if isinstance(code, str) else ""


def aws_error_category(error):
    """Classify control-plane errors without persisting exception messages or response fields."""
    name = type(error).__name__
    code = _error_code(error)
    if isinstance(error, CloudTLSConfigurationError) or name in {"SSLError", "SSLCertVerificationError"}:
        return "TLS/CA verification failed"
    if name in {"NoCredentialsError", "PartialCredentialsError", "CredentialRetrievalError",
                "ProfileNotFound", "UnauthorizedSSOTokenError", "TokenRetrievalError"} or code in {
        "ExpiredToken", "ExpiredTokenException", "InvalidClientTokenId", "UnrecognizedClientException",
        "InvalidSignatureException", "InvalidAccessKeyId", "RequestExpired",
    }:
        return "AWS profile or credentials missing, invalid, or expired"
    if code in {"AccessDenied", "AccessDeniedException", "UnauthorizedOperation", "Forbidden", "403"}:
        return "permission denied"
    if name == "NoRegionError" or code in {"ResourceNotFoundException", "NoSuchBucket", "NoSuchEntity",
                                            "PermanentRedirect", "AuthorizationHeaderMalformed", "404"}:
        return "resource not found or incompatible with the selected region"
    if name in {"ConnectTimeoutError", "ReadTimeoutError", "TimeoutError"}:
        return "AWS request timed out"
    if name in {"EndpointConnectionError", "ConnectionClosedError", "ProxyConnectionError", "ConnectionError"}:
        return "AWS connection failed"
    if code in {"Throttling", "ThrottlingException", "TooManyRequestsException", "429"}:
        return "AWS request throttled"
    return "AWS request failed"


def _positive_int(value):
    return type(value) is int and value > 0


def _device_type(device):
    device_type = device.get("deviceType")
    if device_type not in _DEVICE_TYPES:
        raise BraketClientError("Braket did not return a valid deviceType (QPU or SIMULATOR)")
    return device_type


def _preflight_capabilities(device, qubit_count, shots):
    raw = device.get("deviceCapabilities")
    capabilities = {}
    if raw is not None:
        try:
            capabilities = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError as error:
            raise BraketClientError("invalid Braket deviceCapabilities JSON") from error
        if not isinstance(capabilities, Mapping):
            raise BraketClientError("invalid Braket deviceCapabilities object")

    actions = capabilities.get("action")
    # AwsDevice.run(Circuit) uses OpenQASM, not the legacy JAQCD action.
    if (qubit_count is not None or shots is not None) and (
        not isinstance(actions, Mapping) or not isinstance(actions.get(_OPENQASM_ACTION), Mapping)
    ):
        raise BraketClientError("device does not advertise a gate-model circuit action (OpenQASM)")
    required_gates = None
    if qubit_count is not None and _device_type(device) == "QPU":
        required_gates = (
            {"h", "rx", "rz", "cnot"} if uses_ionq_gate_set(device["deviceArn"])
            else {"h", "rx", "phaseshift", "cphaseshift"}
        )
        operations = actions[_OPENQASM_ACTION].get("supportedOperations")
        if not isinstance(operations, list) or not all(isinstance(op, str) for op in operations):
            raise BraketClientError("device does not advertise its OpenQASM gate set")
        if missing := required_gates - {op.lower() for op in operations}:
            raise BraketClientError(f"device does not support required gates: {', '.join(sorted(missing))}")

    paradigm = capabilities.get("paradigm", {})
    service = capabilities.get("service", {})
    if not isinstance(paradigm, Mapping) or not isinstance(service, Mapping):
        raise BraketClientError("invalid Braket paradigm or service capabilities")
    capacity = paradigm.get("qubitCount")
    if capacity is not None and not _positive_int(capacity):
        raise BraketClientError("invalid Braket paradigm.qubitCount")
    if qubit_count is not None:
        if capacity is None:
            raise BraketClientError("device does not report its gate-model qubit count")
        if qubit_count > capacity:
            raise BraketClientError(f"requested {qubit_count} qubits exceed device capacity of {capacity}")

    limits = service.get("shotsRange")
    if limits is not None and (
        not isinstance(limits, (list, tuple)) or len(limits) != 2
        or any(type(limit) is not int or limit < 0 for limit in limits) or limits[0] > limits[1]
    ):
        raise BraketClientError("invalid Braket service.shotsRange")
    if shots is not None:
        if limits is None:
            raise BraketClientError("device does not report its shots range")
        low, high = limits
        for count in shots:
            if not low <= count <= high:
                raise BraketClientError(f"requested {count} shots are outside device range [{low}, {high}]")

    connectivity = paradigm.get("connectivity")
    if connectivity is not None:
        if not isinstance(connectivity, Mapping) or type(connectivity.get("fullyConnected")) is not bool:
            raise BraketClientError("invalid Braket paradigm.connectivity")
        graph = connectivity.get("connectivityGraph", {} if connectivity["fullyConnected"] else None)
        if not isinstance(graph, Mapping) or any(
            not isinstance(node, str) or not isinstance(neighbors, list)
            or any(not isinstance(neighbor, str) for neighbor in neighbors)
            for node, neighbors in graph.items()
        ):
            raise BraketClientError("invalid Braket paradigm.connectivityGraph")

    queues = device.get("deviceQueueInfo")
    # GetDevice does not expose a support flag. A Jobs queue is positive
    # evidence; missing queue information is not a negative capability claim.
    jobs_advertised = isinstance(queues, list) and any(
        isinstance(queue, Mapping) and queue.get("queue") == "JOBS_QUEUE" for queue in queues
    )
    return {"qubit_count": capacity, "shots_range": list(limits) if limits is not None else None,
            "connectivity": connectivity, "hybrid_jobs_supported": True if jobs_advertised else None,
            "required_gates": sorted(required_gates) if required_gates else None,
            "execution_windows": service.get("executionWindows")}


class BraketJobClient:
    """Package, submit, and recover Hybrid Jobs without local quantum task orchestration."""

    def __init__(self, options: BraketJobOptions | Mapping):
        """Accept typed options or a mapping without importing the AWS SDK or accessing AWS."""
        self.options = options if isinstance(options, BraketJobOptions) else BraketJobOptions(**options)
        self._journal = Path(self.options.journal_path).expanduser().resolve()
        self._settings = asdict(self.options)
        del self._settings["journal_path"]
        self._options_hash = sha256(_json_bytes(self._settings)).hexdigest()

    @contextmanager
    def _aws(self, *, region=None):
        session_factory, config, job_class, session_class, *configs = _sdk()
        device_region = _DEVICE_ARN.fullmatch(self.options.device_arn)[2]
        boto = session_factory(profile_name=self.options.profile,
                               region_name=region or self.options.region or device_region or None)
        if not boto.region_name:
            raise BraketClientError("configure an AWS region for this regionless device ARN")
        # A profile CA setting must take precedence over our optional Cato bundle.
        profile_ca = boto._session.get_scoped_config().get("ca_bundle")
        with cloud_ca_environment("AWS_CA_BUNDLE", explicit_bundle=bool(profile_ca)):
            aws = session_class(boto_session=boto, default_bucket=self.options.bucket,
                                config=config(retries={"total_max_attempts": 1}))
            yield aws, job_class, configs

    @contextmanager
    def _db(self):
        self._journal.parent.mkdir(parents=True, exist_ok=True)
        # Commit the intent before any creation call; SQLite serializes competing writers.
        with closing(sqlite3.connect(self._journal, timeout=30)) as db, db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("""
                CREATE TABLE IF NOT EXISTS braket_job (
                    id INTEGER PRIMARY KEY CHECK(id = 1), options_hash TEXT NOT NULL,
                    fingerprint TEXT NOT NULL, correlation TEXT NOT NULL,
                    region TEXT NOT NULL, account TEXT NOT NULL, arn TEXT, payload_hash TEXT,
                    resource_binding TEXT
                )
            """)
            yield db

    @staticmethod
    def _journal_columns(db):
        return {column[1] for column in db.execute("PRAGMA table_info(braket_job)")}

    def _get(self, db):
        columns = self._journal_columns(db)
        payload_column = "payload_hash" if "payload_hash" in columns else "NULL"
        binding_column = "resource_binding" if "resource_binding" in columns else "NULL"
        row = db.execute(f"SELECT fingerprint, correlation, region, account, arn, {payload_column}, "
                         f"{binding_column}, options_hash "
                         "FROM braket_job WHERE id=1").fetchone()
        # Older journals hashed the explicit resources. An automatic client can
        # verify that hash once it obtains the original binding from the job.
        legacy = "resource_binding" not in columns and self.options.role_arn is None and self.options.bucket is None
        if row and row[7] != self._options_hash and not legacy:
            raise BraketClientError("journal is already bound to different Braket options")
        return row

    def _reuse(self, row, fingerprint):
        prior_hash, correlation, _, _, arn, _, _, options_hash = row
        if options_hash != self._options_hash:
            raise BraketClientError("legacy journal requires recovery before reuse; no new job was submitted")
        if prior_hash != fingerprint:
            raise BraketClientError("journal is already bound to a different payload or worker")
        if not arn:
            raise BraketUncertainSubmission(correlation)
        return arn

    def _record_arn(self, correlation, arn):
        with self._db() as db:
            cursor = db.execute("UPDATE braket_job SET arn=? WHERE id=1 AND correlation=? "
                                "AND (arn IS NULL OR arn=?)", (arn, correlation, arn))
            if cursor.rowcount != 1:
                raise BraketClientError("journal no longer matches the observed Braket job")

    def _device(self, aws, *, require_online=True):
        device = aws.braket_client.get_device(deviceArn=self.options.device_arn)
        if not isinstance(device, Mapping) or device.get("deviceArn") != self.options.device_arn:
            raise BraketClientError("Braket did not return the configured device ARN")
        if require_online and device.get("deviceStatus") != "ONLINE":
            raise BraketClientError(f"device is not online ({device.get('deviceStatus')})")
        return device

    def _caller(self, aws):
        identity = aws.boto_session.client("sts").get_caller_identity()
        if self.options.role_arn is not None and identity["Account"] != _ROLE_ARN.fullmatch(self.options.role_arn)[2]:
            raise BraketClientError("caller and execution role must belong to the same AWS account")
        return identity

    def _validate_role(self, role_arn, account):
        role = _ROLE_ARN.fullmatch(role_arn or "")
        if not role or role[1] != _DEVICE_ARN.fullmatch(self.options.device_arn)[1] or role[2] != account:
            raise BraketClientError("execution role must match the AWS partition and caller account")

    def _execution_role(self, aws, account):
        role_arn = self.options.role_arn
        if role_arn is None:
            try:
                role_arn = aws.get_default_jobs_role()
            except RuntimeError as error:
                raise BraketClientError("no default Hybrid Jobs execution role found by the Braket SDK") from error
        self._validate_role(role_arn, account)
        return role_arn

    def preflight(self, *, qubit_count=None, shots=None) -> dict:
        """Check AWS resources and optional gate-model requirements without sending a job.

        If given, shots must be a nonempty tuple/list of positive per-task shot
        counts. Advertised topology is informational, not a compilation check.
        Read-only checks do not prove iam:PassRole, role trust, or S3 write access.
        """
        if qubit_count is not None and not _positive_int(qubit_count):
            raise ValueError("qubit_count must be a positive integer")
        if shots is not None and (
            not isinstance(shots, (tuple, list)) or not shots or not all(map(_positive_int, shots))
        ):
            raise ValueError("shots must be a nonempty tuple or list of positive integers")
        step = "session"
        try:
            with self._aws() as (aws, _, _):
                step = "STS caller"
                identity = self._caller(aws)
                step = "Braket device"
                device = self._device(aws)
                device_type = _device_type(device)
                capabilities = _preflight_capabilities(device, qubit_count, shots)
                # The SDK's default_bucket() may create a bucket. Never call it in preflight.
                if self.options.bucket is not None:
                    step = "S3 bucket"
                    response = aws.s3_client.get_bucket_location(Bucket=self.options.bucket)
                    location = response["LocationConstraint"] or "us-east-1"
                    if location == "EU":
                        location = "eu-west-1"
                    if location != aws.region:
                        raise BraketClientError(f"bucket region {location} does not match job region {aws.region}")
                step = "IAM execution role"
                role_arn = self._execution_role(aws, identity["Account"])
                role = aws.boto_session.client("iam").get_role(RoleName=role_arn.rsplit("/", 1)[-1])
                if role["Role"]["Arn"] != role_arn:
                    raise BraketClientError("IAM did not return the configured execution role ARN")
                return {"region": aws.region, "account_id": identity["Account"],
                        "device_arn": device["deviceArn"], "device_status": device["deviceStatus"],
                        "device_type": device_type, "bucket": self.options.bucket, "role_arn": role_arn,
                        "bucket_verified": self.options.bucket is not None,
                        **capabilities}
        except Exception as error:
            category = str(error) if isinstance(error, BraketClientError) else aws_error_category(error)
            raise BraketPreflightError(step, category) from error

    def submit(self, payload: Mapping) -> str:
        """Submit once and return the ARN; replaying the same request returns the recorded ARN."""
        if not isinstance(payload, Mapping):
            raise TypeError("payload must be a JSON-compatible mapping")
        payload = dict(payload)
        if payload.get("device_arn") != self.options.device_arn:
            raise ValueError("payload device_arn must match the configured device ARN")
        if type(payload.get("schema_version")) is not int or payload["schema_version"] != 1:
            raise ValueError("unsupported worker payload schema_version")
        data = _json_bytes(payload)
        payload_hash = sha256(data).hexdigest()
        sources = {name: Path(__file__).with_name(name).read_bytes() for name in _SOURCE_FILES}
        fingerprint = sha256(_json_bytes([payload_hash, _ENTRY, {
            name: sha256(source).hexdigest() for name, source in sources.items()
        }])).hexdigest()
        with self._db() as db:
            if row := self._get(db):
                return self._reuse(row, fingerprint)

        with TemporaryDirectory(prefix="qreduce-braket-") as temporary:
            package = Path(temporary) / _PACKAGE
            package.mkdir()
            # Use a namespace package: SDK entry validation imports the parent
            # package, which must not cache one job's temporary source directory.
            for name, source in sources.items():
                (package / name).write_bytes(source)
            inputs = Path(temporary) / "payload"
            inputs.mkdir()
            (inputs / "payload.json").write_bytes(data)

            with self._aws() as (aws, job_class, configs):
                self._device(aws)  # Prevent SDK auto-discovery in a different region.
                account = self._caller(aws)["Account"]
                try:
                    role = self._execution_role(aws, account)
                    bucket = self.options.bucket if self.options.bucket is not None else aws.default_bucket()
                    if not isinstance(bucket, str) or not _BUCKET_NAME.fullmatch(bucket):
                        raise BraketClientError("Braket SDK did not return a valid S3 bucket name")
                except BraketClientError:
                    raise
                except Exception as error:
                    raise BraketClientError(f"Braket resource resolution failed: {aws_error_category(error)}") from error
                correlation = uuid4().hex
                prefix = f"s3://{bucket}/{self.options.s3_prefix}/{self.options.job_name}/{correlation}"
                checkpoint, instance, output, stopping = configs
                kwargs = {
                    "device": self.options.device_arn, "source_module": str(package), "entry_point": _ENTRY,
                    "role_arn": role, "job_name": self.options.job_name,
                    "image_uri": self.options.image_uri, "wait_until_complete": False, "aws_session": aws,
                    "hyperparameters": {_PARTIAL_PARAMETER: f"{prefix}/partial-evaluations.json"},
                    "code_location": f"{prefix}/script", "input_data": {"payload": str(inputs)},
                    "checkpoint_config": checkpoint(s3Uri=f"{prefix}/checkpoints"),
                    "output_data_config": output(s3Path=f"{prefix}/data"),
                    "instance_config": instance(instanceType=self.options.instance_type),
                    "stopping_condition": stopping(maxRuntimeInSeconds=self.options.max_runtime_seconds),
                    "tags": {_TAG: correlation},
                }
                with self._db() as db:
                    db.execute("BEGIN IMMEDIATE")
                    if row := self._get(db):
                        return self._reuse(row, fingerprint)
                    columns = self._journal_columns(db)
                    if "payload_hash" not in columns:  # An empty legacy journal can be upgraded safely.
                        db.execute("ALTER TABLE braket_job ADD COLUMN payload_hash TEXT")
                    if "resource_binding" not in columns:
                        db.execute("ALTER TABLE braket_job ADD COLUMN resource_binding TEXT")
                    db.execute("INSERT INTO braket_job (id, options_hash, fingerprint, correlation, region, account, "
                               "payload_hash, resource_binding) VALUES (1, ?, ?, ?, ?, ?, ?, ?)",
                               (self._options_hash, fingerprint, correlation, aws.region, account, payload_hash,
                                json.dumps({"role_arn": role, "bucket": bucket})))

                arn = None
                try:
                    arn = job_class.create(**kwargs).arn
                    self._validate_arn(arn, aws.region, account)
                    self._record_arn(correlation, arn)
                except Exception as error:
                    raise BraketUncertainSubmission(correlation, job_arn=arn) from error
                return arn

    def _validate_arn(self, arn, region=None, account=None):
        match = _JOB_ARN.fullmatch(arn) if isinstance(arn, str) else None
        device = _DEVICE_ARN.fullmatch(self.options.device_arn)
        role = _ROLE_ARN.fullmatch(self.options.role_arn or "")
        expected_region = region or self.options.region or device[2]
        expected_account = account or (role[2] if role else None)
        if (not match or match[1] != device[1] or (expected_account and match[3] != expected_account)
                or (expected_region and match[2] != expected_region)):
            raise ValueError("job ARN must match the configured AWS partition, account, and region")
        return match[2]

    def _adopt_legacy_binding(self, aws, row, arn):
        """Recover the originally selected resources, never today's SDK defaults."""
        _, correlation, region, account, _, _, _, old_hash = row
        self._validate_arn(arn, region, account)
        job = aws.braket_client.get_job(jobArn=arn)
        role = job.get("roleArn")
        self._validate_role(role, account)
        location = (job.get("outputDataConfig") or {}).get("s3Path")
        bucket, _, key = (location or "").removeprefix("s3://").partition("/")
        if (job.get("jobArn") != arn or (job.get("deviceConfig") or {}).get("device") != self.options.device_arn
                or (job.get("tags") or {}).get(_TAG) != correlation or not (location or "").startswith("s3://")
                or not _BUCKET_NAME.fullmatch(bucket)
                or key != f"{self.options.s3_prefix}/{self.options.job_name}/{correlation}/data"):
            raise BraketClientError("legacy job metadata does not match the submission journal")
        binding = {"role_arn": role, "bucket": bucket}
        if sha256(_json_bytes({**self._settings, **binding})).hexdigest() != old_hash:
            raise BraketClientError("legacy journal is already bound to different Braket options")
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if "resource_binding" not in self._journal_columns(db):
                db.execute("ALTER TABLE braket_job ADD COLUMN resource_binding TEXT")
            db.execute("UPDATE braket_job SET options_hash=?, resource_binding=? "
                       "WHERE id=1 AND options_hash=? AND correlation=?",
                       (self._options_hash, json.dumps(binding), old_hash, correlation))

    @contextmanager
    def _job_aws(self, arn):
        region = self._validate_arn(arn)
        account = _JOB_ARN.fullmatch(arn)[3]
        with self._aws(region=region) as (aws, job_class, configs):
            if self._caller(aws)["Account"] != account:
                raise BraketClientError("caller account differs from the job ARN")
            yield aws, job_class, configs

    def _bound_bucket(self, row, arn):
        if row and row[4] == arn and row[6] is not None:
            self._validate_arn(arn, row[2], row[3])
            bucket = json.loads(row[6])["bucket"]
            if isinstance(bucket, str) and _BUCKET_NAME.fullmatch(bucket):
                return bucket
        if self.options.bucket is not None:
            return self.options.bucket
        raise BraketClientError("job has no verified S3 binding in the submission journal")

    def recover(self, *, payload: Mapping | None = None) -> str | None:
        """Recover the existing ARN or search by name and correlation without submitting.

        A supplied payload must match the journal independently of worker source.
        No match may mean the job is not visible yet. The journal remains blocked
        rather than assuming it is safe to submit again.
        """
        if not self._journal.exists():
            return None
        with self._db() as db:
            row = self._get(db)
        if not row:
            return None
        _, correlation, region, account, arn, payload_hash, _, options_hash = row
        legacy = options_hash != self._options_hash
        if payload is not None:
            if not isinstance(payload, Mapping):
                raise TypeError("payload must be a JSON-compatible mapping")
            if payload_hash is None:
                raise BraketClientError("journal has no payload digest to validate recovery")
            if sha256(_json_bytes(dict(payload))).hexdigest() != payload_hash:
                raise BraketClientError("journal is already bound to a different payload")
        if arn:
            self._validate_arn(arn, region, account)
            if legacy:
                with self._job_aws(arn) as (aws, _, _):
                    self._adopt_legacy_binding(aws, row, arn)
            return arn

        with self._aws(region=region) as (aws, _, _):
            if self._caller(aws)["Account"] != account:
                raise BraketClientError("caller account differs from the submission journal")
            matches = set()
            paginator = aws.braket_client.get_paginator("search_jobs")
            for page in paginator.paginate(filters=[{
                "name": "jobName", "operator": "EQUAL", "values": [self.options.job_name],
            }]):
                for job in page["jobs"]:
                    if (job.get("jobName") == self.options.job_name
                        and job.get("device") == self.options.device_arn
                        and job.get("tags", {}).get(_TAG) == correlation):
                        arn = job.get("jobArn")
                        self._validate_arn(arn, region, account)
                        matches.add(arn)
            if len(matches) > 1:
                raise BraketClientError("multiple Braket jobs matched the journal correlation ID")
            if matches:
                arn = matches.pop()
                if legacy:
                    self._adopt_legacy_binding(aws, row, arn)
                self._record_arn(correlation, arn)
                return arn
            return None

    def state(self, job_arn: str) -> str:
        """Fetch the current Braket job status once, without waiting or resubmitting."""
        with self._job_aws(job_arn) as (aws, job_class, _):
            return job_class(job_arn, aws_session=aws).state()

    def describe_job(self, job_arn: str) -> dict:
        """Read and validate the job state and its configured AWS device, even if offline."""
        with self._aws(region=self._validate_arn(job_arn)) as (aws, _, _):
            job = aws.braket_client.get_job(jobArn=job_arn)
            if not isinstance(job, Mapping) or job.get("jobArn") != job_arn:
                raise BraketClientError("Braket did not return the requested job ARN")
            status = job.get("status")
            if status not in _JOB_STATES:
                raise BraketClientError("Braket did not return a valid job status")
            config = job.get("deviceConfig")
            if not isinstance(config, Mapping) or config.get("device") != self.options.device_arn:
                raise BraketClientError("Braket job device does not match the configured device ARN")
            device = self._device(aws, require_online=False)
            return {"job_state": status, "device_arn": device["deviceArn"], "device_type": _device_type(device)}

    def cancel(self, job_arn: str) -> str:
        """Explicitly cancel the specified Hybrid Job; never called automatically."""
        with self._job_aws(job_arn) as (aws, job_class, _):
            return job_class(job_arn, aws_session=aws).cancel()

    def partial_evaluations(self, job_arn: str) -> dict | None:
        """Read an optional bounded checkpoint from this journal's exact S3 destination."""
        self._validate_arn(job_arn)
        if not self._journal.exists():
            raise BraketClientError("partial checkpoint requires a submission journal")
        with self._db() as db:
            row = self._get(db)
        if not row or row[4] != job_arn or not re.fullmatch(r"[a-f0-9]{32}", row[1]):
            raise BraketClientError("partial checkpoint does not match the submission journal")
        key = f"{self.options.s3_prefix}/{self.options.job_name}/{row[1]}/partial-evaluations.json"
        bucket = self._bound_bucket(row, job_arn)
        with self._job_aws(job_arn) as (aws, _, _):
            try:
                response = aws.s3_client.get_object(Bucket=bucket, Key=key)
            except Exception as error:
                if _error_code(error) in {"NoSuchKey", "404"}:
                    return None
                raise
            with response["Body"] as body:
                size = response["ContentLength"]
                if type(size) is not int or not 0 < size <= _MAX_RESULTS_BYTES:
                    raise ValueError("Invalid Braket checkpoint size.")
                data = body.read(size + 1)
            if len(data) != size:
                raise ValueError("Invalid Braket checkpoint length.")
            document = json.loads(data)
            if not isinstance(document, dict):
                raise TypeError("Expected a Braket checkpoint JSON object.")
            return document

    def result(self, job_arn: str) -> dict:
        """Load a completed job's plaintext result without polling, extracting, or unpickling."""
        self._validate_arn(job_arn)
        row = None
        if self._journal.exists():
            with self._db() as db:
                row = self._get(db)
        bucket = self._bound_bucket(row, job_arn)
        with self._job_aws(job_arn) as (aws, job_class, _):
            metadata = job_class(job_arn, aws_session=aws).metadata()
            if metadata["status"] != "COMPLETED":
                raise BraketClientError(f"job result requires COMPLETED state; current state is {metadata['status']}")
            location = metadata["outputDataConfig"]["s3Path"]
            expected_prefix = f"s3://{bucket}/{self.options.s3_prefix}/{self.options.job_name}/"
            correlation = re.escape(row[1]) if row and row[4] == job_arn else r"[a-f0-9]{32}"
            if not isinstance(location, str) or not re.fullmatch(re.escape(expected_prefix) + correlation + "/data", location):
                raise BraketClientError("job result location is outside the configured output path")
            key = location.removeprefix(f"s3://{bucket}/") + "/output/model.tar.gz"
            with TemporaryDirectory(prefix="qreduce-braket-result-") as temporary:
                archive = Path(temporary) / "model.tar.gz"
                aws.s3_client.download_file(bucket, key, str(archive))
                return _read_result(archive)


def _read_result(archive: Path) -> dict:
    try:
        with tarfile.open(archive, "r:gz") as tar:
            member = next((item for item in tar if item.name in {"results.json", "./results.json"}), None)
            if member is None or not member.isfile() or not 0 < member.size <= _MAX_RESULTS_BYTES:
                raise ValueError("expected a bounded regular results.json file")
            with tar.extractfile(member) as result_file:
                document = json.load(result_file)
        if (document["dataFormat"] != "plaintext"
            or document["braketSchemaHeader"] != {"name": "braket.jobs_data.persisted_job_data", "version": "1"}
            or not isinstance(document["dataDictionary"], dict)):
            raise ValueError("expected Braket plaintext result schema v1")
        result = document["dataDictionary"]
        _json_bytes(result)  # Reject NaN and infinities before adapter validation.
        return result
    except (OSError, EOFError, tarfile.TarError, ValueError, KeyError, TypeError) as error:
        raise BraketClientError("invalid or missing Braket plaintext results.json") from error