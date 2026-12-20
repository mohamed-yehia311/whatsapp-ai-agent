# 0006 — One `LLMClient` interface, plain HTTP, Gemini by default

## Context
The LLM must be swappable (Gemini free tier by default, OpenAI optional), testable without
network, and robust to free-tier 429s.

## Decision
- `LLMClient` protocol with two methods: `chat(system, messages, tools)` and
  `embed(texts, task)`. Provider-neutral types (`ChatMessage`, `ToolCall`, `ToolSpec`,
  `LLMResponse` with token counts).
- Implementations talk to the REST APIs with `httpx` directly instead of vendor SDKs:
  one retry policy for every provider (`app/llm/http.py`: 429/5xx/network → backoff+jitter,
  honours Gemini's `retryDelay`), `httpx.MockTransport` makes request/response tests exact,
  and fewer heavy dependencies.
- Gemini specifics: the model's turn is echoed back verbatim (`raw`) so Gemini 3 "thought
  signatures" stay valid during tool calls; thinking is configurable (`GEMINI_THINKING`).
- Model names only come from env (`GEMINI_MODEL`, `GEMINI_EMBEDDING_MODEL`). Defaults chosen
  on 2026-12-20 by measuring with the real key: `gemini-3.5-flash-lite` (~1.1 s for a
  tool call; `gemini-2.5-flash` now returns 404 for new users; `gemini-3.8-flash` returned 503
  then took 39 s) and `gemini-embedding-2` at 768 dimensions.
- No key → `OfflineLLM`, a keyword-driven fake that still exercises the tool-calling path,
  so the whole app runs offline. Tests use `ScriptedLLM` (queued responses).
- The agent loop (`app/agent/agent.py`) is provider-agnostic: model → tool calls → results →
  model, at most `AGENT_MAX_STEPS` rounds; LLM failure → polite apology, never a crash.

## Trade-offs
- Hand-written HTTP clients must follow API changes ourselves (SDKs do that for you), but
  the surface used here is small (2 endpoints per provider).
- `make check-config` makes a real 16-token call because a model can be *listed* and still
  refuse requests (exactly what happened with `gemini-2.5-flash`).
