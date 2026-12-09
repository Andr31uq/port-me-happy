"""Runtime settings, read from the environment (and from the repo-root `.env` when run natively).

Owned by the orchestrator (Lane 0). Import with `from settings import settings`.
Secrets are `SecretStr`, so they never show up in logs or reprs; call `.get_secret_value()`
only at the point where the client is created.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent
REPO_ROOT = BACKEND_DIR.parent
CONFIG_DIR = BACKEND_DIR / "config"


class MissingSettingError(RuntimeError):
    """A required value is not set in the environment / `.env`."""


class Settings(BaseSettings):
    # env_ignore_empty: a blank `KEY=` line from .env.example counts as "not set"
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"), env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True
    )

    # --- keys ---
    # PMH_ANTHROPIC_API_KEY is a second name for the same key, for shells that already carry their own
    # ANTHROPIC_* variables (a Claude Code session): there the plain name could be read by the wrong program.
    anthropic_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("anthropic_api_key", "pmh_anthropic_api_key")
    )
    apify_token: SecretStr | None = None
    youtube_api_key: SecretStr | None = None
    brand24_api_key: SecretStr | None = None
    author_hash_salt: SecretStr | None = None

    # Where Claude calls go. Passed to the SDK explicitly, so an ANTHROPIC_BASE_URL left in the shell by
    # another tool (a Claude Code session sets one for itself) cannot redirect our calls and our key.
    claude_api_base_url: str = "https://api.anthropic.com"

    # --- models (CLAUDE.md rule 8: read from .env, never hardcoded) ---
    extract_model: str | None = None
    chat_model: str | None = None

    # --- prices, USD per million tokens (from the Anthropic pricing page) ---
    price_in_per_mtok_haiku: float | None = None
    price_out_per_mtok_haiku: float | None = None
    price_cache_write_per_mtok_haiku: float | None = None
    price_cache_read_per_mtok_haiku: float | None = None
    price_in_per_mtok_sonnet: float | None = None
    price_out_per_mtok_sonnet: float | None = None
    price_cache_write_per_mtok_sonnet: float | None = None
    price_cache_read_per_mtok_sonnet: float | None = None

    # --- budgets ---
    analysis_budget_usd: float = 70.0
    chat_budget_usd: float = 10.0
    apify_budget_usd: float = 10.0

    # --- storage / modes ---
    db_path: Path = REPO_ROOT / "data" / "voc.db"
    demo_mode: bool = False

    @property
    def data_dir(self) -> Path:
        return self.db_path.parent

    @property
    def snapshots_dir(self) -> Path:
        return self.data_dir / "snapshots"

    def require(self, name: str) -> str:
        """Return a required setting as plain text, or fail with a clear message."""
        value = getattr(self, name)
        if value is None or value == "":
            raise MissingSettingError(f"{name.upper()} is not set (see .env.example)")
        return value.get_secret_value() if isinstance(value, SecretStr) else value

    def missing(self, *names: str) -> list[str]:
        """Names (upper-case) of the given settings that are not set. Never returns values."""
        return [n.upper() for n in names if getattr(self, n) in (None, "")]

    def cost_usd(
        self,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
    ) -> float:
        """Estimated cost of one Claude call. `input_tokens` excludes cached tokens, as in `response.usage`."""
        name = model.lower()
        family = "haiku" if "haiku" in name else "sonnet" if "sonnet" in name else None
        if family is None:
            raise MissingSettingError(f"No price configured for model {model!r}")
        prices = []
        for kind in ("in", "out", "cache_read", "cache_write"):
            field = f"price_{kind}_per_mtok_{family}"
            price = getattr(self, field)
            if price is None:
                raise MissingSettingError(f"{field.upper()} is not set (see .env.example)")
            prices.append(price)
        p_in, p_out, p_cache_read, p_cache_write = prices
        return (
            input_tokens * p_in
            + output_tokens * p_out
            + cache_read_tokens * p_cache_read
            + cache_write_tokens * p_cache_write
        ) / 1_000_000


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
