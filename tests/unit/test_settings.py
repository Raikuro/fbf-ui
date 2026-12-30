"""Tests for fbf-ui TOML settings."""

from __future__ import annotations

from pathlib import Path

import pytest

from fbf.ui.settings import Settings, SettingsError, load_settings


def test_default_without_a_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("FBF_UI_CONFIG", raising=False)
    monkeypatch.setattr("fbf.ui.settings.DEFAULT_SETTINGS_FILE", tmp_path / "missing.toml")
    assert load_settings() == Settings()


def test_file_named_by_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "settings.toml"
    path.write_text('[api]\nurl = "https://api.example.test:9443"\n', encoding="utf-8")
    monkeypatch.setenv("FBF_UI_CONFIG", str(path))
    assert load_settings() == Settings(api_url="https://api.example.test:9443")


def test_named_file_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = tmp_path / "missing.toml"
    monkeypatch.setenv("FBF_UI_CONFIG", str(path))
    with pytest.raises(SettingsError, match="does not exist"):
        load_settings()


def test_unknown_setting(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = tmp_path / "settings.toml"
    path.write_text("[api]\nother = 1\n", encoding="utf-8")
    monkeypatch.setenv("FBF_UI_CONFIG", str(path))
    with pytest.raises(SettingsError, match="unknown setting"):
        load_settings()


def test_bad_toml(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = tmp_path / "settings.toml"
    path.write_text("[api\n", encoding="utf-8")
    monkeypatch.setenv("FBF_UI_CONFIG", str(path))
    with pytest.raises(SettingsError, match="not valid TOML"):
        load_settings()


@pytest.mark.parametrize(
    "url",
    [
        "127.0.0.1:8765",
        "http://127.0.0.1:not-a-port",
        "http://127.0.0.1:0",
        "http://user:secret@127.0.0.1:8765",
        "http://127.0.0.1:8765/?a=b",
        "http://127.0.0.1:8765/#a",
        8765,
    ],
)
def test_bad_urls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, url: object
) -> None:
    path = tmp_path / "settings.toml"
    if isinstance(url, str):
        path.write_text(f'[api]\nurl = "{url}"\n', encoding="utf-8")
    else:
        path.write_text("[api]\nurl = 8765\n", encoding="utf-8")
    monkeypatch.setenv("FBF_UI_CONFIG", str(path))
    with pytest.raises(SettingsError, match="http or https"):
        load_settings()


def test_repository_settings_file_is_valid_and_has_same_keys() -> None:
    import tomllib

    from fbf.ui.settings import DEFAULT_SETTINGS_FILE

    data = tomllib.loads(DEFAULT_SETTINGS_FILE.read_text(encoding="utf-8"))
    assert set(data) == {"api"}
    assert set(data["api"]) == {"url"}
