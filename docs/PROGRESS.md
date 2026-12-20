# Progress log

Each phase entry: what was done, how to verify, what's next, and the backend
concepts behind it (learning notes). Newest at the bottom.

## Config issues
_None recorded yet._

## Blocked
_Nothing blocked._

## Phase 0 — Skeleton ✅ (2026-12-20)
**Done**
- Repo layout (`app/`, `migrations/`, `tests/`, `scripts/`), `pyproject.toml` with ruff/mypy
  (strict)/pytest config, Dockerfile, Docker Compose (api, worker, postgres+pgvector, redis),
  settings via `pydantic-settings`, JSON logging, `/health`, Alembic (async) with a first
  migration enabling `vector` and `btree_gist`, Makefile, GitHub Actions CI.

**Verify**
- `make up` then `curl localhost:8000/health` → `{"status":"ok",...}`
- `make test`, `make lint`

**Learning notes**
- *Settings & secrets*: every config value is an env var. Secrets are `SecretStr`, so printing
  the settings object shows `**********`. Tests set `APP_ENV=test`, which stops `.env` from
  being read at all, so a test can never accidentally hit a real API with your key.
- *Why test against real Postgres*: pgvector search, `ON CONFLICT` and exclusion constraints
  are Postgres features; SQLite would hide bugs in exactly those places. Tests run the real
  Alembic migrations, so a broken migration fails CI. See `docs/decisions/0001-*.md`.

**Next**: Phase 1 — webhook, signature check, queue, worker dedupe + echo, simulator.

## Phase 1 — Webhook & queue ✅ (2026-12-20)
**Done**
- `GET /webhook` (Meta verification challenge) and `POST /webhook` with `X-Hub-Signature-256`
  HMAC check, payload parser (text, buttons, lists; media → polite "text only" reply).
- One ARQ job per message (job id = WhatsApp message id); 503 if Redis is down so Meta retries.
- Worker stores customer / conversation / inbound message, dedupes on the UNIQUE
  `wa_message_id`, answers with an echo, stores the reply with `latency_ms`, sends it.
- `WhatsAppClient` (httpx) with retries + exponential backoff + jitter on 429/5xx/network
  errors; fails fast on 4xx. Fake sender for tests and simulator.
- Simulator: `make simulate MSG="..."` signs a Meta-shaped payload, posts it and prints the
  reply from the DB. Simulated messages are never sent to real WhatsApp.
- `make check-config` validates the real WhatsApp and Gemini credentials without printing
  them. Result today: both OK (WhatsApp is a Meta *test number*).

**Verify**
- `make up && make simulate MSG="السلام عليكم"` → `< وصلتني رسالتك: السلام عليكم`
- `make test` (29 tests, incl. 5 concurrent duplicates → exactly one reply), `make lint`.

**Learning notes**
- *Fast webhook*: the HTTP handler does only cheap work (HMAC, JSON parse, Redis push,
  ~5 ms). Anything slow lives in the worker, so Meta never times out and re-sends.
- *Idempotency*: the database, not the application, guarantees "only once":
  `INSERT … ON CONFLICT DO NOTHING RETURNING id` is atomic. If two workers race, Postgres lets
  exactly one insert win. Tests prove it by running 5 copies concurrently.
- *Backoff with jitter*: each retry waits a random time up to an exponentially growing cap, so
  many workers do not retry in sync. Only retry errors that can succeed later (429/5xx).
- *Race found by tests*: concurrent first messages tried to create the same business twice
  → fixed with `INSERT … ON CONFLICT DO NOTHING` and a partial unique index (one open
  conversation per customer). See decisions 0002–0005.

**Next**: Phase 2 — LLM client (Gemini + OpenAI), context from last N messages.

