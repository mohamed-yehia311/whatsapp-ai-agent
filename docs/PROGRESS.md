# Progress log

> Phases 0–7 describe the project when they were written: a bot for small businesses. Phase 8 turned
> it into a personal portfolio assistant and removed booking, the dashboard and the simulator.

Each phase entry: what was done, how to verify, what's next, and the backend
concepts behind it (learning notes). Newest at the bottom.

## Config issues
- **`GEMINI_MODEL` default `gemini-2.5-flash` → HTTP 404** "This model models/gemini-2.5-flash
  is no longer available to new users" (found 2026-12-20, Phase 2). The model is still listed
  by the API, so only a real call shows it. *Fixed in code*: default is now
  `gemini-3.5-flash-lite` (+ `gemini-embedding-2`). Your `.env` does not set `GEMINI_MODEL`,
  so nothing to do. If you ever set it, use a model that `make check-config` reports as OK.

## Blocked
- **`docker build` timed out downloading packages from PyPI** (Phase 6–7, 4 attempts:
  `ReadTimeoutError: HTTPSConnectionPool(host='files.pythonhosted.org')`; every change to
  `pyproject.toml`/`Dockerfile` invalidates the pip layer). *Workaround*: `make wheelhouse`
  downloads all wheels once on the host into `wheelhouse/` (git-ignored); the Dockerfile installs
  from it offline when present and falls back to PyPI (with longer timeout + retries) when not.
  Builds now finish in about a minute. CI is unaffected (GitHub runners have a fast network).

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
- `GET /webhook` (verification challenge) and `POST /webhook` with `X-Hub-Signature-256`
  HMAC check, payload parser (text, buttons, lists; media → polite "text only" reply).
- One ARQ job per message (job id = WhatsApp message id); 503 if Redis is down so the message is re-delivered.
- Worker stores customer / conversation / inbound message, dedupes on the UNIQUE
  `wa_message_id`, answers with an echo, stores the reply with `latency_ms`, sends it.
- `WhatsAppClient` (httpx) with retries + exponential backoff + jitter on 429/5xx/network
  errors; fails fast on 4xx. Fake sender for tests and simulator.
- Simulator: `make simulate MSG="..."` signs a WhatsApp-shaped payload, posts it and prints the
  reply from the DB. Simulated messages are never sent to real WhatsApp.
- `make check-config` validates the real WhatsApp and Gemini credentials without printing
  them. Result today: both OK .

**Verify**
- `make up && make simulate MSG="السلام عليكم"` → `< وصلتني رسالتك: السلام عليكم`
- `make test` (29 tests, incl. 5 concurrent duplicates → exactly one reply), `make lint`.

**Learning notes**
- *Fast webhook*: the HTTP handler does only cheap work (HMAC, JSON parse, Redis push,
  ~5 ms). Anything slow lives in the worker, so the sender never times out and re-sends.
- *Idempotency*: the database, not the application, guarantees "only once":
  `INSERT … ON CONFLICT DO NOTHING RETURNING id` is atomic. If two workers race, Postgres lets
  exactly one insert win. Tests prove it by running 5 copies concurrently.
- *Backoff with jitter*: each retry waits a random time up to an exponentially growing cap, so
  many workers do not retry in sync. Only retry errors that can succeed later (429/5xx).
- *Race found by tests*: concurrent first messages tried to create the same business twice
  → fixed with `INSERT … ON CONFLICT DO NOTHING` and a partial unique index (one open
  conversation per customer). See decisions 0002–0005.

**Next**: Phase 2 — LLM client (Gemini + OpenAI), context from last N messages.

## Phase 2 — Conversations & LLM ✅ (2026-12-20)
**Done**
- `LLMClient` interface with Gemini (default) and OpenAI implementations over plain `httpx`
  (chat with function calling + embeddings), shared 429/5xx retry with backoff + jitter that
  honours Gemini's `retryDelay`. `OfflineLLM` when no key; `ScriptedLLM` for tests.
- `AgentResponder`: system prompt (business name, local time, language/dialect rule), last
  `HISTORY_MESSAGES` messages as context, tool-calling loop (tools arrive in Phases 3–4),
  token usage accumulated in `conversations.tokens_used`, `latency_ms` stored per reply
  (measured from webhook receipt, so queue time is included).
- `make check-config` now makes a real tiny Gemini call (listing models was not enough).

**Verify**
- `make up && make simulate MSG="السلام عليكم، ازيك؟" FROM=201000000002` → Egyptian-Arabic
  reply in ~1–1.7 s; then `make simulate MSG="What did I just say?" FROM=201000000002` → it
  remembers.
- `make test` (44 tests), `make lint`.

