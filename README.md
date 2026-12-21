# WhatsApp AI Agent — Arabic-first customer service for small businesses

A WhatsApp bot for a small business (clinic or shop) that **answers from the business's own
documents**, **books, reschedules and cancels appointments**, and **hands the chat to a human**
when needed. The owner gets a dashboard to read every conversation, take over, reply, and
manage bookings and the knowledge base.

Built as a backend portfolio project: async Python, idempotent message processing, a database
constraint that makes double booking impossible, RAG on pgvector, tests against real
PostgreSQL, and measured performance.

![Demo: customer asks a price, books, asks for a person; the owner replies from the dashboard](docs/screenshots/demo.gif)

*The owner's dashboard during a simulated WhatsApp chat (real Gemini replies, fictional clinic):
price answered from the knowledge base → appointment booked → handoff to a human → staff reply
→ booking listed.*

> **Try it on WhatsApp / phone + dashboard video:** _coming soon_. Needs a deployed number:
> see `docs/MANUAL_STEPS.md` §4–6 (deploy, `wa.me` link + QR code, 60–90 s video).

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
Real replies from the running system (Gemini `gemini-3.5-flash-lite`, fictional demo clinic).
It answers in the customer's language and dialect (Egyptian Arabic, MSA, English).

## Architecture
```
WhatsApp Cloud API
      │  POST /webhook  (X-Hub-Signature-256)
      ▼
┌────────────────────┐  enqueue (job id = message id)  ┌─────────┐
│ FastAPI            │ ──────────────────────────────► │  Redis  │◄── rate limits, quotas
│  /webhook  (~10 ms)│                                 └────┬────┘
│  /admin (JWT+HTMX) │                                      │
│  /admin/api, /demo │                            ┌─────────▼──────────────────────────┐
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
cp .env.example .env            # add GEMINI_API_KEY; WhatsApp values are optional locally
make up                         # api, worker, postgres+pgvector, redis (migrations run on start)
make seed-demo                  # fictional dental clinic: hours, 6 services, Arabic KB
make simulate MSG="بكم تنظيف الأسنان؟"
make create-admin EMAIL=you@example.com PASSWORD='a long password'
open http://localhost:8000/admin
```
No Gemini key? The app starts with a warning and uses an offline keyword-based LLM, so the
whole pipeline still runs. `make check-config` validates your real WhatsApp/Gemini
credentials without printing them. Connecting a real WhatsApp number: `docs/MANUAL_STEPS.md`.

| Command | What it does |
|---|---|
| `make up` / `make down` / `make logs` | start / stop / tail the stack |
| `make test` | test suite (starts Postgres in Docker if needed) |
| `make lint` | ruff (lint + format check) + mypy `--strict` |
| `make simulate MSG="…" [FROM=2010…]` | send a signed fake WhatsApp message, print the reply |
| `make seed-demo` | seed the demo clinic (idempotent) |
| `make demo` | start in public-demo mode + seed; read-only view at `/demo/admin` |
| `make ingest SRC="data/x.pdf https://site/faq"` | add KB documents (PDF, DOCX, TXT/MD, HTML, URLs) |
| `make create-admin EMAIL=… PASSWORD=…` | dashboard login |
| `make check-config` | test WhatsApp + Gemini credentials (no secrets printed) |
| `make loadtest N=500 C=50` | load test webhook + worker |
| `make tunnel` | expose the local API with ngrok for Meta |
| `make qr NUMBER=2010…` | `wa.me` link + QR code |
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
`make simulate`. Live latency percentiles: `GET /admin/api/metrics`.

## Tests and quality
- **92 tests** (pytest + pytest-asyncio + httpx), run against a real PostgreSQL + pgvector
  database migrated by Alembic; LLM, WhatsApp and Redis are fakes — no network in tests.
- Covers: signature check, dedupe under concurrency, retries/backoff, Gemini/OpenAI request
  shapes, agent tool loop, Arabic RAG, slots/booking/cancel, concurrent double-booking,
  handoff, JWT auth + tenant isolation, dashboard, rate limits, token caps, demo mode.
- `ruff` + `mypy --strict`; GitHub Actions runs lint + tests on every push.

## Project layout
```
app/
  api/          webhook, admin JSON API, HTMX dashboard, demo view, metrics, health
  whatsapp/     signature check, payload parser, Cloud API client (+ fake)
  llm/          LLMClient interface: Gemini, OpenAI, offline/scripted fakes, retry
  agent/        prompt, agent loop, tools (search_kb, booking, handoff)
  rag/          loaders (PDF/DOCX/TXT/URL), chunking, cached embeddings, search
  booking/      slots, book (exclusion constraint), cancel
  admin/        auth (bcrypt + JWT), queries/actions
  worker/       ARQ worker settings, jobs, demo retention cron
  pipeline.py   one incoming message, end to end
migrations/     Alembic (async)
scripts/        simulate, ingest, seed_demo, create_admin, check_config, loadtest, qr
docs/           SPEC, PROGRESS, decisions/, DEPLOY, MANUAL_STEPS, screenshots
```

## Deploy
Single VPS with Docker Compose and Caddy (automatic HTTPS): [`docs/DEPLOY.md`](docs/DEPLOY.md).
Set `DEMO_MODE=true` for a public demo number (welcome message, `/reset`, per-number and
daily LLM quotas, 24 h data retention, read-only `/demo/admin`).

![Inbox](docs/screenshots/inbox.png)

## Privacy note
The default LLM is the Gemini **free tier**, where Google may use the data to improve its
products. Use only fictional demo data with it (the seeded clinic is fictional); use a paid
tier or another provider for real customers.
