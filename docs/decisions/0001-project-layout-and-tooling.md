# 0001 — Project layout and tooling

## Context
Portfolio backend that must be easy to run, test and read. The project brief fixes the stack
(FastAPI, SQLAlchemy 2 async, PostgreSQL + pgvector, Redis + ARQ, pytest, ruff, mypy).

## Decision
- One Python package `app/` split by concern: `api/` (HTTP), `db/` (models, session),
  `whatsapp/`, `llm/`, `rag/`, `booking/`, `agent/`, `worker/`, `admin/`.
  `scripts/` holds CLIs (WhatsApp login, business setup, load test).
- `pyproject.toml` is the single source for dependencies and tool config.
- Tests run against a **real PostgreSQL + pgvector** (`agent_test` database), migrated with
  Alembic once per test session and truncated after each test. External services (LLM,
  WhatsApp, Redis) are always fakes.
- Settings via `pydantic-settings`. Secrets are `SecretStr` so they never appear in `repr()`
  or logs. When `APP_ENV=test`, `.env` is **not** read, so tests can never use real keys.
- Host ports 5433 (postgres) and 6380 (redis) to avoid clashing with local services.

## Trade-offs
- Real Postgres in tests is slower than SQLite, but SQLite cannot test pgvector, exclusion
  constraints, or `ON CONFLICT`, which are exactly the parts most likely to break.
- Running migrations in tests (instead of `create_all`) costs ~1s and proves migrations work.
