"""Provider-neutral LLM interface. Gemini and OpenAI implement it; tests use fakes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Role = Literal["user", "assistant", "tool"]
EmbedTask = Literal["document", "query"]


class LLMError(Exception):
    """LLM call failed after retries (or with a non-retryable error). Never contains secrets."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ChatMessage:
    role: Role
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None  # for role == "tool"
    name: str | None = None  # tool name, for role == "tool"
    # Provider-native assistant turn (e.g. Gemini parts with thought signatures) to echo back.
    raw: dict[str, Any] | None = None


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema (object)


@dataclass
class LLMResponse:
    text: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    raw: dict[str, Any] | None = None

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class LLMClient(Protocol):
    name: str

    async def chat(
        self, system: str, messages: list[ChatMessage], tools: list[ToolSpec] | None = None
    ) -> LLMResponse: ...

    async def embed(self, texts: list[str], *, task: EmbedTask) -> list[list[float]]: ...
