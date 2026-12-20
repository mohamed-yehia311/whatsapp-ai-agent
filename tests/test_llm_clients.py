import json
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.llm.base import ChatMessage, LLMError, ToolCall, ToolSpec
from app.llm.factory import build_llm
from app.llm.fake import OfflineLLM, hash_embed
from app.llm.gemini import GeminiClient, to_gemini_contents
from app.llm.openai import OpenAIClient

TOOL = ToolSpec(
    "search_kb", "search", {"type": "object", "properties": {"query": {"type": "string"}}}
)


def _settings(**kw: Any) -> Settings:
    base: dict[str, Any] = {
        "gemini_api_key": "G-SECRET",
        "openai_api_key": "O-SECRET",
        "llm_max_retries": 2,
        "gemini_model": "test-flash",
        "gemini_embedding_model": "test-embed",
        "embedding_dim": 8,
    }
    base.update(kw)
    return Settings(_env_file=None, **base)


def _gemini(handler: Any, **kw: Any) -> GeminiClient:
    return GeminiClient(
        _settings(**kw),
        http=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        base_delay=0,
    )


async def test_gemini_chat_request_and_function_call_parsing() -> None:
    seen: list[httpx.Request] = []

    def handle(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [
                                {"text": "thinking...", "thought": True},
                                {
                                    "functionCall": {"name": "search_kb", "args": {"query": "سعر"}},
                                    "thoughtSignature": "sig",
                                },
                            ],
                        }
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 10,
                    "candidatesTokenCount": 5,
                    "thoughtsTokenCount": 3,
                },
            },
        )

    client = _gemini(handle, gemini_thinking="minimal")
    resp = await client.chat("SYS", [ChatMessage("user", "بكم؟")], [TOOL])
    assert resp.text is None
    assert [(c.name, c.arguments) for c in resp.tool_calls] == [("search_kb", {"query": "سعر"})]
    assert (resp.input_tokens, resp.output_tokens) == (10, 8)
    assert resp.raw is not None and resp.raw["parts"][1]["thoughtSignature"] == "sig"

    req = seen[0]
    assert req.url.path.endswith("/models/test-flash:generateContent")
    assert req.headers["x-goog-api-key"] == "G-SECRET"
    body = json.loads(req.content)
    assert body["systemInstruction"]["parts"][0]["text"] == "SYS"
    assert body["contents"] == [{"role": "user", "parts": [{"text": "بكم؟"}]}]
    assert body["tools"][0]["functionDeclarations"][0]["name"] == "search_kb"
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "minimal"}


def test_gemini_contents_echo_raw_and_merge_tool_results() -> None:
    raw = {
        "role": "model",
        "parts": [
            {"functionCall": {"name": "a", "args": {}}},
            {"functionCall": {"name": "b", "args": {}}},
        ],
    }
    contents = to_gemini_contents(
        [
            ChatMessage("user", "q"),
            ChatMessage(
                "assistant", tool_calls=[ToolCall("1", "a", {}), ToolCall("2", "b", {})], raw=raw
            ),
            ChatMessage("tool", '{"x": 1}', tool_call_id="1", name="a"),
            ChatMessage("tool", "plain", tool_call_id="2", name="b"),
            ChatMessage("assistant", "done"),
        ]
    )
    assert contents[1] is raw
    assert contents[2] == {
        "role": "user",
        "parts": [
            {"functionResponse": {"name": "a", "response": {"result": {"x": 1}}}},
            {"functionResponse": {"name": "b", "response": {"result": "plain"}}},
        ],
    }
    assert contents[3] == {"role": "model", "parts": [{"text": "done"}]}


async def test_gemini_retries_429_using_retry_delay_then_succeeds() -> None:
    calls = 0

    def handle(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(
                429,
                json={
                    "error": {
                        "code": 429,
                        "details": [
                            {
                                "@type": "type.googleapis.com/google.rpc.RetryInfo",
                                "retryDelay": "0s",
                            }
                        ],
                    }
                },
            )
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})

    resp = await _gemini(handle).chat("s", [ChatMessage("user", "hi")])
    assert resp.text == "ok" and calls == 2


