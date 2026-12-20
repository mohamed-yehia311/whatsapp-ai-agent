# 0005 — Retries with exponential backoff and jitter

## Context
Both WhatsApp and Gemini (free tier!) return 429 under load and occasionally 5xx.

## Decision
- One helper, `app/retry.py`: retry only `RetryableError` (HTTP 429, 5xx, network errors).
  4xx like 400/401/403 are bugs or bad config: fail fast, retrying will not help.
- Delay = *full jitter*: `uniform(0, min(cap, base * 2^attempt))`. Honour `Retry-After` when
  the server sends it.
- WhatsApp: 4 retries, base 0.5 s. LLM: 5 retries, base 1 s, cap 20 s.

## Trade-offs
- Full jitter spreads retries from many workers so they do not hit the API in lock-step (the
  "thundering herd"), at the cost of a less predictable single-request latency.
- Retrying inside the job keeps the reply in order; very long outages end with a logged
  failure (delivery_status=failed) instead of an endless retry loop.
