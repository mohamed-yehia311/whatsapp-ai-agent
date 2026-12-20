from __future__ import annotations

import logging

from app.config import Settings
from app.llm.base import LLMClient
from app.llm.fake import OfflineLLM

logger = logging.getLogger(__name__)


def build_llm(settings: Settings) -> LLMClient:
    """Pick the provider from LLM_PROVIDER; fall back to the offline fake without a key."""
    if settings.llm_provider == "gemini" and settings.llm_ready:
        from app.llm.gemini import GeminiClient

        return GeminiClient(settings)
    if settings.llm_provider == "openai" and settings.llm_ready:
        from app.llm.openai import OpenAIClient

        return OpenAIClient(settings)
    if settings.llm_provider != "fake":
        logger.warning("LLM_PROVIDER=%s has no API key: using OfflineLLM", settings.llm_provider)
    return OfflineLLM(dim=settings.embedding_dim)
