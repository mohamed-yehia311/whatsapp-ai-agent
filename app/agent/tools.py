"""Agent tool registry: JSON-schema specs for the LLM + async handlers."""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models import Business, Conversation, Customer
from app.llm.base import LLMClient, ToolSpec

logger = logging.getLogger(__name__)


@dataclass
class ToolContext:
    session: AsyncSession
    settings: Settings
    llm: LLMClient
    business: Business
    customer: Customer
    conversation: Conversation
    # Side effects the pipeline must perform after the turn (e.g. notify the owner).
    events: list[dict[str, Any]] = field(default_factory=list)


ToolHandler = Callable[[ToolContext, dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass
class Tool:
    spec: ToolSpec
    handler: ToolHandler


class ToolRegistry:
    def __init__(self, tools: list[Tool] | None = None) -> None:
        self._tools = {t.spec.name: t for t in tools or []}

    def specs(self) -> list[ToolSpec]:
        return [t.spec for t in self._tools.values()]

    def names(self) -> set[str]:
        return set(self._tools)

    async def execute(self, name: str, args: dict[str, Any], ctx: ToolContext) -> str:
        """Run a tool and return its JSON result. Errors become data for the model."""
        tool = self._tools.get(name)
        if tool is None:
            return json.dumps({"error": f"unknown tool {name}"})
        try:
            result = await tool.handler(ctx, args)
        except ToolInputError as exc:
            result = {"error": str(exc)}
        except Exception:
            logger.exception("tool %s failed", name)
            result = {"error": "internal error while running the tool"}
        return json.dumps(result, ensure_ascii=False, default=str)


class ToolInputError(ValueError):
    """Bad arguments from the model (unknown service, invalid date, ...)."""
