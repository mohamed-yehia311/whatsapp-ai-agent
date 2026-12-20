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

