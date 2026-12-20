# 0012 — Load testing with a small asyncio script

## Context
SPEC suggests Locust or k6. We need to (1) hit the webhook with *correctly signed*
Meta-shaped payloads and (2) know when the *worker* has finished every job, which only the
database can tell.

## Decision
`scripts/loadtest.py` (httpx + asyncio, no new dependency): fires N signed simulator payloads
with concurrency C, records per-request latency, then polls Postgres until every message has
a stored reply and computes end-to-end jobs/min and reply-latency percentiles. Generated data
is deleted afterwards. `make loadtest` runs the worker with the offline LLM
(`docker-compose.loadtest.yml`) so the numbers describe this system, not Gemini; real-LLM
latency is measured separately with a few sequential simulator messages.

## Trade-offs
- Locust gives a web UI and distributed workers; unnecessary at this scale and it would still
  need custom code for signing and for the "until processed" measurement.
- The load generator runs on the same machine as the stack, so numbers are conservative.
