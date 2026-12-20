"""Offline LLMs: `ScriptedLLM` for tests, `OfflineLLM` for running without an API key.

Embeddings are deterministic hashed character n-grams: similar texts (sharing words or
word pieces) get similar vectors, which is enough for retrieval tests in Arabic or English.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field

from app.llm.base import ChatMessage, EmbedTask, LLMResponse, ToolCall, ToolSpec

_WORD = re.compile(r"\w+", re.UNICODE)
# Arabic diacritics (tashkeel) are ignored *only* for the fake vector, never stored stripped.
_TASHKEEL = re.compile(r"[\u064B-\u0652\u0670]")


def _bucket(feature: str, dim: int) -> tuple[int, float]:
    h = int.from_bytes(hashlib.blake2b(feature.encode(), digest_size=8).digest(), "big")
    return h % dim, (1.0 if (h >> 63) == 0 else -1.0)


def hash_embed(text: str, dim: int) -> list[float]:
    """Whole words weigh most; character trigrams add tolerance to spelling/affixes."""
    vec = [0.0] * dim
    for word in _WORD.findall(_TASHKEEL.sub("", text.lower())):
        if len(word) > 4 and word.startswith("ال"):
            word = word[2:]
        word = word.replace("أ", "ا").replace("إ", "ا").replace("ة", "ه").replace("ى", "ي")
        idx, sign = _bucket("w:" + word, dim)
        vec[idx] += sign
        padded = f"#{word}#"
        for i in range(max(1, len(padded) - 2)):
            idx, sign = _bucket(padded[i : i + 3], dim)
            vec[idx] += 0.25 * sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


@dataclass
class ScriptedLLM:
    """Returns queued responses in order and records every call (for assertions)."""

    responses: list[LLMResponse] = field(default_factory=list)
    dim: int = 768
    calls: list[tuple[str, list[ChatMessage], list[ToolSpec] | None]] = field(default_factory=list)
    embed_calls: int = 0
    name: str = "scripted"

    async def chat(
        self, system: str, messages: list[ChatMessage], tools: list[ToolSpec] | None = None
    ) -> LLMResponse:
        self.calls.append((system, list(messages), tools))
        if not self.responses:
            return LLMResponse(text="(no scripted response)", input_tokens=1, output_tokens=1)
        return self.responses.pop(0)

    async def embed(self, texts: list[str], *, task: EmbedTask) -> list[list[float]]:
        self.embed_calls += 1
        return [hash_embed(t, self.dim) for t in texts]


HANDOFF_WORDS = ("موظف", "انسان", "إنسان", "شكوى", "مدير", "human", "agent", "complain")


@dataclass
class OfflineLLM:
    """Keyword-driven stand-in used when no API key is configured. Not smart, but it exercises
    the same tool-calling path as a real model, so the whole pipeline runs offline."""

    dim: int = 768
    name: str = "offline"

    async def chat(
        self, system: str, messages: list[ChatMessage], tools: list[ToolSpec] | None = None
    ) -> LLMResponse:
        tool_names = {t.name for t in tools or []}
        last = messages[-1] if messages else ChatMessage(role="user", content="")
        if last.role == "tool":
            return LLMResponse(text=self._summarize_tool(last), input_tokens=50, output_tokens=30)
        text = last.content
        if "handoff_to_human" in tool_names and any(w in text.lower() for w in HANDOFF_WORDS):
            return self._call("handoff_to_human", {"reason": text[:200]})
        if "search_kb" in tool_names:
            return self._call("search_kb", {"query": text})
        return LLMResponse(
            text="(وضع تجريبي بدون نموذج لغوي) وصلتني رسالتك: " + text,
            input_tokens=20,
            output_tokens=10,
        )

    @staticmethod
    def _call(name: str, args: dict[str, object]) -> LLMResponse:
        return LLMResponse(
            text=None,
            tool_calls=[ToolCall(id=f"offline-{name}", name=name, arguments=dict(args))],
            input_tokens=40,
            output_tokens=10,
        )

    @staticmethod
    def _summarize_tool(msg: ChatMessage) -> str:
        try:
            data = json.loads(msg.content)
        except ValueError:
            return msg.content[:500]
        if msg.name == "search_kb":
            results = data.get("results") or []
            if not results:
                return "عذرًا، لا أجد هذه المعلومة. هل تريد التحدث مع أحد الموظفين؟"
            return str(results[0].get("content", ""))[:700]
        return str(data.get("message") or data)[:500]

    async def embed(self, texts: list[str], *, task: EmbedTask) -> list[list[float]]:
        return [hash_embed(t, self.dim) for t in texts]
