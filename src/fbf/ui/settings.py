"""Settings for fbf-ui, read from a TOML file."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_SETTINGS_FILE = Path(__file__).resolve().parents[3] / "fbf-ui.toml"
DEFAULT_API_URL = "http://127.0.0.1:8765"
_ENV_SETTINGS_FILE = "FBF_UI_CONFIG"
_API_URL_ERROR = (
    "api.url must be an http or https URL, without a user, a query, or a fragment"
)


class SettingsError(ValueError):
    """The settings file cannot be read or is not valid."""


@dataclass(frozen=True, slots=True)
class Settings:
    api_url: str = DEFAULT_API_URL


def _is_api_url(value: object) -> bool:
    if (
        not isinstance(value, str)
        or not value.isascii()
        or not value.isprintable()
        or " " in value
    ):
        return False
    try:
        parts = urlsplit(value)
        return (
            parts.scheme in ("http", "https")
            and bool(parts.hostname)
            and parts.port != 0
            and not any(mark in value for mark in "@?#")
        )
    except ValueError:
        return False


def _unknown_setting(path: Path, name: str) -> SettingsError:
    return SettingsError(
        f"{path} has an unknown setting, '{name}'. The settings are: api.url"
    )


def _settings_path(explicit: str | None) -> Path:
    if explicit is None:
        return DEFAULT_SETTINGS_FILE
    try:
        return Path(explicit).expanduser()
    except (RuntimeError, ValueError) as error:
        raise SettingsError(f"{explicit}: invalid path: {error}") from error


def _from_data(path: Path, data: dict[str, object]) -> Settings:
    for name in data:
        if name != "api":
            raise _unknown_setting(path, name)
    api = data.get("api", {})
    if not isinstance(api, dict):
        raise SettingsError(f"{path}: api must be a table")
    for name in api:
        if name != "url":
            raise _unknown_setting(path, f"api.{name}")
    url = api.get("url", DEFAULT_API_URL)
    if isinstance(url, str) and _is_api_url(url):
        return Settings(api_url=url)
    raise SettingsError(f"{path}: {_API_URL_ERROR}")


def load_settings() -> Settings:
    explicit = os.environ.get(_ENV_SETTINGS_FILE)
    path = _settings_path(explicit)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        if explicit is None:
            return Settings()
        raise SettingsError(f"{path} does not exist") from error
    except IsADirectoryError as error:
        raise SettingsError(f"{path} is a directory") from error
    except PermissionError as error:
        raise SettingsError(
            f"{path} cannot be read: {error.strerror or error}"
        ) from error
    except UnicodeDecodeError as error:
        raise SettingsError(f"{path} is not UTF-8 text") from error
    except OSError as error:
        raise SettingsError(
            f"{path} cannot be read: {error.strerror or error}"
        ) from error
    try:
        data = tomllib.loads(text)
    except ValueError as error:
        raise SettingsError(f"{path} is not valid TOML: {error}") from error
    except RecursionError as error:
        raise SettingsError(f"{path} is nested too deeply") from error
    return _from_data(path, data)
