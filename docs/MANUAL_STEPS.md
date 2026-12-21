# Using the bot

## Start
1. `make whatsapp`. If the number is not linked yet, scan the QR code: **WhatsApp → Linked devices
   → Link a device**.
2. From another phone, write to your number. The bot answers as you.

## How it behaves on your number
| Situation | What the bot does |
|---|---|
| A message from anybody (not a group) | Answers as you, about your work |
| Someone asks "are you a bot?" | Says honestly that it is your AI assistant |
| A personal question (plans, money, family) | "I'll check and get back to you", nothing invented |
| The person writes `stop` or `وقف` | Silent in that chat for 12 hours |
| **You** write in that chat | Silent in that chat for 12 hours, you take over |
| Somebody offers a job, it is urgent, or they want the real you | Sends you a note on `OWNER_PHONE` |
| More than 20 new chats or 150 messages today | Silent until tomorrow |

Want it to answer only people who use a word (as before)? Put words in `keywords` in
`data/profile.json`, for example `["portfolio", "بورتفوليو"]`.

**Privacy**: every answered message goes to the Gemini free tier, and Google may use it to improve
its products. Friends and family write to this number too: tell them, or use keywords.

## The link for recruiters
Put this in your resume, LinkedIn and GitHub (replace the number with the bot's number):
`https://wa.me/2010XXXXXXXX?text=Hi%20Mohamed%2C%20show%20me%20your%20portfolio`

## Change what it knows
Edit `data/profile.json` (main facts, optional keywords and introduction) and `data/knowledge.md` (projects,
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
| No reply | Did you write in that chat in the last 12 hours? Group? Then `make check-config` and `make logs` |
| `session status is SCAN_QR_CODE` | The phone was unlinked: `make whatsapp`, scan again |
| `paused after a WhatsApp restriction` in the logs | Leave it. It continues after 24 hours |