**Learning notes**
- *Interfaces for external services*: the worker only knows `LLMClient`. Gemini, OpenAI and
  the fakes are interchangeable, so tests are fast and offline, and switching provider is
  one env var.
- *Tool calling*: the model does not run code; it returns "call search_kb with {query}". We
  run it, send the JSON result back, and the model writes the final answer. The loop is
  capped (`AGENT_MAX_STEPS`) so a confused model cannot spin forever (or burn tokens).
- *Measure, don't assume*: the "default" model from docs was retired for new keys; a real
  call found it. See decision 0006.

**Next**: Phase 3 — knowledge base ingestion (PDF/DOCX/TXT/URL) → chunks → pgvector,
`search_kb` tool.

## Phase 3 — Knowledge base (RAG) ✅ (2026-12-20)
**Done**
- Tables `kb_documents`, `kb_chunks` (`vector(768)` + HNSW cosine index), `embedding_cache`.
- Loaders: PDF (pypdf), DOCX (python-docx, incl. tables), TXT/MD, HTML files, URLs
  (httpx + BeautifulSoup, scripts/nav/footer stripped). Arabic kept byte-for-byte.
- Heading/paragraph/sentence-aware chunker with overlap; ingest with embedding cache;
  re-ingesting a source replaces it.
- `search_kb` tool (top-k cosine search scoped to the business) registered in the agent; the
  system prompt tells the model to answer only from results.
- CLI: `make ingest SRC="data/knowledge.md https://…"`; fictional Arabic example KB in
  `data/knowledge.md` (also used by tests). Upload via the admin
  API comes in Phase 5.

**Verify** (live, real Gemini, 2026-12-20)
- `make ingest SRC="data/knowledge.md"` → 7 chunks.
- `make simulate MSG="بكم تنظيف الأسنان؟"` → "تنظيف الأسنان وإزالة الجير بـ 400 جنيه، ومدة
  الجلسة حوالي 45 دقيقة. تحب أحجز لك موعد؟" (~3.0 s end-to-end incl. 2 LLM calls + embedding).
