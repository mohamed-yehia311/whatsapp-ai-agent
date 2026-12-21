"""Application settings, loaded from environment variables (and `.env` outside tests).

Secrets are never logged: `missing_config_warnings()` only reports *names* of unset variables.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Tests must never read the developer's real `.env` (real keys, real tokens).
_ENV_FILE = None if os.getenv("APP_ENV") == "test" else ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE, env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    app_env: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"
    log_json: bool = True

    database_url: str = "postgresql+asyncpg://agent:agent@localhost:5433/agent"
    redis_url: str = "redis://localhost:6380/0"

    # --- LLM ---------------------------------------------------------------
    llm_provider: Literal["gemini", "openai", "fake"] = "gemini"
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_embedding_model: str = "gemini-embedding-2"
    gemini_api_base: str = "https://generativelanguage.googleapis.com/v1beta"
    # "" = model default; a level ("minimal", "low", ...) for Gemini 3+; a number = budget.
    gemini_thinking: str = ""
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    openai_api_base: str = "https://api.openai.com/v1"
    embedding_dim: int = 768
    llm_timeout_s: float = 30.0
    llm_max_retries: int = 5
    llm_max_output_tokens: int = 1024
    agent_max_steps: int = 4
    kb_top_k: int = 5
    kb_min_score: float = 0.0  # let the model judge relevance; raise to filter
    history_messages: int = 10

    # --- WhatsApp through WAHA ----------------------------------------------
    waha_url: str = "http://localhost:3000"
    waha_api_key: SecretStr | None = None
    waha_hmac_key: SecretStr | None = None
    waha_session: str = "default"
    waha_max_retries: int = 4
    # Protection against bans: keep these low (see docs/decisions/0014).
    max_messages_per_day: int = 150
    max_new_chats_per_day: int = 20
    waha_max_message_age_s: int = 3600  # older messages (backlog after a disconnect) are ignored

    # --- Hardening ----------------------------------------------------------
    rate_limit_per_minute: int = 10
    conversation_token_cap: int = 60_000

    chat_active_hours: int = 12  # after this long without messages the keyword is needed again

    # Digits. Shared with people who ask for it, and receives the "someone is waiting" notes.
    owner_phone: str = ""

    @property
    def llm_ready(self) -> bool:
        if self.llm_provider == "gemini":
            return self.gemini_api_key is not None
        if self.llm_provider == "openai":
            return self.openai_api_key is not None
        return True


def missing_config_warnings(settings: Settings) -> list[str]:
    """Human-readable warnings for missing optional config. Never includes values."""
    warnings: list[str] = []
    if not settings.llm_ready:
        warnings.append(
            f"LLM_PROVIDER={settings.llm_provider} but its API key is not set: "
            "falling back to the offline fake LLM."
        )
    if not settings.waha_api_key:
        warnings.append(
            "WAHA_API_KEY not set: replies are logged and stored, not sent to WhatsApp "
            "(run `make whatsapp`)."
        )
    if not settings.waha_hmac_key:
        warnings.append(
            "WAHA_HMAC_KEY not set: webhook signatures are NOT verified (dev only; "
            "POST /webhook is rejected in prod)."
        )
    if not settings.owner_phone:
        warnings.append("OWNER_PHONE not set: nobody is notified about interested people.")
    return warnings


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()


def secret(value: SecretStr | None) -> str | None:
    """Unwrap a secret at the last moment it is needed (e.g. an HTTP header)."""
    return value.get_secret_value() if value is not None else None
