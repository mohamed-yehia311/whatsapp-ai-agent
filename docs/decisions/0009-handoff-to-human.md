# 0009 — Handoff to a human

## Context
The bot must step aside when the customer asks for a person, complains, or the bot cannot
help, and must not talk over the staff member afterwards.

## Decision
- `handoff_to_human(reason)` sets `conversations.status = 'human'` and `handoff_reason`.
  The model still writes the final message of that turn ("a team member will reply soon").
- The pipeline checks the status *before* calling the LLM: while `human`, inbound messages
  are stored (visible to the owner in the dashboard) and nothing is sent — no LLM cost.
- Tools cannot do network I/O inside the DB transaction; they append *events* to the turn.
  After commit the pipeline runs them: a `handoff` event sends a WhatsApp notification to
  `businesses.settings.owner_wa_id` (if set) with the reason and a dashboard link.
- The owner returns the conversation to the bot from the dashboard (Phase 5).

## Trade-offs
- Status lives on the conversation, not the customer: a closed conversation starts fresh with
  the bot next time.
- Owner notification is best-effort (logged on failure); the dashboard is the source of truth.