- English question → English answer from the Arabic KB ("we work with Misr Insurance and
  Allianz…"). Unknown topic → offers a staff member (prompt tightened to not invent "we don't
  offer it").
- `make test` (53 tests), `make lint`.

**Learning notes**
- *RAG*: embed the documents once; at question time embed the question and fetch the nearest
  chunks (cosine distance, `<=>` in pgvector), then let the model answer from those chunks
  only. The model never "knows" prices; it reads them.
- *Indexing*: an HNSW index is a navigable graph of vectors; queries hop through it instead of
  comparing against every row (approximate, but recall is ~99% at these sizes).
- *Chunk boundaries matter*: big chunks mix topics and dilute similarity; a chunk without its
  heading loses context. Overlap keeps facts that straddle a boundary.
- *Caching saves quota*: identical text → identical vector, so a hash-keyed cache table
  turns repeated work into a primary-key lookup. See decision 0007.

**Next**: Phase 4 — services, slots, appointments without double booking, handoff to human.

## Phase 4 — Booking & handoff ✅ (2026-12-20)
**Done**
- Tables `services`, `appointments` with a Postgres **exclusion constraint** (no overlapping
  booked appointments per business) + CHECKs; migration 0004.
- Booking service: opening hours per weekday (business settings), 30-min grid, minimum
  notice, horizon, timezone-aware; book inside a SAVEPOINT and turn constraint violations into
  `SlotTaken`; cancel (own appointments only); max 3 upcoming per customer.
- Agent tools: `list_available_slots` (suggests the next open day when full/closed),
  `book_appointment`, `list_my_appointments`, `cancel_appointment`, `handoff_to_human`.
  Reschedule = book new + cancel old (in the prompt). Services list is in the system prompt.
- Handoff: conversation → `human`, owner notified on WhatsApp (`settings.owner_wa_id`), and
  the bot stays silent (no LLM call) while a human owns the chat.

**Verify** (live, real Gemini, 2026-12-20)
- "عايز احجز تنظيف أسنان يوم السبت الجاي" → lists Saturday slots; "الساعة 12 الظهر تمام" →
  "تم حجز تنظيف الأسنان … السبت 2026-12-26 الساعة 12:00"; "ممكن تقولي مواعيدي؟" → lists
  it; "عايز أكلم حد من العيادة" → handed off; next message → no reply. 1.5–2.3 s per reply.
- `make test` (64 tests incl. 5 concurrent bookings → exactly 1 succeeds), `make lint`.

**Learning notes**
- *Let the database enforce invariants*: application checks race; constraints do not. An
  exclusion constraint is a generalized UNIQUE: "no two rows where these operators all
  match" — here `business_id =` and time ranges overlap `&&`.
- *Savepoints*: a failed INSERT aborts the whole Postgres transaction. `begin_nested()` opens
  a SAVEPOINT so only the booking attempt is rolled back, not the conversation.
- *Deadlocks are normal under concurrency*: the concurrent-booking test failed 1 run in 4
  with `deadlock detected`. Postgres picks a victim; the code treats that as "slot taken".
- *Side effects after commit*: tools record events; network calls (owner notification) run
  after the transaction commits, so we never notify about something that got rolled back.
  See decisions 0008–0009.

**Next**: Phase 5 — JWT admin API + Jinja2/HTMX dashboard.

## Phase 5 — Admin ✅ (2026-12-20)
**Done**
- `admin_users` + `customers.simulated` (migration 0005). `make create-admin EMAIL=… PASSWORD=…`.
- JSON API under `/admin/api` (JWT bearer): login, conversations (filter by status),
  transcript, status (take over / return to bot / close), manual reply, appointments,
  KB list/upload (file or URL)/delete. All scoped to the admin's business.
- Dashboard at `/admin` (Jinja2 + vendored HTMX): login (HttpOnly SameSite cookie), inbox with
  live refresh and "needs a human" tab, transcript with latency/delivery per message, reply
  box, take over / return to bot / close, bookings, KB upload. Screenshots in
  `docs/screenshots/`.

**Verify**
- `make up && make create-admin EMAIL=you@example.com PASSWORD='your own long password'`, open
  http://localhost:8000/admin.
- `make test` (71 tests: auth, expired/forged tokens, tenant isolation, replies, simulator
  safety, KB upload, dashboard pages), `make lint`.

**Learning notes**
- *Authentication vs authorization*: the JWT proves *who* you are; filtering every query by
  the token's `business_id` decides *what* you may see. Tests check both.
- *Cookie flags are security features*: `HttpOnly` (XSS), `SameSite=Strict` (CSRF), `Secure`
  (HTTPS only). With them, a server-rendered app needs no CSRF tokens for same-site forms.
- *Server-rendered + HTMX*: the server returns HTML fragments; HTMX swaps them in. No JS build,
  no API/state duplication in a frontend framework. See decision 0010.

**Next**: Phase 6 — rate limiting, token caps, metrics, load test, deploy guide.

## Phase 6 — Hardening & proof ✅ (2026-12-21)
**Done**
- Per-customer rate limit (Redis fixed window, 10/min default; one polite warning then silent;
  fails open if Redis is down). Per-conversation LLM token cap → automatic handoff.
- Request-logging middleware (JSON line per request with `x-request-id`, duration, status);
  job logs carry `wa_message_id`.
- `GET /admin/api/metrics` (admin JWT): p50/p95/p99 reply latency, jobs/min, failed sends,
  conversations awaiting a human, total tokens, for 5 min / 1 h / 24 h — computed in SQL.
- `scripts/loadtest.py` + `make loadtest` (offline-LLM worker overlay
  `docker-compose.loadtest.yml`). Results in README and `docs/loadtest-*.json`.
- Production deploy: `docker-compose.prod.yml` (Caddy auto-HTTPS, no DB/Redis ports exposed,
  `APP_ENV=prod`, Redis AOF, log rotation), `deploy/Caddyfile`, guide in `docs/DEPLOY.md`.

**Verify**
- `make test` (77 tests), `make lint`, `make loadtest N=500 C=50`.
- Measured: 500 messages at concurrency 50 → 0 errors, webhook p50 170 ms / p95 780 ms,
  ~5,900 jobs/min end to end; at concurrency 10 webhook p50 13 ms / p95 32 ms.

**Note (workaround)**: rebuilding the Docker image kept timing out downloading packages
from PyPI inside `docker build` (3 attempts, network). The load test therefore ran the API and
worker from the local venv against the Docker Postgres/Redis (same code, same settings,
`LLM_PROVIDER=fake`). The image rebuild was retried in the background.

**Learning notes**
- *Fail open vs fail closed*: the rate limiter fails open (Redis down → still answer), the
  webhook signature check fails closed (no secret in prod → reject). Pick per risk.
- *Percentiles, not averages*: p95 tells you what the slowest 1-in-20 customer sees; the mean
  hides it. `percentile_cont` computes them in Postgres.
- *Queue wait is latency too*: when 500 messages arrive in 3 s, the webhook stays fast but
  replies wait their turn. Throughput (jobs/min) and latency (p95) are different questions;
  more worker processes raise the first and cut the second. See decisions 0011–0012.

**Next**: Phase 7 — connect a real WhatsApp number.

## Phase 7 — WhatsApp through WAHA ✅ (2026-12-21)
**Done**
- A normal WhatsApp number is linked with a QR code through a WAHA container: new webhook
  format and signature (HMAC-SHA512), new send client, `make whatsapp`.
- `make setup-business` loads `data/business.json` + `data/knowledge.md`; services removed from
  the file are deactivated, not deleted, because old bookings point to them.
- Removed: the previous WhatsApp API and its settings, demo mode, the public demo pages, the
  message simulator and the tunnel. WhatsApp is the only way to chat with the bot.
- `businesses.wa_phone_number_id` renamed to `wa_session` (migration 0006, data kept).
- Fixes from the previous version of this phase that stay: replies follow the language of the
  customer's *latest* message; the dashboard transcript stays at the newest message.

**Verify**
- `make test`, `make lint`; `make whatsapp`, scan the code, write to the number from another
  phone. Owner steps: `docs/MANUAL_STEPS.md`.

**Learning notes**
- *Retry only what is safe*: sending a message is not idempotent. "Connection refused" proves
  nothing was sent; a read timeout proves nothing, so retrying it can send twice.
- *Keep the integration at the edge*: only `app/whatsapp/`, the webhook and settings knew the old
  API, so the agent, booking and knowledge base did not change. See decision 0013.
- *Defence in depth*: the webhook is unreachable from outside **and** signed. One mistake in the
  proxy config does not open it.

**Next**: the owner links a spare number; later, a server for 24/7 (`docs/DEPLOY.md`).

## Phase 8 — Personal portfolio assistant ✅ (2026-12-21)
**Done**
- The bot presents my work instead of a clinic: `data/profile.json` + `data/knowledge.md`, first
  person, says it is an AI, `notify_owner` for offers.
- Chat gate: silent unless the keyword is used; stops on `stop`, on my own reply, or after 12 h.
- Ban protection: typing time, one message at a time, daily limits, pause after a restriction.
- Removed: booking, dashboard, admin login, metrics API, document upload, Caddy, and the
  multi-business tables (migration 0007). Seven dependencies fewer.

**Verify**
- `make test`, `make lint`, `make whatsapp`; send `portfolio` from another phone.

**Learning notes**
- *Drop data early*: the cheapest and most private way to handle a message you do not need is to
  never store it. That is why the gate sits in the webhook and not in the worker.
- *State with a TTL*: "is this chat open?" is a Redis key that expires by itself. No table, no
  cleanup job, and losing it only makes the bot silent.
- *Circuit breaker*: after a restriction, continuing to send makes things worse. One error opens the
  breaker for a day. See decision 0014.
- *Deleting code is a feature*: one user does not need multi-tenancy.

## Phase 8b — Reply to everyone, as me ✅ (2026-12-21)
**Done**
- The bot answers every private chat in the first person and does not introduce itself; it says
  it is an AI only when asked directly. Keywords are optional now (decision 0015).
- Personal questions get "I'll check and get back to you", never an invented answer.
- My own reply, or `stop`, mutes a chat for 12 hours; my own number is never answered.

**Verify**
- `make test`, `make lint`; write to the number from another phone: a greeting, "are you a bot?",
  a question about a project.

**Learning notes**
- *Product rules belong in code when they must hold*: who gets an answer is decided by the gate,
  not by the prompt. The prompt only decides how to answer.
- *Mute with a TTL*: a `muted:<id>` key that expires is a reversible, self-cleaning switch.

## Phase 9 — Free cloud hosting ✅ (2026-12-25)
**Done**
- `deploy/setup.sh`: one command turns a fresh Ubuntu server (free Google Cloud e2-micro) into a
  running bot: swap, Docker, secrets, start, nightly backup, QR login.
- `deploy/backup.sh` (database + WhatsApp login, 7 days) and a GitHub Actions deploy after CI.
- `docker-compose.prod.yml` tuned for 1 GB RAM (measured ~650 MB). Dev Postgres and Redis now
  restart by themselves too: after a reboot they stayed down and the bot stopped answering.
- `docs/DEPLOY.md` rewritten as a step-by-step guide. Decision 0016.

**Verify**
- Ran the production stack from a clean copy with dummy keys: all five services healthy, ~605 MB;
  `backup.sh` produced a valid dump (7 tables) and session archive.

**Learning notes**
- *Measure before choosing a server*: `docker stats` showed WAHA is most of the memory, so a
  1 GB machine is enough with swap.
- *Idempotent setup scripts*: every step checks first, so the same script installs and updates.
- *Restart policies everywhere*: one service without `restart:` took the whole bot down after a
  reboot, while the others kept restarting in a loop.
