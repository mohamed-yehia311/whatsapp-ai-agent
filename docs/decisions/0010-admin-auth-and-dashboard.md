# 0010 — Admin auth (JWT) and a server-rendered dashboard

## Context
The owner needs to read conversations, take over, reply, see bookings and upload KB files.
One small team, mostly on a laptop or phone; this is a backend portfolio project.

## Decision
- `admin_users` (email, bcrypt hash, business_id). Each admin belongs to one business and
  every query is filtered by the `business_id` from the token (tested: another business's
  conversation returns 404, not 403, so ids are not confirmed to exist).
- Stateless **JWT (HS256)** with `sub`, `biz`, `exp` (12 h default, `JWT_TTL_MINUTES`).
  API clients send `Authorization: Bearer`; the dashboard stores the same JWT in a cookie
  that is `HttpOnly` (JavaScript cannot read it → XSS cannot steal it), `SameSite=Strict`
  (not sent on cross-site requests → CSRF protection without tokens), `Secure` in prod, and
  scoped to `/admin`.
- Login does the same bcrypt work for unknown emails, so response time does not reveal which
  emails exist.
- Dashboard: Jinja2 templates + HTMX (vendored `static/htmx.min.js`, no CDN). The inbox and
  transcript poll every 4–5 s with `hx-trigger="every 5s"` — simpler than WebSockets and
  fine for a handful of staff. Message bubbles use `dir="auto"`/`unicode-bidi: plaintext` so
  Arabic and English render correctly side by side.
- A staff reply is stored with `sender=human`, sent on WhatsApp, and flips the conversation to
  `human` so the bot does not talk over the staff member. Customers created by the simulator
  are flagged `simulated` and never receive real WhatsApp messages.
- KB upload (file or URL) through the same ingestion code as the CLI.

## Trade-offs
- JWTs cannot be revoked before expiry without a deny-list; short TTL + logout deleting the
  cookie is acceptable here. Rotating `JWT_SECRET` logs everyone out.
- Polling costs a request every few seconds per open tab; trivial at this scale.
- KB ingestion runs inside the admin request (embedding calls take seconds). Fine for an
  owner uploading a few files; a large PDF should become a background job.