async def test_gemini_bad_key_raises_llm_error_without_secret() -> None:
    def handle(req: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "API key not valid."}})

    with pytest.raises(LLMError) as info:
        await _gemini(handle).chat("s", [ChatMessage("user", "hi")])
    assert info.value.status_code == 400
    assert "API key not valid" in str(info.value) and "G-SECRET" not in str(info.value)


async def test_gemini_gives_up_after_retries() -> None:
    def handle(req: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    with pytest.raises(LLMError):
        await _gemini(handle).chat("s", [ChatMessage("user", "hi")])


async def test_gemini_embed_batches_and_sets_dimension() -> None:
    bodies: list[dict[str, Any]] = []

    def handle(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        bodies.append(body)
        return httpx.Response(
            200, json={"embeddings": [{"values": [0.1] * 8} for _ in body["requests"]]}
        )

    vectors = await _gemini(handle).embed([f"t{i}" for i in range(150)], task="query")
    assert len(vectors) == 150 and len(bodies) == 2
    first = bodies[0]["requests"][0]
    assert first["outputDimensionality"] == 8 and first["taskType"] == "RETRIEVAL_QUERY"
    assert first["model"] == "models/test-embed"


async def test_openai_chat_and_embed() -> None:
    seen: list[dict[str, Any]] = []

    def handle(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        seen.append(body)
        assert req.headers["authorization"] == "Bearer O-SECRET"
        if req.url.path.endswith("/embeddings"):
            return httpx.Response(
                200,
                json={"data": [{"index": 1, "embedding": [2.0]}, {"index": 0, "embedding": [1.0]}]},
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "c1",
                                    "type": "function",
                                    "function": {
                                        "name": "search_kb",
                                        "arguments": '{"query": "x"}',
                                    },
                                }
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 7, "completion_tokens": 2},
            },
        )

    client = OpenAIClient(
        _settings(), http=httpx.AsyncClient(transport=httpx.MockTransport(handle)), base_delay=0
    )
    msgs = [
        ChatMessage("user", "q"),
        ChatMessage("assistant", tool_calls=[ToolCall("c0", "search_kb", {"query": "q"})]),
        ChatMessage("tool", "{}", tool_call_id="c0", name="search_kb"),
    ]
    resp = await client.chat("SYS", msgs, [TOOL])
    assert resp.tool_calls[0].arguments == {"query": "x"} and resp.total_tokens == 9
    sent = seen[0]["messages"]
    assert sent[0] == {"role": "system", "content": "SYS"}
    assert sent[2]["tool_calls"][0]["function"]["name"] == "search_kb"
    assert sent[3] == {"role": "tool", "tool_call_id": "c0", "content": "{}"}
    assert await client.embed(["a", "b"], task="document") == [[1.0], [2.0]]


def test_factory_falls_back_to_offline_without_key() -> None:
    assert isinstance(build_llm(_settings(llm_provider="gemini", gemini_api_key=None)), OfflineLLM)
    assert isinstance(build_llm(_settings(llm_provider="fake")), OfflineLLM)
    assert isinstance(build_llm(_settings(llm_provider="gemini")), GeminiClient)
    assert isinstance(build_llm(_settings(llm_provider="openai")), OpenAIClient)


def test_hash_embedding_similarity() -> None:
    def cos(a: list[float], b: list[float]) -> float:
        return sum(x * y for x, y in zip(a, b, strict=True))

    q = hash_embed("بكم تنظيف الأسنان؟", 256)
    near = hash_embed("سعر تنظيف الاسنان 300 جنيه", 256)
    far = hash_embed("مواعيد العمل من السبت إلى الخميس", 256)
    assert cos(q, near) > cos(q, far)
    assert hash_embed("السَّلام", 64) == hash_embed("السلام", 64)
