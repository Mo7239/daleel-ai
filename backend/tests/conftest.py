"""Shared fixtures. Unit tests never read the developer's real .env."""
from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from pydantic_settings import SettingsConfigDict

from daleel.core.config import Settings, get_settings


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Remove every Daleel env var so each test starts from defaults, then reset the settings cache."""
    for key in list(os.environ):
        if key.split("__", 1)[0] in {"APP", "DB", "REDIS", "VECTOR", "LLM", "AUTH", "LANGSMITH"}:
            monkeypatch.delenv(key, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def make_settings() -> type[Settings]:
    """Settings class that ignores the .env file (values come only from env vars / kwargs)."""

    class _TestSettings(Settings):
        model_config = SettingsConfigDict(**{**Settings.model_config, "env_file": None})

    return _TestSettings
