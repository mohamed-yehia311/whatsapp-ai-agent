# Progress log

Each phase entry: what was done, how to verify, what's next, and the backend
concepts behind it (learning notes). Newest at the bottom.

## Config issues
- **`GEMINI_MODEL` default `gemini-2.5-flash` → HTTP 404** "This model models/gemini-2.5-flash
  is no longer available to new users" (found 2026-12-20, Phase 2). The model is still listed
  by the API, so only a real call shows it. *Fixed in code*: default is now
  `gemini-3.5-flash-lite` (+ `gemini-embedding-2`). Your `.env` does not set `GEMINI_MODEL`,
  so nothing to do. If you ever set it, use a model that `make check-config` reports as OK.
- **WhatsApp number is Meta's *Test Number*** (credentials valid, checked with
  `make check-config`). A test number can only message up to 5 pre-registered recipient
  phones: add your phone in Meta → WhatsApp → API Setup (see `docs/MANUAL_STEPS.md` §1.6).
  If your access token is the temporary one from API Setup it expires after 24 h; see §2 for
  a permanent token.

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
- CLI: `make ingest SRC="data/demo/clinic_kb.md https://…"`; fictional Arabic demo KB in
  `data/demo/clinic_kb.md` (used by tests and later by `make seed-demo`). Upload via the admin
  API comes in Phase 5.

**Verify** (live, real Gemini, 2026-12-20)
- `make ingest SRC="data/demo/clinic_kb.md"` → 7 chunks.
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
- `make up && make create-admin EMAIL=owner@demo.local PASSWORD='local-dev-password-1'`, open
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
- Demo video: only the owner can record it → `docs/MANUAL_STEPS.md` (Phase 7 adds the script).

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

**Next**: Phase 7 — demo business seed, demo mode, read-only demo dashboard, tunnel, QR.

## Phase 7 — WhatsApp demo ✅ (2026-12-21)
**Done**
- `make seed-demo`: fictional dental clinic "عيادة الابتسامة" (hours, 6 services with prices,
  Arabic KB in `data/demo/clinic_kb.md`), idempotent; binds the clinic to the configured
  WhatsApp number. Optional `DEMO_OWNER_WA_ID` receives handoff alerts.
- Demo mode (`DEMO_MODE=true`, or `make demo` locally): short Arabic welcome on the first
  message (stored as `system`, never sent to the LLM), `/reset` (deletes the number's data
  via `ON DELETE CASCADE`), per-number daily message quota, global daily token budget,
  24 h retention cron in the worker.
- `/demo/admin`: read-only dashboard (no reply/status/KB actions, phone numbers masked);
  404 when demo mode is off.
- Tunnel: `make tunnel` (ngrok; cloudflared alternative printed) + `docs/MANUAL_STEPS.md` §1.
  `make qr NUMBER=…` writes the `wa.me` link + QR code. Deploy: `docs/DEPLOY.md` (Phase 6).
- README rewritten (problem, architecture diagram, quick start, measured numbers, deploy)
  with a demo GIF recorded from the running stack (`docs/screenshots/demo.gif`).
- Fixes found while recording the demo: replies follow the language of the customer's
  *latest* message (an English handoff request used to get an Arabic reply); `/reset` shows
  correctly inside Arabic text (Unicode isolates); the dashboard transcript stays scrolled to
  the newest message while it auto-refreshes.
- The phone + dashboard video, a real number and the VPS are owner-only:
  `docs/MANUAL_STEPS.md` §3–6 (with a shot list for the video).

**Verify**
- `make test`, `make lint`.
- `make demo`, then `make simulate MSG="السلام عليكم"` (welcome + reply), `MSG="/reset"`, and
  open http://localhost:8000/demo/admin.

**Learning notes**
- *Abuse limits for a public endpoint*: a per-user quota stops one person from spamming; a
  global budget caps the total bill even if many people come at once. Both are cheap Redis
  counters with a TTL. See decision 0013.
- *Data minimisation*: the demo keeps data for 24 h and lets users delete it themselves; the
  safest personal data is the data you do not keep.
- *Bidirectional text*: Arabic is right-to-left; neutral characters like `/` take the direction
  of their neighbours, so `/reset` can render as `reset/`. Unicode isolates fix the display
  without changing what the user types.

**Next**: owner steps in `docs/MANUAL_STEPS.md` (connect the webhook with ngrok, real number,
deploy, video). Optional later: n8n integration via outbound event webhooks.
