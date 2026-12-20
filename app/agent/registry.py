"""The tools the agent can use."""

from __future__ import annotations

from app.agent.booking_tools import BOOKING_TOOLS, handoff_tool
from app.agent.kb_tools import search_kb_tool
from app.agent.tools import Tool, ToolRegistry


def default_tools() -> list[Tool]:
    return [search_kb_tool, *BOOKING_TOOLS, handoff_tool]


def build_tool_registry() -> ToolRegistry:
    return ToolRegistry(default_tools())
