"""Google Gemini (Generative Language REST API) implementation of LLMClient."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx

from app.config import Settings, secret
from app.llm.base import ChatMessage, EmbedTask, LLMResponse, ToolCall, ToolSpec
from app.llm.http import post_json

_TASK_TYPES = {"document": "RETRIEVAL_DOCUMENT", "query": "RETRIEVAL_QUERY"}
_EMBED_BATCH = 100  # API limit per batchEmbedContents call


def _thinking_config(value: str) -> dict[str, Any] | None:
    """GEMINI_THINKING: "" (model default), a level ("minimal", "low", ...) or a token budget."""
    value = value.strip()
    if not value:
        return None
    if value.lstrip("-").isdigit():
        return {"thinkingBudget": int(value)}
    return {"thinkingLevel": value}


def to_gemini_contents(messages: list[ChatMessage]) -> list[dict[str, Any]]:
    contents: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "user":
            contents.append({"role": "user", "parts": [{"text": m.content}]})
        elif m.role == "assistant":
            if m.raw is not None:
                # Echo the model turn verbatim: keeps Gemini "thought signatures" valid.
                contents.append(m.raw)
                continue
            parts: list[dict[str, Any]] = []
            if m.content:
                parts.append({"text": m.content})
            parts += [{"functionCall": {"name": c.name, "args": c.arguments}} for c in m.tool_calls]
            contents.append({"role": "model", "parts": parts or [{"text": ""}]})
        else:  # tool result
            try:
                result: Any = json.loads(m.content)
            except ValueError:
                result = m.content
            part = {"functionResponse": {"name": m.name or "tool", "response": {"result": result}}}
            # All results for one model turn go in a single "user" turn.
            if contents and contents[-1].get("_tool_results"):
                contents[-1]["parts"].append(part)
            else:
                contents.append({"role": "user", "parts": [part], "_tool_results": True})
    for c in contents:
        c.pop("_tool_results", None)
    return contents


class GeminiClient:
    name = "gemini"

    def __init__(
        self,
        settings: Settings,
        http: httpx.AsyncClient | None = None,
        base_delay: float = 1.0,
    ) -> None:
        key = secret(settings.gemini_api_key)
        if not key:
            raise ValueError("GEMINI_API_KEY is not set")
        self._headers = {"x-goog-api-key": key}
        self._base = settings.gemini_api_base.rstrip("/")
        self._model = settings.gemini_model
        self._embed_model = settings.gemini_embedding_model
        self._dim = settings.embedding_dim
        self._thinking = _thinking_config(settings.gemini_thinking)
        self._max_output = settings.llm_max_output_tokens
        self._retries = settings.llm_max_retries
        self._base_delay = base_delay
        self._http = http or httpx.AsyncClient(timeout=settings.llm_timeout_s)

    async def chat(
        self, system: str, messages: list[ChatMessage], tools: list[ToolSpec] | None = None
    ) -> LLMResponse:
        generation: dict[str, Any] = {"temperature": 0.3, "maxOutputTokens": self._max_output}
        if self._thinking:
            generation["thinkingConfig"] = self._thinking
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": to_gemini_contents(messages),
            "generationConfig": generation,
        }
        if tools:
            payload["tools"] = [
                {
                    "functionDeclarations": [
                        {"name": t.name, "description": t.description, "parameters": t.parameters}
                        for t in tools
                    ]
                }
            ]
        data = await post_json(
            self._http,
            f"{self._base}/models/{self._model}:generateContent",
            payload,
            self._headers,
            retries=self._retries,
            base_delay=self._base_delay,
            what="gemini chat",
        )
        return parse_gemini_response(data)

    async def embed(self, texts: list[str], *, task: EmbedTask) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), _EMBED_BATCH):
            batch = texts[i : i + _EMBED_BATCH]
            payload = {
                "requests": [
                    {
                        "model": f"models/{self._embed_model}",
                        "content": {"parts": [{"text": t}]},
                        "taskType": _TASK_TYPES[task],
                        "outputDimensionality": self._dim,
                    }
                    for t in batch
                ]
            }
            data = await post_json(
                self._http,
                f"{self._base}/models/{self._embed_model}:batchEmbedContents",
                payload,
                self._headers,
                retries=self._retries,
                base_delay=self._base_delay,
                what="gemini embed",
            )
            out += [list(e["values"]) for e in data.get("embeddings", [])]
        return out


def parse_gemini_response(data: dict[str, Any]) -> LLMResponse:
    usage = data.get("usageMetadata") or {}
    input_tokens = int(usage.get("promptTokenCount") or 0)
    output_tokens = int(usage.get("candidatesTokenCount") or 0) + int(
        usage.get("thoughtsTokenCount") or 0
    )
    candidates = data.get("candidates") or []
    if not candidates:
        return LLMResponse(text=None, input_tokens=input_tokens, output_tokens=output_tokens)
    content = candidates[0].get("content") or {"role": "model", "parts": []}
    texts: list[str] = []
    calls: list[ToolCall] = []
    for part in content.get("parts") or []:
        if "functionCall" in part:
            fc = part["functionCall"]
            calls.append(
                ToolCall(
                    id=fc.get("id") or uuid.uuid4().hex[:12],
                    name=fc["name"],
                    arguments=dict(fc.get("args") or {}),
                )
            )
        elif "text" in part and not part.get("thought"):
            texts.append(part["text"])
    text = "".join(texts).strip() or None
    return LLMResponse(
        text=text,
        tool_calls=calls,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        raw={"role": "model", "parts": content.get("parts") or []},
    )
