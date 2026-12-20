# 0004 — Schema

## Context
SPEC data model: businesses, customers, conversations, messages, KB, services, appointments.
Multi-business from the start (each WhatsApp number belongs to one business).

## Decision
- Integer primary keys, `timestamptz` everywhere (`server_default now()`), naming convention
  for constraints so Alembic migrations are deterministic.
- `businesses.wa_phone_number_id UNIQUE` maps an incoming webhook (`metadata.phone_number_id`)
  to a business. Unknown number → oldest business (single-tenant dev setups just work).
- `customers (business_id, wa_id) UNIQUE` — a phone number is a different customer per business.
- `conversations.status` ∈ {bot, human, closed} via CHECK constraint (cheaper to evolve than a
  Postgres ENUM). `tokens_used` supports the per-conversation LLM cap.
- `messages`: `direction` (in/out) + `sender` (customer/bot/human/system) so the transcript can
  show who wrote each line; `latency_ms` on bot replies; `delivery_status`
  (pending/sent/failed/simulated/logged).
- Indexes follow queries: `(conversation_id, created_at)` for history,
  `(business_id, last_message_at)` for the admin list.
- `settings JSONB` on businesses for rarely-queried config (opening hours, owner number).

## Trade-offs
- JSONB settings are flexible but not validated by the DB; they are validated in code.
- CHECK constraints instead of ENUM types: adding a value is one migration either way, but
  CHECK avoids `ALTER TYPE` limitations inside transactions.
