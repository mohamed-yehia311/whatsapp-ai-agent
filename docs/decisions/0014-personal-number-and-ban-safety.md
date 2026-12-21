# 0014 — A bot on a personal number: silence by default, and limits against bans

> The "who gets an answer" part is replaced by [0015](0015-answer-everyone-as-me.md); the
> sending limits still apply.

## Context
The bot runs on a personal WhatsApp number to present my work. Friends and family write to the
same number, and WAHA is unofficial, so WhatsApp can restrict or ban the number.

## Decision
**Who gets an answer** (`app/whatsapp/gate.py`)
- A chat opens only when a message contains a keyword (`data/profile.json`). It closes when the
  sender writes `stop` / `وقف`, when I answer in that chat myself (WAHA's `message.any` event with
  `source: app`), or after 12 hours without messages.
- The gate runs in the webhook, before the queue. Other messages are never stored, queued, logged
  or sent to the LLM. The state is a Redis key with a TTL, so expiry needs no cleanup job.
- WhatsApp may use a phone number or a hidden id for one person. All known ids are linked, so
  closing by one closes the chat.
- Every new chat starts with a fixed text that says it is an AI. It is code, not a prompt rule, so
  the model cannot forget it.

**How it writes** (`app/whatsapp/client.py`, `guard.py`)
- It only answers; it never starts a chat. The one exception is a note to my own number.
- Read receipt, then "typing" for a time that depends on the length, one message at a time.
- At most 150 messages and 20 new chats per day.
- Errors 463 and 475 are WhatsApp's warnings before a ban. The first one pauses the bot for 24
  hours. It does not restart or link again, because that makes things worse.

## Trade-offs
- These steps lower the risk of a ban; they cannot remove it. A separate number removes the risk
  for the personal one, and the official API removes it completely.
- People must know the keyword. A `wa.me` link with prepared text solves that.
- Replies take a few seconds longer because of the typing time.
- If Redis loses its data, open chats need the keyword again: it fails towards silence.
