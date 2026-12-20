"""search_kb tool."""

from __future__ import annotations

from typing import Any

from app.agent.tools import Tool, ToolContext, ToolInputError
from app.llm.base import ToolSpec
from app.rag.search import search_kb

SEARCH_KB = ToolSpec(
    name="search_kb",
    description=(
        "Search the business knowledge base (services, prices, opening hours, address, FAQ, "
        "policies). Returns the most relevant passages with their source."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "What to look for, in the customer's language.",
            }
        },
        "required": ["query"],
    },
)


async def _search(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query") or "").strip()
    if not query:
        raise ToolInputError("query is required")
    hits = await search_kb(
        ctx.session, ctx.llm, ctx.settings, business_id=ctx.business.id, query=query[:500]
    )
    return {
        "results": [{"content": h.content, "source": h.title, "score": h.score} for h in hits],
        "note": "Answer only from these results." if hits else "Nothing relevant found.",
    }


search_kb_tool = Tool(SEARCH_KB, _search)
