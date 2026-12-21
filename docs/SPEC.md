# SPEC — WhatsApp AI Agent

## Goal
A business connects its WhatsApp number. Customers message it in Arabic (or English).
The agent:
1. Answers questions from the business knowledge base (products/services, prices, FAQ, policies).
2. Books, reschedules, or cancels appointments.
3. Hands the conversation to a human when asked, when unsure, or on complaints.
The owner sees all conversations and bookings and can take over any chat.

## Architecture

```
WhatsApp (WAHA)
      │  POST /webhook (signed)
      ▼
┌──────────────┐   enqueue    ┌──────────┐
│  FastAPI API │ ───────────► │  Redis   │
│  - webhook   │              └────┬─────┘
│  - admin API │                   │
└──────┬───────┘              ┌────▼──────────────────────────┐
       │                      │ ARQ worker                     │
       │                      │ 1. dedupe (message id)         │
       ▼                      │ 2. load conversation + history │
┌──────────────┐ ◄─────────── │ 3. agent: LLM + tools          │
│ PostgreSQL   │              │    search_kb / booking /       │
│ + pgvector   │              │    handoff_to_human            │
└──────────────┘              │ 4. send reply (retry+backoff)  │
                              └────────────────────────────────┘
```

## Data model (initial)
- `businesses` — id, name, wa_phone_number_id, timezone, settings (json)
- `customers` — id, business_id, wa_id (phone), name, created_at
- `conversations` — id, business_id, customer_id, status (`bot` | `human` | `closed`), last_message_at
- `messages` — id, conversation_id, wa_message_id (UNIQUE), direction (`in`|`out`), body, created_at, latency_ms
- `kb_documents` — id, business_id, title, source, created_at
- `kb_chunks` — id, document_id, content, embedding (vector), metadata
- `services` — id, business_id, name, duration_min, price
- `appointments` — id, business_id, customer_id, service_id, starts_at, status

## Agent tools
- `search_kb(query)` → top-k chunks (pgvector cosine) with sources
- `list_available_slots(service, date)`
- `book_appointment(service, starts_at)` / `cancel_appointment(id)`
- `handoff_to_human(reason)` → sets conversation status to `human`, notifies owner

Rules: answer only from KB/tool results; if not found, say so and offer handoff.
Reply in the customer's language and dialect register.

## Phases (do in order; each ends with passing tests + a short summary)

**Phase 0 — Skeleton**
Repo layout, Docker Compose (api, worker, postgres+pgvector, redis), settings, `/health`,
Alembic setup, Makefile, ruff/mypy/pytest config, GitHub Actions CI.

**Phase 1 — Webhook & queue**
`POST /webhook` with HMAC signature check,
parse text messages, enqueue job, worker dedupes by `wa_message_id` and replies with an echo.
WhatsApp client with retries/backoff.

**Phase 2 — Conversations & LLM**
Persist customers/conversations/messages. `LLMClient` interface (OpenAI + Gemini).
Reply using last N messages as context. Record `latency_ms` per reply.

**Phase 3 — Knowledge base (RAG)**
Ingestion CLI/API for PDF, DOCX, plain text, and URLs → chunk → embed → pgvector.
`search_kb` tool. Tests with a small Arabic sample KB (fake embeddings in tests).

**Phase 4 — Booking & handoff**
Services, slots, appointments with no double booking (DB constraint/transaction).
`handoff_to_human`; while status is `human`, the bot stays silent.

**Phase 5 — Admin**
JWT-protected admin API + simple dashboard (Jinja2 + HTMX): conversations list,
transcript view, take over / return to bot, send manual reply, bookings list, KB upload.

**Phase 6 — Hardening & proof**
Per-customer rate limit, LLM token/cost cap per conversation, structured logs,
basic metrics (p50/p95 reply latency, jobs/min). Load test the webhook + worker
(Locust or k6) and put the numbers in README. Deploy guide for a VPS (Caddy + TLS).

**Phase 7 — Real WhatsApp number**
- Connect an ordinary WhatsApp number through WAHA (`make whatsapp`, QR code). WhatsApp is the
  only way to chat with the bot.
- Business data in files: `data/business.json`, `data/knowledge.md` (`make setup-business`).
- Production: deploy to a VPS behind Caddy (HTTPS) with Docker Compose.
- Put every step only the owner can do in `docs/MANUAL_STEPS.md`.

(Later, optional: n8n integration via outbound event webhooks.)

## Definition of done (portfolio)
- One-command local start, CI green, test coverage on core paths
- README: problem, architecture diagram, measured numbers, how to deploy
- `docs/decisions/` explains the main backend choices
