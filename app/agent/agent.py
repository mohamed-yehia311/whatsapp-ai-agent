"""LLM agent: history -> model -> (tool calls -> model)* -> reply text."""

from __future__ import annotations

import logging
from collections.abc import Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.prompts import build_system_prompt, detect_language
from app.agent.tools import ToolContext, ToolRegistry
from app.booking.service import format_price, list_services
from app.config import Settings
from app.db.models import Message
from app.llm.base import ChatMessage, LLMClient, LLMError
from app.pipeline import TurnContext

logger = logging.getLogger(__name__)

LLM_ERROR_REPLY = "عذرًا، عندي مشكلة مؤقتة في الرد الآن. من فضلك حاول مرة أخرى بعد قليل 🙏"
GAVE_UP_REPLY = "عذرًا، لم أستطع إكمال طلبك. هل تحب أن أحولك لأحد الموظفين؟"


def history_to_chat(history: list[Message]) -> list[ChatMessage]:
    msgs = [
        ChatMessage(role="user" if m.direction == "in" else "assistant", content=m.body)
        for m in history
        if m.sender != "system"
    ]
    while msgs and msgs[0].role != "user":  # providers expect the user to speak first
        msgs.pop(0)
    return msgs


async def services_context(session: AsyncSession, business_id: int) -> str:
    services = await list_services(session, business_id)
    if not services:
        return "No bookable services are configured: offer a staff member for bookings."
    lines = [
        f"{s.id}: {s.name} ({s.duration_min} min"
        + (f", {format_price(s.price)} EGP)" if s.price is not None else ")")
        for s in services
    ]
    return "Bookable services (service_id: name):\n" + "\n".join(lines)


class AgentResponder:
    def __init__(
        self,
        llm: LLMClient,
        settings: Settings,
        tools: Callable[[], ToolRegistry] | ToolRegistry | None = None,
    ) -> None:
        self.llm = llm
        self.settings = settings
        self._tools = tools or ToolRegistry()

    def _registry(self) -> ToolRegistry:
        return self._tools() if callable(self._tools) else self._tools

    async def respond(self, session: AsyncSession, ctx: TurnContext) -> str | None:
        conv = ctx.conversation
        registry = self._registry()
        tctx = ToolContext(
            session=session,
            settings=self.settings,
            llm=self.llm,
            business=ctx.business,
            customer=ctx.customer,
            conversation=conv,
        )
        extra = ""
        if "list_available_slots" in registry.names():
            extra = await services_context(session, ctx.business.id)
        system = build_system_prompt(
            ctx.business,
            registry.names(),
            extra,
            customer_language=detect_language(ctx.inbound.text),
        )
        messages = history_to_chat(ctx.history)
        specs = registry.specs() or None
        tokens = 0
        reply: str | None = None
        try:
            for _ in range(self.settings.agent_max_steps):
                resp = await self.llm.chat(system, messages, specs)
                tokens += resp.total_tokens
                if not resp.tool_calls:
                    reply = resp.text
                    break
                messages.append(
                    ChatMessage(
                        role="assistant",
                        content=resp.text or "",
                        tool_calls=resp.tool_calls,
                        raw=resp.raw,
                    )
                )
                for call in resp.tool_calls:
                    logger.info("tool call", extra={"tool": call.name})
                    result = await registry.execute(call.name, call.arguments, tctx)
                    messages.append(
                        ChatMessage(
                            role="tool", content=result, tool_call_id=call.id, name=call.name
                        )
                    )
            else:
                logger.warning("agent hit max steps")
        except LLMError as exc:
            logger.error("llm failed: %s", exc)
            reply = LLM_ERROR_REPLY
        finally:
            conv.tokens_used = (conv.tokens_used or 0) + tokens
        ctx.events.extend(tctx.events)
        return reply or GAVE_UP_REPLY
