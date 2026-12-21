# 0013 — Connect to WhatsApp through WAHA

## Context
The bot must work with an ordinary WhatsApp number, without a business account review, a public
webhook URL or a list of allowed recipients.

## Decision
Run [WAHA](https://waha.devlike.pro) (self-hosted HTTP API for WhatsApp, GOWS engine) as one more
container. It acts as a *linked device* of the phone, posts incoming messages to `/webhook` and
sends replies through `POST /api/sendText`.
- **Private network only.** WAHA publishes no port and Caddy answers 404 for `/webhook`, so
  neither side can be reached from the internet. Both directions still authenticate: an API key
  to WAHA, HMAC-SHA512 of the raw body to us.
- **Customer id = chat id.** WhatsApp often hides the phone number and sends `<id>@lid`. That id
  is stored as is and replies go back to it; the dashboard shows "hidden number".
- **What is ignored:** groups, statuses, channels, our own messages, and messages older than one
  hour (after a disconnect WhatsApp delivers the backlog; answering yesterday's question is odd).
- **Careful retries.** Only failures where nothing was sent are retried (connection refused, 429,
  502, 503, 504). After a read timeout or a 500 the message may already be out, so it is marked
  `failed`: a missing reply is better than a double one, and repeats look like spam.
- The image version is pinned; the login lives in the `waha_sessions` volume.

## Trade-offs
- **Unofficial:** it is against WhatsApp's terms and the number can be banned. Use a spare SIM.
  A business that depends on its number should use an official API; only `app/whatsapp/` would
  change.
- The phone must come online at least every two weeks, or WhatsApp unlinks the device.
- The sessions volume is a secret: whoever has it can read and send as that number.
- A customer who appears first with a phone number and later as `@lid` becomes two customers.
