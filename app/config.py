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
    kb_top_k: int = 4
    kb_min_score: float = 0.0  # let the model judge relevance; raise to filter
    history_messages: int = 10

    # --- WhatsApp Cloud API -------------------------------------------------
    whatsapp_access_token: SecretStr | None = None
    whatsapp_phone_number_id: str | None = None
    whatsapp_app_secret: SecretStr | None = None
    whatsapp_verify_token: SecretStr | None = None
    whatsapp_api_version: str = "v23.0"
    whatsapp_api_base: str = "https://graph.facebook.com"
    whatsapp_max_retries: int = 4

    # --- Admin --------------------------------------------------------------
    jwt_secret: SecretStr | None = None
    jwt_ttl_minutes: int = 12 * 60

    # --- Hardening ----------------------------------------------------------
    rate_limit_per_minute: int = 10
    conversation_token_cap: int = 60_000

    # --- Demo mode (public WhatsApp demo number) ----------------------------
    demo_mode: bool = False
    demo_daily_messages_per_number: int = 40
    demo_daily_token_cap: int = 400_000
    demo_retention_hours: int = 24

    @property
    def llm_ready(self) -> bool:
        if self.llm_provider == "gemini":
            return self.gemini_api_key is not None
        if self.llm_provider == "openai":
            return self.openai_api_key is not None
        return True

    @property
    def whatsapp_send_ready(self) -> bool:
        return bool(self.whatsapp_access_token and self.whatsapp_phone_number_id)


def missing_config_warnings(settings: Settings) -> list[str]:
    """Human-readable warnings for missing optional config. Never includes values."""
    warnings: list[str] = []
    if not settings.llm_ready:
        warnings.append(
            f"LLM_PROVIDER={settings.llm_provider} but its API key is not set: "
            "falling back to the offline fake LLM."
        )
    if not settings.whatsapp_send_ready:
        warnings.append(
            "WHATSAPP_ACCESS_TOKEN / WHATSAPP_PHONE_NUMBER_ID not set: replies are logged "
            "and stored, not sent to WhatsApp."
        )
    if settings.whatsapp_app_secret is None:
        warnings.append(
            "WHATSAPP_APP_SECRET not set: webhook signatures are NOT verified (dev only; "
            "POST /webhook is rejected in prod)."
        )
    if settings.whatsapp_verify_token is None:
        warnings.append("WHATSAPP_VERIFY_TOKEN not set: GET /webhook verification will fail.")
    if settings.jwt_secret is None:
        warnings.append("JWT_SECRET not set: admin login is disabled.")
    return warnings


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()


def secret(value: SecretStr | None) -> str | None:
    """Unwrap a secret at the last moment it is needed (e.g. an HTTP header)."""
    return value.get_secret_value() if value is not None else None
