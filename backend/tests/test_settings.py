import pytest

from settings import MissingSettingError, Settings


def test_blank_values_count_as_missing(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("PRICE_IN_PER_MTOK_SONNET", "")
    monkeypatch.setenv("YOUTUBE_API_KEY", "yt-key")
    s = Settings(_env_file=None)
    assert s.missing("anthropic_api_key", "youtube_api_key", "price_in_per_mtok_sonnet") == [
        "ANTHROPIC_API_KEY",
        "PRICE_IN_PER_MTOK_SONNET",
    ]
    with pytest.raises(MissingSettingError):
        s.require("anthropic_api_key")
    assert s.require("youtube_api_key") == "yt-key"


def test_secrets_are_not_shown_in_repr(monkeypatch):
    monkeypatch.setenv("APIFY_TOKEN", "super-secret-token")
    s = Settings(_env_file=None)
    assert "super-secret-token" not in repr(s)
    assert "super-secret-token" not in str(s.apify_token)


def test_models_have_no_default_in_code(monkeypatch):
    monkeypatch.delenv("EXTRACT_MODEL", raising=False)
    monkeypatch.delenv("CHAT_MODEL", raising=False)
    s = Settings(_env_file=None)
    assert s.extract_model is None and s.chat_model is None


def test_claude_key_has_a_second_name_for_shells_with_their_own_anthropic_variables(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("PMH_ANTHROPIC_API_KEY", "key-from-alias")
    s = Settings(_env_file=None)
    assert s.require("anthropic_api_key") == "key-from-alias"
    assert s.missing("anthropic_api_key") == []
    assert "key-from-alias" not in repr(s)

    monkeypatch.setenv("ANTHROPIC_API_KEY", "key-from-plain-name")
    assert Settings(_env_file=None).require("anthropic_api_key") == "key-from-plain-name"


def test_claude_base_url_ignores_the_ambient_anthropic_base_url(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://gateway.invalid")
    assert Settings(_env_file=None).claude_api_base_url == "https://api.anthropic.com"

    monkeypatch.setenv("CLAUDE_API_BASE_URL", "https://proxy.example")
    assert Settings(_env_file=None).claude_api_base_url == "https://proxy.example"
