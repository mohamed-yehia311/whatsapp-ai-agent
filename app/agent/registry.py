"""The tools the agent can use."""

from __future__ import annotations

from app.agent.kb_tools import search_kb_tool
from app.agent.notify_tool import notify_owner_tool
from app.agent.tools import ToolRegistry


def build_tool_registry() -> ToolRegistry:
    return ToolRegistry([search_kb_tool, notify_owner_tool])
