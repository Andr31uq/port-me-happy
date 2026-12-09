import logging

import pytest

import settings as settings_module
from settings import MissingSettingError, RedactSecretsFilter, Settings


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

    # with both set, the project's own name wins: the plain one may belong to another program
    monkeypatch.setenv("ANTHROPIC_API_KEY", "key-from-plain-name")
    assert Settings(_env_file=None).require("anthropic_api_key") == "key-from-alias"

    monkeypatch.delenv("PMH_ANTHROPIC_API_KEY")
    assert Settings(_env_file=None).require("anthropic_api_key") == "key-from-plain-name"


def test_claude_base_url_ignores_the_ambient_anthropic_base_url(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://gateway.invalid")
    assert Settings(_env_file=None).claude_api_base_url == "https://api.anthropic.com"

    monkeypatch.setenv("CLAUDE_API_BASE_URL", "https://proxy.example")
    assert Settings(_env_file=None).claude_api_base_url == "https://proxy.example"


def test_redact_removes_secret_values_and_url_credentials(monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "AIzaSy-real/key+1")
    monkeypatch.setenv("APIFY_TOKEN", "apify_api_SECRET")
    monkeypatch.setenv("AUTHOR_HASH_SALT", "abc")  # too short to search for: would blank out ordinary text
    s = Settings(_env_file=None)
    message = (
        "<HttpError 403 when requesting https://youtube.googleapis.com/youtube/v3/search?part=snippet"
        "&key=AIzaSy-real%2Fkey%2B1&q=digi returned 'quotaExceeded'> token apify_api_SECRET, abc stays"
    )
    clean = s.redact(message)
    assert "AIzaSy" not in clean and "apify_api_SECRET" not in clean
    assert "&key=***&q=digi" in clean and "abc stays" in clean
    # a credential in a URL is removed even when it is not one of our settings
    assert s.redact("GET https://x.example/v1?token=zzz999&page=2") == "GET https://x.example/v1?token=***&page=2"
    assert s.redact(None) == "None"


def test_log_filter_redacts_message_arguments_and_traceback(monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "AIzaSy-logged-key")
    monkeypatch.setattr(settings_module, "settings", Settings(_env_file=None))
    try:
        raise RuntimeError("request to https://api.example/search?key=AIzaSy-logged-key failed")
    except RuntimeError as exc:
        import sys

        record = logging.LogRecord("x", logging.ERROR, __file__, 1, "search failed: %s", (exc,), sys.exc_info())
    assert RedactSecretsFilter().filter(record) is True
    line = logging.Formatter("%(message)s").format(record)
    assert "AIzaSy-logged-key" not in line
    assert "search failed: request to https://api.example/search?key=*** failed" in line
    assert "RuntimeError" in line  # the traceback is still there, cleaned


@pytest.mark.parametrize("value", ["nan", "inf", "-1"])
def test_budgets_must_be_finite_and_not_negative(monkeypatch, value):
    from pydantic import ValidationError

    monkeypatch.setenv("APIFY_BUDGET_USD", value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
