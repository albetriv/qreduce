"""The shared transport must never submit hardware batches."""

import pytest

from qreduce.solving.mwis.pasqal_cloud_submission import create_batch_once


@pytest.mark.parametrize("device_type", ["QPU_DEVICE", "EMU_SV", None])
def test_non_emu_free_rejected_before_transport_access(device_type):
    with pytest.raises(ValueError, match="Only EMU_FREE"):
        create_batch_once(object(), {"device_type": device_type})


@pytest.mark.parametrize("url", [
    "https://attacker.example/core-fast/api/v1/batches",
    "http://apis.pasqal.cloud/core-fast/api/v1/batches",
    "https://apis.pasqal.cloud.evil.example/core-fast/api/v1/batches",
])
def test_untrusted_endpoint_rejected_before_authentication(monkeypatch, url):
    pytest.importorskip("pasqal_cloud")
    from pasqal_cloud.http_client import HTTPClient
    client = HTTPClient()
    monkeypatch.setattr(client, "_get_url", lambda _: url)
    monkeypatch.setattr(client, "user_token", lambda: pytest.fail("token accessed"))
    with pytest.raises(ValueError, match="endpoint"):
        create_batch_once(client, {"device_type": "EMU_FREE"})


def test_retry_adapter_rejected_before_authentication(monkeypatch):
    pytest.importorskip("pasqal_cloud")
    from pasqal_cloud.http_client import HTTPClient
    from requests.adapters import HTTPAdapter
    client = HTTPClient()
    client.session.mount("https://", HTTPAdapter(max_retries=3))
    monkeypatch.setattr(client, "user_token", lambda: pytest.fail("token accessed"))
    with pytest.raises(ValueError, match="no-retry"):
        create_batch_once(client, {"device_type": "EMU_FREE"})


@pytest.mark.parametrize("region", [None, "sa"])
def test_installed_sdk_default_transport_allows_one_mocked_creation(monkeypatch, region):
    pytest.importorskip("pasqal_cloud")
    from importlib.metadata import version
    from pasqal_cloud.http_client import HTTPClient

    assert version("pasqal-cloud") == "0.24.0"
    client = HTTPClient(region=region)
    monkeypatch.setattr(client, "user_token", lambda: "test-token")
    calls = []

    class Response:
        status_code = 201

        def json(self):
            return {"data": {"id": "batch-test"}}

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return Response()

    monkeypatch.setattr(client.session, "request", request)
    assert create_batch_once(client, {"device_type": "EMU_FREE"}) == "batch-test"
    assert len(calls) == 1
    method, url, kwargs = calls[0]
    assert method == "POST"
    assert url == client._get_url("send_batch")
    assert kwargs["allow_redirects"] is False

