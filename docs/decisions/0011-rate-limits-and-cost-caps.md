# 0011 — Rate limits, LLM cost caps, logs and metrics

## Context
A public WhatsApp number can be spammed; every message costs LLM tokens (free-tier quota).
We also need to *see* how the system behaves: latency, throughput, failures.

## Decision
- **Per-customer rate limit**: Redis fixed-window counter (`INCRBY` + `EXPIRE` in one
  MULTI/EXEC), key `rl:cust:<business>:<wa_id>:<minute>`, default 10 messages/min. The first
  message over the limit gets one polite "slow down" reply; later ones are stored but
  dropped silently (no LLM call). If Redis fails the limiter *fails open* (bot keeps working).
- **Per-conversation token cap** (`CONVERSATION_TOKEN_CAP`, default 60k): token usage from
  every LLM response is summed in `conversations.tokens_used`; over the cap the conversation
  is handed to a human instead of calling the LLM again.
- **Structured logs**: one JSON object per line (`ensure_ascii=False`, so Arabic is readable),
  with context fields bound per request (`request_id`) or job (`wa_message_id`) via
  `contextvars`. Each HTTP request logs method, path, status, duration.
- **Metrics from the database**: `GET /admin/api/metrics` computes p50/p95/p99 reply latency
  (`percentile_cont` over `messages.latency_ms`), jobs/min, failed sends, conversations
  awaiting a human, total tokens — for the last 5 min / 1 h / 24 h. Admin-only.

## Trade-offs
- Fixed windows allow a burst of up to 2× the limit across a window boundary; a sliding
  window or token bucket is smoother but needs a Lua script. Good enough against spam.
- Metrics computed by SQL need no Prometheus/Grafana stack; they cost a query per call and are
  not a time series. Exporting to Prometheus is the next step if this ran at scale.
