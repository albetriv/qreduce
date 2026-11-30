"""Offline IBM credential resolution tests with synthetic secrets."""

from pathlib import Path

import pytest

from qreduce.solving.mwis.ibm_credentials import (
    IBMCredentials,
    IBMCredentialsError,
    resolve_ibm_credentials,
)


def test_precedence_and_redaction(tmp_path):
    path = tmp_path / "credential"
    path.write_text("[default]\ntoken=file-secret\ninstance=file-instance\n")
    env = {"IBM_QUANTUM_TOKEN": "env-secret", "IBM_QUANTUM_INSTANCE": "env-instance"}
    explicit = {"token": "explicit-secret", "instance": "explicit-instance"}
    assert resolve_ibm_credentials(explicit, environ=env, path=path).token == "explicit-secret"
    assert resolve_ibm_credentials(environ=env, path=path).token == "env-secret"
    assert resolve_ibm_credentials(environ={}, path=path).token == "file-secret"
    assert "secret" not in repr(resolve_ibm_credentials(explicit))
    assert resolve_ibm_credentials(IBMCredentials("a", "b")) == IBMCredentials("a", "b")


@pytest.mark.parametrize("credentials,env", [
    ({}, {}),
    (IBMCredentials("secret", " "), {}),
    ({"token": 1, "instance": "secret"}, {}),
    (None, {"IBM_QUANTUM_TOKEN": "secret"}),
    (None, {"IBM_QUANTUM_TOKEN": "", "IBM_QUANTUM_INSTANCE": "secret"}),
])
def test_incomplete_sources_never_fallback(credentials, env, tmp_path):
    path = tmp_path / "credential"
    path.write_text("[default]\ntoken=file\ninstance=file\n")
    with pytest.raises(IBMCredentialsError) as error:
        resolve_ibm_credentials(credentials, environ=env, path=path)
    assert "secret" not in str(error.value)


def test_default_path_and_profiles(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    path = tmp_path / ".ibm" / "credentials"
    path.parent.mkdir()
    path.write_text("[default]\ntoken=one\ninstance=first\n[research]\ntoken=two%\ninstance=second\n")
    assert resolve_ibm_credentials(environ={}).token == "one"
    assert resolve_ibm_credentials(environ={}, profile="research").token == "two%"
    with pytest.raises(IBMCredentialsError):
        resolve_ibm_credentials(environ={}, profile="absent")


def test_profile_isolation(tmp_path):
    path = tmp_path / "credential"
    path.write_text("[DEFAULT]\ninstance=secret\n[default]\ntoken=one\n[other]\ninstance=two\n")
    for profile in ("default", "other", "DEFAULT"):
        with pytest.raises(IBMCredentialsError) as error:
            resolve_ibm_credentials(environ={}, profile=profile, path=path)
        assert "secret" not in str(error.value)


@pytest.mark.parametrize("content", [b"[bad\nsecret", b"[default]\ntoken=secret\ntoken=other", b'\xff'])
def test_malformed_file_redacted(tmp_path, content):
    path = tmp_path / "credential"
    path.write_bytes(content)
    with pytest.raises(IBMCredentialsError) as error:
        resolve_ibm_credentials(environ={}, path=path)
    assert "secret" not in str(error.value)
    assert error.value.__cause__ is None


def test_missing_file_redacted(tmp_path):
    with pytest.raises(IBMCredentialsError) as error:
        resolve_ibm_credentials(environ={}, path=tmp_path / "secret")
    assert "secret" not in str(error.value)
