# 0011 — Rate limits, LLM cost caps and logs

## Context
A public WhatsApp number can be spammed; every message costs LLM tokens (free-tier quota).
We also need to *see* how the system behaves: latency, throughput, failures.

## Decision
- **Per-customer rate limit**: Redis fixed-window counter (`INCRBY` + `EXPIRE` in one
  MULTI/EXEC), key `rl:cust:<wa_id>:<minute>`, default 10 messages/min. The first
  message over the limit gets one polite "slow down" reply; later ones are stored but
  dropped silently (no LLM call). If Redis fails the limiter *fails open* (bot keeps working).
- **Per-conversation token cap** (`CONVERSATION_TOKEN_CAP`, default 60k): token usage from
  every LLM response is summed in `conversations.tokens_used`; over the cap the bot
  says that I will answer myself, without calling the LLM again.
- **Structured logs**: one JSON object per line (`ensure_ascii=False`, so Arabic is readable),
  with context fields bound per request (`request_id`) or job (`wa_message_id`) via
  `contextvars`. Each HTTP request logs method, path, status, duration.

## Trade-offs
- Fixed windows allow a burst of up to 2× the limit across a window boundary; a sliding
  window or token bucket is smoother but needs a Lua script. Good enough against spam.
