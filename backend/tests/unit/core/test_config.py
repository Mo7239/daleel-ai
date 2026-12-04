from __future__ import annotations

import pytest
from pydantic import ValidationError

from daleel.core.config import Environment, ReasoningEffort, Settings, VectorProvider


def test_defaults_are_safe_for_local(make_settings: type[Settings]) -> None:
    s = make_settings()
    assert s.app.env is Environment.LOCAL
    assert (s.llm.agent_model, s.llm.summary_model) == ("gpt-6.2-sol", "gpt-6-luna")
    assert s.agent.reasoning_effort is None and s.agent.lock_ttl_s > s.agent.turn_timeout_s
    assert s.app.tz.key == "Africa/Cairo"


def test_nested_env_vars_are_read(make_settings: type[Settings], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB__HOST", "mysql.internal")
    monkeypatch.setenv("DB__PORT", "3307")
    monkeypatch.setenv("LLM__AGENT_MODEL", "gpt-6.1-terra")
    monkeypatch.setenv("AGENT__REASONING_EFFORT", "low")
    s = make_settings()
    assert (s.db.host, s.db.port, s.llm.agent_model) == ("mysql.internal", 3307, "gpt-6.1-terra")
    assert s.agent.reasoning_effort is ReasoningEffort.LOW


def test_db_url_is_async_utf8mb4_and_escapes_password(
    make_settings: type[Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DB__PASSWORD", "p@ss:w/rd")
    url = make_settings().db.url
    assert url.startswith("mysql+asyncmy://")
    assert "charset=utf8mb4" in url
    assert "p%40ss%3Aw%2Frd" in url                      # special chars can't break the URL


def test_secrets_are_hidden_in_repr(make_settings: type[Settings], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM__API_KEY", "sk-real-secret")
    s = make_settings()
    assert "sk-real-secret" not in repr(s)
    assert s.llm.api_key.get_secret_value() == "sk-real-secret"


def test_settings_are_immutable(make_settings: type[Settings]) -> None:
    s = make_settings()
    with pytest.raises(ValidationError):
        s.app = s.app                                     # type: ignore[misc]


def test_invalid_timezone_fails_fast(make_settings: type[Settings], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP__TIMEZONE", "Mars/Olympus")
    with pytest.raises(ValidationError):
        make_settings()


def test_redis_dbs_must_be_distinct(make_settings: type[Settings], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDIS__CACHE_DB", "0")
    with pytest.raises(ValidationError, match="different Redis DBs"):
        make_settings()


def test_checkpoints_must_live_in_db_0(make_settings: type[Settings], monkeypatch: pytest.MonkeyPatch) -> None:
    """Redis Search (used by the LangGraph checkpointer) only indexes DB 0 — any other DB fails at the first turn."""
    monkeypatch.setenv("REDIS__CHECKPOINT_DB", "1")
    with pytest.raises(ValidationError, match="must be 0"):
        make_settings()


def test_redis_url_includes_password_and_db(make_settings: type[Settings], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDIS__PASSWORD", "r3d!s")
    s = make_settings()
    assert s.redis.url(s.redis.checkpoint_db) == "redis://:r3d%21s@127.0.0.1:6379/0"


def test_pinecone_requires_api_key(make_settings: type[Settings], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VECTOR__PROVIDER", "pinecone")
    with pytest.raises(ValidationError, match="PINECONE_API_KEY"):
        make_settings()
    monkeypatch.setenv("VECTOR__PINECONE_API_KEY", "pc-key")
    assert make_settings().vector.provider is VectorProvider.PINECONE


def test_production_refuses_example_values(make_settings: type[Settings], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP__ENV", "production")
    monkeypatch.setenv("APP__DEBUG", "true")
    monkeypatch.setenv("DB__PASSWORD", "change-me")
    with pytest.raises(ValidationError) as exc:
        make_settings()
    msg = str(exc.value)
    assert "APP__DEBUG" in msg and "JWT_SECRET" in msg and "LLM__API_KEY" in msg and "DB__PASSWORD" in msg


def test_production_accepts_real_values(make_settings: type[Settings], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP__ENV", "production")
    monkeypatch.setenv("AUTH__JWT_SECRET", "x" * 48)
    monkeypatch.setenv("LLM__API_KEY", "sk-live-1234567890")
    monkeypatch.setenv("DB__PASSWORD", "a-real-strong-password")
    monkeypatch.setenv("MCP__SERVICE_SECRET", "m" * 48)
    monkeypatch.setenv("API__ALLOWED_ORIGINS", '["https://daleel.example"]')
    monkeypatch.setenv("API__COOKIE_SECURE", "true")
    monkeypatch.setenv("EMAIL__RESEND_API_KEY", "re_live_key")
    monkeypatch.setenv("CAPTCHA__ENABLED", "true")
    monkeypatch.setenv("CAPTCHA__TURNSTILE_SECRET", "0x4AAA-real")
    assert make_settings().app.env is Environment.PRODUCTION


def test_production_refuses_local_api_settings(make_settings: type[Settings], monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in [("APP__ENV", "production"), ("AUTH__JWT_SECRET", "x" * 48), ("LLM__API_KEY", "sk-live-1"),
                       ("DB__PASSWORD", "a-real-strong-password"), ("MCP__SERVICE_SECRET", "m" * 48),
                       ("API__ALLOWED_ORIGINS", '["http://localhost:5173"]'), ("API__COOKIE_SECURE", "false")]:
        monkeypatch.setenv(key, value)
    with pytest.raises(ValidationError, match=r"API__COOKIE_SECURE.*API__ALLOWED_ORIGINS"):
        make_settings()


def test_captcha_needs_a_secret_when_on(make_settings: type[Settings], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CAPTCHA__ENABLED", "true")
    monkeypatch.setenv("CAPTCHA__TURNSTILE_SECRET", "")
    with pytest.raises(ValidationError, match="TURNSTILE_SECRET"):
        make_settings()


@pytest.mark.parametrize("origins", ['["*"]', '["https://daleel.example/"]', "[]"])
def test_origins_must_be_exact(make_settings: type[Settings], monkeypatch: pytest.MonkeyPatch, origins: str) -> None:
    monkeypatch.setenv("API__ALLOWED_ORIGINS", origins)
    with pytest.raises(ValidationError, match="API__ALLOWED_ORIGINS"):
        make_settings()


def test_langsmith_enabled_requires_key(make_settings: type[Settings], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGSMITH__ENABLED", "true")
    with pytest.raises(ValidationError, match="LANGSMITH__API_KEY"):
        make_settings()


def test_a_conversation_lock_must_outlive_the_turn(make_settings: type[Settings],
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT__TURN_TIMEOUT_S", "120")
    monkeypatch.setenv("AGENT__LOCK_TTL_S", "100")
    with pytest.raises(ValidationError, match="lock_ttl_s"):
        make_settings()


def test_an_empty_reasoning_effort_means_the_model_default(make_settings: type[Settings],
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT__REASONING_EFFORT", "")                     # the line as .env.example ships it
    assert make_settings().agent.reasoning_effort is None
    for refused in ("extreme", "minimal"):                                # minimal: OpenAI says use low
        monkeypatch.setenv("AGENT__REASONING_EFFORT", refused)
        with pytest.raises(ValidationError, match="reasoning_effort"):
            make_settings()