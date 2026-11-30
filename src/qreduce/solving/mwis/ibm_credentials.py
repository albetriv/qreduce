"""Resolve private IBM credential profiles without combining sources."""

import os
from collections.abc import Mapping
from configparser import ConfigParser
from configparser import Error as ConfigError
from dataclasses import dataclass, field
from pathlib import Path


class IBMCredentialsError(ValueError):
    """An IBM credential source is missing, incomplete or malformed."""


@dataclass(frozen=True)
class IBMCredentials:
    """Hold redacted IBM authentication fields."""

    token: str = field(repr=False)
    instance: str = field(repr=False)


def _validated(values: Mapping[str, object]) -> IBMCredentials:
    keys = ("token", "instance")
    if any(not isinstance(values.get(key), str) or not values[key].strip() for key in keys):
        raise IBMCredentialsError("IBM credential source is incomplete.")
    return IBMCredentials(*(str(values[key]) for key in keys))


def resolve_ibm_credentials(
    credentials: Mapping[str, object] | IBMCredentials | None = None,
    *,
    profile: str = "default",
    environ: Mapping[str, str] | None = None,
    path: Path | None = None,
) -> IBMCredentials:
    """Resolve explicit, environment, then isolated INI profile credentials.

    An incomplete higher-priority source fails rather than falling back.
    Diagnostics never include credential values or file contents.
    """
    if credentials is not None:
        return _validated(vars(credentials) if isinstance(credentials, IBMCredentials) else credentials)

    env = os.environ if environ is None else environ
    names = {"token": "IBM_QUANTUM_TOKEN", "instance": "IBM_QUANTUM_INSTANCE"}
    if any(name in env for name in names.values()):
        return _validated({key: env.get(name) for key, name in names.items()})

    file_path = Path.home() / ".ibm" / "credentials" if path is None else Path(path)
    parser = ConfigParser(interpolation=None)
    try:
        with file_path.open(encoding="utf-8") as handle:
            parser.read_file(handle)
        if profile == parser.default_section or not parser.has_section(profile):
            raise IBMCredentialsError("IBM credential profile is unavailable.")
        values = dict(parser._sections[profile])
    except (OSError, UnicodeError, ConfigError):
        raise IBMCredentialsError("IBM credential file is unavailable or malformed.") from None
    return _validated(values)
