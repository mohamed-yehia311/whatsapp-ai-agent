# Connect your WhatsApp number (only you can do these steps)

## 1. Get a number for the bot
Use a **spare SIM or eSIM**, not your personal number: WAHA is not an official WhatsApp product,
and WhatsApp may ban a number that uses it. Internet (VoIP) numbers usually cannot be registered.

1. Put the SIM in a phone and install **WhatsApp Business** (or WhatsApp).
2. Register the number and set the profile name and picture.

Keep that phone: WhatsApp unlinks the bot if the phone stays offline for about 14 days.

## 2. Link it to the bot
1. In the project folder run `make whatsapp`. The first run creates `WAHA_API_KEY` and
   `WAHA_HMAC_KEY` in your `.env`, starts everything and prints a QR code.
2. On the bot's phone: **WhatsApp → Linked devices → Link a device**, scan the newest QR code.
3. The terminal prints `Connected as +20…`.
4. Send a message to that number **from another phone**. The bot answers.

You scan once. After a restart (`make up`, a reboot) it reconnects by itself. `make down` stops
the bot; `make whatsapp` starts it again without a new code.

## 3. Make it your business
1. Edit `data/business.json` (name, opening hours, services and prices) and `data/knowledge.md`
   (address, FAQ, policies). The files in the repo describe an example dental clinic.
2. Run `make setup-business`. Run it again after every change.
3. Optional: put your own number in `.env` as `OWNER_WHATSAPP_NUMBER=2010…`, then run
   `make up && make setup-business`. The bot messages you when a customer asks for a person.

## 4. Dashboard
`make create-admin EMAIL=you@example.com PASSWORD='your own long password'`, then open
http://localhost:8000/admin. Reply to customers there: if you reply from the phone, the bot does
not know and keeps answering.

## If something does not work
| Problem | What to do |
|---|---|
| No reply | `make check-config`, then `make logs` |
| The QR code expired | Scan the newest one in the terminal, or run `make whatsapp` again |
| `session status is SCAN_QR_CODE` | The phone was unlinked: run `make whatsapp` and scan again |
| The bot stays silent for one customer | That chat was handed to a person: dashboard → **Return to bot** |
| WhatsApp shows a warning or restriction | Stop the bot (`make down`) and wait. Do not link again and again |

To lower the ban risk: let customers write first, never send bulk messages, and use the number
normally for a few days before linking it.

## Keep it online
The bot answers only while the computer runs. For 24/7, use a server: `docs/DEPLOY.md`.
