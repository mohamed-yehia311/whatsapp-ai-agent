"""OpenAI (Chat Completions REST API) implementation of LLMClient. Optional provider."""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.config import Settings, secret
from app.llm.base import ChatMessage, EmbedTask, LLMResponse, ToolCall, ToolSpec
from app.llm.http import post_json


def to_openai_messages(system: str, messages: list[ChatMessage]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for m in messages:
        if m.role == "tool":
            out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content})
        elif m.role == "assistant" and m.tool_calls:
            out.append(
                {
                    "role": "assistant",
                    "content": m.content or None,
                    "tool_calls": [
                        {
                            "id": c.id,
                            "type": "function",
                            "function": {
                                "name": c.name,
                                "arguments": json.dumps(c.arguments, ensure_ascii=False),
                            },
                        }
                        for c in m.tool_calls
                    ],
                }
            )
        else:
            out.append({"role": m.role, "content": m.content})
    return out


class OpenAIClient:
    name = "openai"

    def __init__(
        self, settings: Settings, http: httpx.AsyncClient | None = None, base_delay: float = 1.0
    ) -> None:
        key = secret(settings.openai_api_key)
        if not key:
            raise ValueError("OPENAI_API_KEY is not set")
        self._headers = {"Authorization": f"Bearer {key}"}
        self._base = settings.openai_api_base.rstrip("/")
        self._model = settings.openai_model
        self._embed_model = settings.openai_embedding_model
        self._dim = settings.embedding_dim
        self._max_output = settings.llm_max_output_tokens
        self._retries = settings.llm_max_retries
        self._base_delay = base_delay
        self._http = http or httpx.AsyncClient(timeout=settings.llm_timeout_s)

    async def chat(
        self, system: str, messages: list[ChatMessage], tools: list[ToolSpec] | None = None
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": to_openai_messages(system, messages),
            "temperature": 0.3,
            "max_tokens": self._max_output,
        }
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in tools
            ]
        data = await post_json(
            self._http,
            f"{self._base}/chat/completions",
            payload,
            self._headers,
            retries=self._retries,
            base_delay=self._base_delay,
            what="openai chat",
        )
        msg = data["choices"][0]["message"]
        calls = [
            ToolCall(
                id=c["id"],
                name=c["function"]["name"],
                arguments=json.loads(c["function"].get("arguments") or "{}"),
            )
            for c in msg.get("tool_calls") or []
        ]
        usage = data.get("usage") or {}
        return LLMResponse(
            text=(msg.get("content") or "").strip() or None,
            tool_calls=calls,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
        )

    async def embed(self, texts: list[str], *, task: EmbedTask) -> list[list[float]]:
        data = await post_json(
            self._http,
            f"{self._base}/embeddings",
            {"model": self._embed_model, "input": texts, "dimensions": self._dim},
            self._headers,
            retries=self._retries,
            base_delay=self._base_delay,
            what="openai embed",
        )
        rows = sorted(data["data"], key=lambda r: r["index"])
        return [list(r["embedding"]) for r in rows]
