# 0002 — Background jobs with ARQ on Redis

## Context
The WhatsApp gateway expects the webhook to answer 200 within a few seconds and retries (for hours) when it
does not. An LLM reply can take 2–10 s and may hit rate limits. That work cannot happen inside
the HTTP request.

## Decision
- The webhook only validates the signature, parses, enqueues one job per message and returns.
- ARQ (asyncio job queue on Redis) runs the jobs in a separate `worker` process. It is async
  like the rest of the code, tiny, and uses Redis we need anyway (rate limits, counters).
- Job id = `wa:<whatsapp message id>`: ARQ will not enqueue a second job with the same id
  while the first one is queued or its result is kept (1 h) — a cheap first dedupe layer.
- If Redis is down the webhook returns 503, so WAHA re-delivers later instead of the message
  being lost.
- `JobQueue` is a small protocol; tests use an in-memory implementation.

## Trade-offs
- vs Celery: Celery is heavier, sync-first and needs more config; nothing here needs its
  features (chords, beat, multiple brokers).
- vs FastAPI `BackgroundTasks`: work would die with the API process and could not scale
  separately or survive restarts.
- vs Postgres-as-queue (`SKIP LOCKED`): one fewer service, but Redis is also used for rate
  limiting; ARQ is simpler than writing a queue.
- ARQ is in maintenance mode; the `JobQueue` protocol keeps a later swap cheap.
