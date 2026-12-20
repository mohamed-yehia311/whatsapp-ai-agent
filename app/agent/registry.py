"""The tools the agent can use. Each phase adds its tools here."""

from __future__ import annotations

from app.agent.kb_tools import search_kb_tool
from app.agent.tools import Tool, ToolRegistry


def default_tools() -> list[Tool]:
    return [search_kb_tool]


def build_tool_registry() -> ToolRegistry:
    return ToolRegistry(default_tools())
