# WhatsApp AI Agent: ask my AI version about my work

An AI version of me answers my WhatsApp while I am busy: questions about my projects, skills and
experience, in Arabic or English. If you have an offer or something urgent, it tells the real me.

Built as a backend project: async Python, a fast signed webhook with a worker behind it,
idempotent message processing, RAG on PostgreSQL + pgvector, and tests against a real database.

- **It writes as me** and answers only from my resume and project notes. Asked directly whether
  it is a bot, it says the truth. Personal questions get "I'll check and get back to you".
- **It steps out** when I write in the chat myself, or when the other person writes `stop`.
- **It protects the number**: typing time, one message at a time, daily limits, and a pause at the
  first warning from WhatsApp.

## Architecture
```
Visitor's WhatsApp  ◄──► WAHA container (linked device of my phone)
      │  POST /webhook  (HMAC-SHA512)          ▲ POST /api/sendText (from the worker)
      ▼
┌────────────────────┐  enqueue (job id = message id)  ┌─────────┐
│ FastAPI            │ ──────────────────────────────► │  Redis  │◄── gate, limits
│  /webhook  (~10 ms)│                                 └────┬────┘
│  chat gate         │                                      │
│  /health           │                            ┌─────────▼──────────────────────────┐
└─────────┬──────────┘                            │ ARQ worker                          │
          │                                       │ 1 dedupe: INSERT … ON CONFLICT      │
          ▼                                       │ 2 lock conversation, load history   │
┌────────────────────┐ ◄───────────────────────── │ 3 agent: LLM ⇄ tools                │
│ PostgreSQL 16      │                            │   search_kb · notify_owner          │
│                    │                            │ 4 type, then send the reply         │
└────────────────────┘                            └──────────────┬──────────────────────┘
                                                                 │ LLMClient
                                                   Gemini (default) · OpenAI · offline fake
```
- **Fast webhook**: verify signature, enqueue, return 200. Everything slow runs in the worker.
- **At most once**: `messages.wa_message_id` is `UNIQUE`; the worker inserts with
  `ON CONFLICT DO NOTHING` and stops if the row already exists (tested with 5 concurrent copies).
- **Chat gate**: in the webhook, before anything is stored or queued: groups, my own number,
  muted chats and (optionally) messages without a keyword are dropped.
- **Careful sending**: read receipt, typing time, one message at a time, daily limits, and a
  24-hour pause at the first restriction from WhatsApp. A failed send is never repeated blindly.
- **RAG**: heading-aware chunks → `gemini-embedding-2` (768 dims, cached) → pgvector HNSW
  cosine search.
- **Takeover**: when I write in a chat myself, the bot leaves it.

Every design choice has a short note (context → decision → trade-offs) in
[`docs/decisions/`](docs/decisions/).

## Quick start
Requirements: Docker with Compose, and `make`.
```bash
cp .env.example .env     # add GEMINI_API_KEY and OWNER_PHONE
make whatsapp            # start everything, then scan the QR code
```
Then write to the number from another phone. To make it yours, edit
[`data/profile.json`](data/profile.json) and [`data/knowledge.md`](data/knowledge.md) and run
`make up`. Daily use and problems: [`docs/MANUAL_STEPS.md`](docs/MANUAL_STEPS.md). Running it 24/7 in
the cloud for free (one command): [`docs/DEPLOY.md`](docs/DEPLOY.md).

> The connection uses [WAHA](https://waha.devlike.pro), which is not an official WhatsApp product:
> WhatsApp may ban the number. The bot lowers that risk
> ([decision 0014](docs/decisions/0014-personal-number-and-ban-safety.md)) but cannot remove it.

| Command | What it does |
|---|---|
| `make whatsapp` | start everything and link the number (QR code) |
| `make up` / `make down` / `make logs` | start or update / stop / follow the logs |
| `make check-config` | check the WhatsApp connection and the Gemini key |
| `make test` / `make lint` | tests / ruff + mypy `--strict` |
| `make loadtest N=500 C=50` | load test the webhook and the worker |
| `make wheelhouse` | download wheels once, for Docker builds on slow networks |

## Measured numbers
`make loadtest` on a laptop (12 threads), whole stack in Docker: API (2 uvicorn workers),
1 ARQ worker (20 concurrent jobs), Postgres 16 + pgvector, Redis 7; load generator on the same
machine. The worker uses the offline LLM, so this measures *this system*, not Gemini.

| Scenario | Webhook throughput | Webhook latency p50 / p95 / p99 | Errors | End-to-end | Reply latency p50 / p95 (incl. queue wait) |
|---|---|---|---|---|---|
| 300 msgs, concurrency 10 | 567 req/s | 13 / 32 / 80 ms | 0 | ~5,900 jobs/min | 1.8 / 2.9 s |
| 500 msgs, concurrency 50 | 173–186 req/s | 170–176 / 741–780 / 1,053–1,114 ms | 0 | ~4,750–5,900 jobs/min | 2.0–2.4 / 2.9–3.7 s |

(Ranges = two runs: host processes and Docker. Raw results: `docs/loadtest-*.json`.)
Reply latency under load is mostly queue wait: hundreds of messages arrive within a second and
one worker drains them at ~80–100 jobs/s; more worker processes scale this linearly.

With the real LLM an answer is ready in a few seconds; the bot then shows "typing" for 2–9 seconds.

## Tests and quality
**96 tests** run against a real PostgreSQL + pgvector database migrated by Alembic. The LLM,
WhatsApp and Redis are fakes, so tests need no network. They cover signatures, the chat gate, ban
protection, duplicates under concurrency, retries, the agent's tool loop, search and limits.
GitHub Actions runs lint and tests on every push.

## Project layout
```
app/
  api/          webhook, health
  whatsapp/     signature, event parser, chat gate, send guard, WAHA client (+ fake)
  agent/        prompt, agent loop, tools (search_kb, notify_owner)
  llm/          LLMClient interface: Gemini, OpenAI, offline/scripted fakes
  rag/          chunking, cached embeddings, search
  worker/       ARQ worker
  pipeline.py   one incoming message, end to end
data/           profile.json, knowledge.md: what the bot knows
migrations/     Alembic
scripts/        whatsapp_login, load_profile, check_config, loadtest
deploy/         setup.sh (fresh server → running bot), backup.sh
```

## Privacy
Messages in an open chat are stored in the local database and sent to the LLM provider. On the
Gemini free tier Google may use them to improve its products.
