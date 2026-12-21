# 0004 — Database schema

## Context
The bot serves one person. It needs contacts, conversations, messages and a searchable
knowledge base.

## Decision
- `customers.wa_id UNIQUE`: phone digits, or `<id>@lid` when WhatsApp hides the number.
- `conversations`: status `bot | closed`. A partial unique index allows only one open conversation
  per contact, also when two messages arrive at the same time. Each use of the keyword starts a
  new conversation, so old context does not leak into it.
- `messages.wa_message_id UNIQUE` is the idempotency key (decision 0003). `latency_ms` and
  `delivery_status` (pending/sent/failed/simulated/logged) are stored per reply.
- `kb_documents`, `kb_chunks` (with an HNSW vector index) and `embedding_cache` (decision 0007).
- Facts about the person live in `data/profile.json`, not in the database: they change with the
  code and are easy to review.

The first version was multi-tenant with booking and admin tables. Migration 0007 removed them:
columns that always hold the same value only add joins and mistakes.

## Trade-offs
- Serving a second person needs a second deployment.
