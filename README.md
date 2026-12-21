# WhatsApp AI Agent — Arabic-first customer service for small businesses

A WhatsApp bot for a small business (clinic or shop) that **answers from the business's own
documents**, **books, reschedules and cancels appointments**, and **hands the chat to a human**
when needed. The owner gets a dashboard to read every conversation, take over, reply, and
manage bookings and the knowledge base.

Built as a backend portfolio project: async Python, idempotent message processing, a database
constraint that makes double booking impossible, RAG on pgvector, tests against real
PostgreSQL, and measured performance.

![Owner dashboard: a conversation](docs/screenshots/conversation.png)

## What a conversation looks like
```
👤 بكم تنظيف الأسنان؟
🤖 تنظيف الأسنان وإزالة الجير بـ 400 جنيه، ومدة الجلسة حوالي 45 دقيقة. تحب أحجز لك موعد؟ 😊
👤 الساعة 12 الظهر يوم السبت تمام
🤖 تم حجز تنظيف الأسنان وإزالة الجير يوم السبت 2026-12-26 الساعة 12:00 ظهراً.
👤 Can I speak to a person? I have a complaint
🤖 I've connected you with a staff member. Someone from our team will reply here soon.
   (the bot now stays silent; the owner gets an alert and replies from the dashboard)
```
Real replies from the running system (Gemini `gemini-3.5-flash-lite`, example clinic).
It answers in the customer's language and dialect (Egyptian Arabic, MSA, English).

## Architecture
```
Customer's WhatsApp ◄──► WAHA container (linked device of the bot's phone)
      │  POST /webhook  (HMAC-SHA512)          ▲ POST /api/sendText (from the worker)
      ▼
┌────────────────────┐  enqueue (job id = message id)  ┌─────────┐
│ FastAPI            │ ──────────────────────────────► │  Redis  │◄── rate limits
│  /webhook  (~10 ms)│                                 └────┬────┘
│  /admin (JWT+HTMX) │                                      │
│  /admin/api        │                            ┌─────────▼──────────────────────────┐
└─────────┬──────────┘                            │ ARQ worker                          │
          │                                       │ 1 dedupe: INSERT … ON CONFLICT      │
          ▼                                       │ 2 lock conversation, load history   │
┌────────────────────┐ ◄───────────────────────── │ 3 agent: LLM ⇄ tools                │
│ PostgreSQL 16      │                            │   search_kb · list_available_slots  │
│ + pgvector (HNSW)  │                            │   book / cancel · handoff_to_human  │
│ + exclusion constr.│                            │ 4 send reply (retry + backoff)      │
└────────────────────┘                            └──────────────┬──────────────────────┘
                                                                 │ LLMClient
                                                   Gemini (default) · OpenAI · offline fake
```
- **Fast webhook**: verify signature, enqueue, return 200. Everything slow runs in the worker.
- **At most once**: `messages.wa_message_id` is `UNIQUE`; the worker inserts with
  `ON CONFLICT DO NOTHING` and stops if the row already exists (tested with 5 concurrent copies).
- **No double booking**: `EXCLUDE USING gist (business_id WITH =, tstzrange(starts_at, ends_at) WITH &&) WHERE status='booked'`.
- **RAG**: heading-aware chunks → `gemini-embedding-2` (768 dims, cached) → pgvector HNSW
  cosine search, scoped per business.
- **Handoff**: conversation status `bot | human | closed`; while `human` the bot is silent.

Every design choice has a short note (context → decision → trade-offs) in
[`docs/decisions/`](docs/decisions/).

## Quick start (local)
Requirements: Docker + Docker Compose, `make`, Python 3.12 (only for running tests/lint on the host).
```bash
cp .env.example .env            # add GEMINI_API_KEY and JWT_SECRET
make whatsapp                   # start everything, then scan the QR code with the bot's phone
make setup-business             # load data/business.json + data/knowledge.md
make create-admin EMAIL=you@example.com PASSWORD='a long password'
```
Send a WhatsApp message to the bot's number from another phone. Dashboard:
http://localhost:8000/admin. Step by step, and what to do when it does not work:
[`docs/MANUAL_STEPS.md`](docs/MANUAL_STEPS.md).

> **Use a spare number.** The connection uses [WAHA](https://waha.devlike.pro), which is not an
> official WhatsApp product: WhatsApp may ban the number.

No Gemini key? The app starts with a warning and uses an offline keyword-based LLM.
`make check-config` checks the WhatsApp connection and the Gemini key without printing secrets.

| Command | What it does |
|---|---|
| `make up` / `make down` / `make logs` | start / stop / tail the stack |
| `make test` | test suite (starts Postgres in Docker if needed) |
| `make lint` | ruff (lint + format check) + mypy `--strict` |
| `make whatsapp` | link a WhatsApp number (QR code) and start everything |
| `make setup-business` | load name, hours, services and knowledge from `data/` (idempotent) |
| `make ingest SRC="data/x.pdf https://site/faq"` | add KB documents (PDF, DOCX, TXT/MD, HTML, URLs) |
| `make create-admin EMAIL=… PASSWORD=…` | dashboard login |
| `make check-config` | check the WhatsApp connection and the Gemini key |
| `make loadtest N=500 C=50` | load test webhook + worker |
| `make wheelhouse` | pre-download wheels for Docker builds on slow networks |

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

With the real LLM (Gemini free tier) one reply takes **~1–2 s** for small talk and
**~1.5–3.5 s** when the agent calls a tool (KB search, booking), measured with
single messages. Live latency percentiles: `GET /admin/api/metrics`.

## Tests and quality
- **104 tests** (pytest + pytest-asyncio + httpx), run against a real PostgreSQL + pgvector
  database migrated by Alembic; LLM, WhatsApp and Redis are fakes — no network in tests.
- Covers: signature check, dedupe under concurrency, retries/backoff, Gemini/OpenAI request
  shapes, agent tool loop, Arabic RAG, slots/booking/cancel, concurrent double-booking,
  handoff, JWT auth + tenant isolation, dashboard, rate limits, token caps, WhatsApp login.
- `ruff` + `mypy --strict`; GitHub Actions runs lint + tests on every push.

## Project layout
```
app/
  api/          webhook, admin JSON API, HTMX dashboard, metrics, health
  whatsapp/     signature check, event parser, WAHA client (+ fake)
  llm/          LLMClient interface: Gemini, OpenAI, offline/scripted fakes, retry
  agent/        prompt, agent loop, tools (search_kb, booking, handoff)
  rag/          loaders (PDF/DOCX/TXT/URL), chunking, cached embeddings, search
  booking/      slots, book (exclusion constraint), cancel
  admin/        auth (bcrypt + JWT), queries/actions
  worker/       ARQ worker settings, jobs
  pipeline.py   one incoming message, end to end
migrations/     Alembic (async)
scripts/        whatsapp_login, setup_business, ingest, create_admin, check_config, loadtest
docs/           SPEC, PROGRESS, decisions/, DEPLOY, MANUAL_STEPS, screenshots
```

## Deploy
Single VPS with Docker Compose and Caddy (automatic HTTPS): [`docs/DEPLOY.md`](docs/DEPLOY.md).

![Inbox](docs/screenshots/inbox.png)

## Privacy note
The default LLM is the Gemini **free tier**, where Google may use the data to improve its
products. Use only fictional data with it (the example clinic is fictional); use a paid
tier or another provider for real customers.
