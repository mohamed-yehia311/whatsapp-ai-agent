# Using the bot

## Start
1. `make whatsapp`. If the number is not linked yet, scan the QR code: **WhatsApp → Linked devices
   → Link a device**.
2. From another phone, send `portfolio` to your number. The bot introduces itself and answers.

## How it behaves on your number
| Situation | What the bot does |
|---|---|
| A normal message from anybody | Nothing. It is not stored and not sent to the AI |
| A message with `portfolio` or `بورتفوليو` | Starts answering in that chat |
| The person writes `stop` or `وقف` | Stops |
| **You** write in that chat | Stops, you take over |
| 12 hours without messages | Stops, the keyword is needed again |
| Somebody offers a job or wants to talk to you | Sends you a note on `OWNER_PHONE` |

## The link for recruiters
Put this in your resume, LinkedIn and GitHub (replace the number with the bot's number):
`https://wa.me/2010XXXXXXXX?text=Hi%20Mohamed%2C%20show%20me%20your%20portfolio`

## Change what it knows
Edit `data/profile.json` (main facts, keywords, introduction) and `data/knowledge.md` (projects,
skills), then run `make up`.

## Protect your number from a ban
The code already does its part (decision 0014). You should:
- Let people write first. Never use the bot for bulk messages, groups or advertising.
- Keep a real name and profile picture, and use WhatsApp normally on the phone.
- Do not link and unlink again and again, and do not run the bot in two places.
- If WhatsApp shows a warning: `make down`, wait some days, do not link again before that.
- Ask people to save your number: contacts are much less likely to report you.
- Best protection: move the bot to a separate SIM, so your personal number is never at risk.

## If something does not work
| Problem | What to do |
|---|---|
| No reply | Did the message contain the keyword? Then `make check-config` and `make logs` |
| `session status is SCAN_QR_CODE` | The phone was unlinked: `make whatsapp`, scan again |
| `paused after a WhatsApp restriction` in the logs | Leave it. It continues after 24 hours |
