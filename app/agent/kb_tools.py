"""search_kb: details about the owner's work from data/knowledge.md."""

from __future__ import annotations

from typing import Any

from app.agent.tools import Tool, ToolContext, ToolInputError
from app.llm.base import ToolSpec
from app.rag.search import search_kb

SEARCH_KB = ToolSpec(
    name="search_kb",
    description=(
        "Search my resume and project notes (projects, skills, experience, education, "
        "certificates, interests, contact). Returns the most relevant passages."
    ),
    parameters={
        "type": "object",
        "properties": {"query": {"type": "string", "description": "What to look for, in English."}},
        "required": ["query"],
    },
)


async def _search(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query") or "").strip()
    if not query:
        raise ToolInputError("query is required")
    hits = await search_kb(ctx.session, ctx.llm, ctx.settings, query=query[:500])
    return {
        "results": [{"content": h.content, "score": h.score} for h in hits],
        "note": "Answer only from these results." if hits else "Nothing relevant found.",
    }


search_kb_tool = Tool(SEARCH_KB, _search)
