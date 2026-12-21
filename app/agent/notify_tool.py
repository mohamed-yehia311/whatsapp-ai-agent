"""notify_owner: tell the real person that somebody is waiting for them."""

from __future__ import annotations

from typing import Any

from app.agent.tools import Tool, ToolContext, ToolInputError
from app.llm.base import ToolSpec

NOTIFY_OWNER = ToolSpec(
    name="notify_owner",
    description=(
        "Send the real me a WhatsApp note about this chat: a job or project offer, an interview, "
        "a request to talk to me, or a question you cannot answer."
    ),
    parameters={
        "type": "object",
        "properties": {
            "summary": {
                "type": "string",
                "description": "One or two sentences: who they are and what they want.",
            }
        },
        "required": ["summary"],
    },
)


async def _notify(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    summary = str(args.get("summary") or "").strip()
    if not summary:
        raise ToolInputError("summary is required")
    # Sent by the pipeline after the turn is committed.
    ctx.events.append({"type": "notify_owner", "summary": summary[:500]})
    return {"message": "Noted. I will reply in this chat myself."}


notify_owner_tool = Tool(NOTIFY_OWNER, _notify)
