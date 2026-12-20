# 0003 — Idempotency: each WhatsApp message is processed at most once

## Context
Meta delivers webhooks *at least once*: the same message can arrive twice (retries, network
blips). Replying twice looks broken and doubles LLM cost.

## Decision
Three layers, cheapest first:
1. ARQ job id = WhatsApp message id (duplicate jobs are not enqueued while the first is known).
2. **The real guarantee:** `messages.wa_message_id` is `UNIQUE`. The worker stores the inbound
   message with `INSERT … ON CONFLICT (wa_message_id) DO NOTHING RETURNING id`. If nothing is
   returned, another worker already owns this message → stop. This is atomic in Postgres, so
   even two workers racing on the same message cannot both proceed (see
   `test_concurrent_duplicates_only_one_wins`).
3. The inbound row is committed *before* the LLM call, so a later duplicate is rejected even
   while the first is still being answered.

Other choices made here:
- ARQ `max_tries = 1`: a job that crashes is not re-run (at-most-once). The alternative,
  at-least-once with retries, needs an "answered" marker and makes duplicate replies possible.
  For a chat bot, one missing reply (the customer re-asks) is better than two replies.
- Messages from one conversation are answered one at a time using a transaction-scoped
  Postgres advisory lock keyed by conversation id (no extra table, released on commit).
- Only one open conversation per customer: a partial unique index
  `ON conversations(customer_id) WHERE status <> 'closed'`; the customer upsert row-locks the
  customer so concurrent first messages do not create two conversations.
- Signature: `X-Hub-Signature-256` HMAC of the raw body with the app secret, compared in
  constant time. Without a secret the webhook is open in `dev` only (warning logged) and
  refused in `prod`.
- Simulator: payloads with `entry.id == "SIMULATOR"` (still signed) are answered through a fake
  sender, so local testing never messages a real phone even when real tokens are configured.

## Trade-offs
- At-most-once can lose a reply if the worker dies mid-job; logs and the admin view show an
  inbound message without a reply.
- Holding a DB transaction during the LLM call keeps a connection busy for seconds; fine at
  small-business scale (pool of 10–20), revisit if traffic grows.
