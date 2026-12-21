# 0013 — Public WhatsApp demo mode

## Context
For the portfolio, anyone should be able to message a real WhatsApp number and try the bot.
A public number invites spam (cost) and people typing personal data (privacy), and the LLM is
on the Gemini free tier, where Google may use the data.

## Decision
`DEMO_MODE=true` turns on, in the worker pipeline:
- **Welcome message** on the first message of a conversation: says it is a demo of a
  fictional clinic, what to try, `/reset`, 24 h deletion, "no real personal data". Stored with
  `sender=system`, so it is shown in the dashboard but never sent to the LLM as history.
- **`/reset`** deletes the customer row; `ON DELETE CASCADE` removes conversations, messages
  and appointments. The confirmation is sent but not stored (nothing left to attach it to).
- **Per-number daily quota** (`DEMO_DAILY_MESSAGES_PER_NUMBER`, 40) and a **global daily token
  budget** (`DEMO_DAILY_TOKEN_CAP`, 400k), both Redis counters with 24 h windows. Over quota:
  one polite message, then silence (no LLM call).
- **Retention**: an ARQ cron job every 30 min deletes customers whose last activity is older
  than `DEMO_RETENTION_HOURS` (24).
- **`/demo/admin`**: an unauthenticated, read-only copy of the dashboard (no reply box, no
  status buttons, no KB page) with phone numbers masked to the last 3 digits. It returns 404
  unless demo mode is on.
- Locally: `make demo` (compose reads `DEMO_MODE` from the shell, so `.env` stays untouched).
- Welcome text wraps `/reset` in Unicode left-to-right isolates (U+2066…U+2069) so the slash
  stays in place inside Arabic (RTL) text; `is_reset` ignores those marks if the user copies them.
- Demo data: `make seed-demo` (fictional "عيادة الابتسامة": hours, 6 services, Arabic KB).

## Trade-offs
- Counters are per day window, not rolling 24 h: simpler, resets at UTC midnight.
- The read-only view shows message text publicly (that is the point of the demo); masking
  numbers and the welcome warning are the privacy guard, plus 24 h deletion.
