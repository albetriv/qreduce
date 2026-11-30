"""Verify IBM Runtime operations retain the scoped cloud trust configuration."""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from qreduce.solving.mwis import ibm_qpu_runtime as runtime


@pytest.mark.parametrize("method", ["service", "prepare", "submit", "recover", "verify"])
def test_ibm_operations_enter_tls_scope(monkeypatch, method):
    events = []

    @contextmanager
    def ca_scope(primary, *fallbacks):
        events.append(("enter", primary, fallbacks))
        try:
            yield
        finally:
            events.append(("exit",))

    monkeypatch.setattr(runtime, "cloud_ca_environment", ca_scope)
    client = runtime.IBMRuntimeClient()
    sentinel = RuntimeError("stop inside operation")

    if method == "service":
        monkeypatch.setattr(runtime, "resolve_ibm_credentials", lambda: (_ for _ in ()).throw(sentinel))
        invoke = lambda: client.service
    elif method == "prepare":
        client._service = SimpleNamespace(backend=lambda *_: (_ for _ in ()).throw(sentinel))
        invoke = lambda: client.prepare("device", None, 1)
    elif method == "submit":
        invoke = lambda: client.submit("device", b"", 1, deadline=None, correlation_id="tag")
        sentinel = runtime.DeviceMismatch
    else:
        monkeypatch.setattr(client, "_verified_job", lambda *a, **k: (_ for _ in ()).throw(sentinel))
        invoke = lambda: getattr(client, method)("device", "job", None, correlation_id="tag")

    with pytest.raises(type(sentinel) if isinstance(sentinel, Exception) else sentinel):
        invoke()
    assert events[0] == ("enter", "REQUESTS_CA_BUNDLE", ("CURL_CA_BUNDLE",))
    assert events[-1] == ("exit",)