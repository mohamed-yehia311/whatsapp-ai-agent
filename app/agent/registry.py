"""The tools the agent can use. Each phase adds its tools here."""

from __future__ import annotations

from app.agent.tools import Tool, ToolRegistry


def default_tools() -> list[Tool]:
    return []


def build_tool_registry() -> ToolRegistry:
    return ToolRegistry(default_tools())
