# whatsapp-ai-agent
Arabic-first WhatsApp AI customer-service agent: RAG answers, appointment booking, human
handoff. FastAPI, PostgreSQL + pgvector, Redis + ARQ. (Full README in progress — see
`docs/PROGRESS.md`.)

## Measured numbers
Laptop (12 threads), whole stack local: API (2 uvicorn workers), 1 ARQ worker (20 concurrent
jobs), Postgres 16 + pgvector, Redis 7. Load generator on the same machine. Worker uses the
offline LLM so these numbers measure *this system* (`make loadtest`, decision 0012).

| Scenario | Webhook throughput | Webhook latency p50 / p95 / p99 | Errors | End-to-end throughput | Reply latency p50 / p95 (incl. queue wait) |
|---|---|---|---|---|---|
| 300 msgs, concurrency 10 | 567 req/s | 13 / 32 / 80 ms | 0 | ~5,900 jobs/min | 1.8 / 2.9 s |
| 500 msgs, concurrency 50 | 186 req/s | 170 / 780 / 1,053 ms | 0 | ~5,900 jobs/min | 2.0 / 2.9 s |

Reply latency here is dominated by queue wait: hundreds of messages arrive within a second
and one worker drains them at ~98 jobs/s. With the real LLM (Gemini `gemini-3.5-flash-lite`,
free tier) a single reply takes **~1.0–1.7 s** for small talk and **~1.5–3.0 s** when the
agent calls a tool (KB search or booking): measured with `make simulate`, 2026-12-20.
