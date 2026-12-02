# Local Amazon Braket Hybrid Job client

`qreduce.solving.mwis.aws_braket_client` is the adapter's local control plane.
Importing the module and constructing a client do not load the optional AWS SDK
or contact AWS. The `braket` extra provides the SDK for AWS operations.

```python
from qreduce.solving.mwis.aws_braket_client import BraketJobClient, BraketJobOptions

options = BraketJobOptions(
    device_arn="arn:aws:braket:::device/quantum-simulator/amazon/sv1",
    role_arn="arn:aws:iam::123456789012:role/BraketExecution",
    bucket="example-braket-artifacts",
    job_name="ptf12-sv1-001",
    journal_path="runs/ptf12-sv1-001.sqlite3",
    region="us-west-2",
    profile="work",
)
client = BraketJobClient(options)  # A dict with the same keys also works.
```

Use an existing bucket in the job region and an explicit execution role in the
caller account. If the region is omitted, the device ARN's region is used when
present; otherwise Boto must resolve a region. The Boto session uses the chosen
profile or the normal credential chain. An explicit `AWS_CA_BUNDLE` or profile
`ca_bundle` takes precedence over QReduce's temporary public-plus-Cato trust
bundle. The client never disables certificate verification or packages local
authentication material with the worker.

## Operations

- `client.preflight(qubit_count=12, shots=(100, 200))` checks STS caller identity,
  device visibility and `ONLINE` status, S3 bucket region, and IAM role
  visibility. If either optional argument is given, the device must advertise
  OpenQASM circuit support and satisfy the requested qubit or per-task shot
  bounds. `shots` accepts a nonempty tuple or list of positive integers, for
  example the evaluation and final shot counts. The summary includes the AWS
  `device_type`, `qubit_count`, `shots_range`, `connectivity`, and execution
  windows when reported. With `qubit_count` on QPU it also checks the advertised
  OpenQASM operations and reports `required_gates`.
  `hybrid_jobs_supported` is `True` when AWS advertises a `JOBS_QUEUE`, otherwise
  `None` (unverified). These read-only checks require permissions such as
  `s3:GetBucketLocation` and `iam:GetRole`. They do **not** prove that the circuit
  compiles on the advertised topology, that the device is in an execution window,
  or that the caller has sufficient budget, `iam:PassRole`, execution-role trust,
  or S3 write permissions.
- `client.submit(payload)` is a **real, potentially billable operation** if
  connected to AWS. It accepts a JSON-compatible mapping with `schema_version=1`,
  the matching `device_arn`, a `qubo`, and worker `config`. It sends one Hybrid Job
  and returns its ARN without waiting. The worker runs the optimization and
  quantum tasks remotely. `max_runtime_seconds` caps remote runtime, not local
  wait time. The base image supplies Braket and SciPy; a custom `image_uri` must
  also supply those worker dependencies.
- `client.state(arn)` reads the current state. `client.describe_job(arn)` reads
  and validates AWS job and device metadata, returning `job_state`, `device_arn`,
  and `device_type`. It requires `braket:GetJob` and `braket:GetDevice`, but does
  not require the device to be online. `client.result(arn)` retrieves the
  worker's plaintext JSON result only after `COMPLETED`; it does not poll and
  never unpickles. Choose any local waiting or polling deadline in the adapter.
- `client.partial_evaluations(arn)` reads the bounded JSON checkpoint from the
  exact journal-bound S3 key. The worker overwrites it after each completed
  evaluation, before starting another paid task, using its execution role.
  That role needs `s3:PutObject` on the key and the recovery caller needs
  `s3:GetObject`. A missing object can return `None`; missing permissions are
  not interpreted as absence. The adapter verifies the payload digest, device,
  parameters, shot budget and task identifiers on recovery. Partial data never
  replaces the completed worker result or supplies samples to the solver.
- `client.cancel(arn)` explicitly requests AWS cancellation; no timeout, failed
  download, or recovery attempt triggers cancellation automatically.

## Recovery

Keep one stable SQLite journal path on a local disk per intentional job. The
client commits an intent with a correlation ID before calling Braket creation,
then persists the ARN. Repeating the same payload and worker code against a
completed submission record returns its ARN, not a second job. Changed options,
payload, or worker cannot be submitted using that journal.

On a timeout or interrupted submit, restart with the same options and call
`client.recover()`; it returns the recorded ARN or searches for the exact job
name, device, and correlation tag. Use `client.recover(payload=payload)` to
verify the journal belongs to the expected payload before any AWS read. This
check is independent of changes to the local worker source; older journals
without a payload digest support only recovery without the `payload` argument.
`None` after an interrupted submit does not
prove that AWS failed to create the job. Keep the journal and retry recovery
later or verify the outcome with AWS before authorizing any new run. Do not
delete the journal or switch paths just to bypass an unresolved attempt.

The focused tests use AWS fakes and do not submit any cloud jobs:

```sh
pytest -q tests/solving/mwis/test_aws_braket_client.py
```