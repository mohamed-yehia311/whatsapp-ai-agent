# Manual steps (only the owner can do these)

Everything else is automated. Steps are in the order you will need them.

## 1. Connect the WhatsApp webhook from your laptop (ngrok)

Prerequisites: `.env` has `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`,
`WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN` (any random string you choose), and the stack
runs: `make up`. Check credentials with `make check-config`.

1. Install ngrok (https://ngrok.com/download), create a free account, then:
   `ngrok config add-authtoken <your-ngrok-token>`
2. Start the tunnel: `make tunnel` (= `ngrok http 8000`). Copy the `https://….ngrok-free.app`
   URL it prints.
3. Open https://developers.facebook.com/apps → your app → **WhatsApp → Configuration**.
4. Under **Webhook** click **Edit**:
   - Callback URL: `https://<your-ngrok-host>/webhook`
   - Verify token: exactly the value of `WHATSAPP_VERIFY_TOKEN` in your `.env`
   - Click **Verify and save**. (Meta calls `GET /webhook`; the API answers the challenge.)
5. In the same page, **Webhook fields** → **Manage** → subscribe to **messages**.
6. **WhatsApp → API Setup**: with the Meta *test number* you can only message up to 5
   recipient numbers. Add your personal phone under **To** → **Manage phone number list** and
   confirm the code you receive.
7. From that phone, send a WhatsApp message to the test number. Watch `make logs`; the reply
   should arrive on your phone.
8. The ngrok URL changes every time you restart ngrok (free plan): repeat step 4 each time,
   or use a reserved ngrok domain / Cloudflare tunnel.

Troubleshooting
- Verify fails → the verify token in Meta and `.env` differ, or the tunnel is not running.
- Messages arrive (logs show `POST /webhook 200`) but no reply on the phone → run
  `make check-config`; a 401 means the access token expired (temporary tokens last 24 h,
  see step 2).
- `401 invalid signature` in logs → `WHATSAPP_APP_SECRET` is not the app secret of *this* app
  (App settings → Basic → App secret).

## 2. Get a permanent WhatsApp access token
Temporary tokens from "API Setup" expire after 24 hours.
1. https://business.facebook.com → Business settings → Users → **System users** → Add
   (role Admin).
2. **Add assets** → your app → full control.
3. **Generate new token** → select the app → permissions `whatsapp_business_messaging` and
   `whatsapp_business_management` → expiration "Never".
4. Put it in `.env` as `WHATSAPP_ACCESS_TOKEN`, then `make down && make up`.

## 3. Use a real phone number (instead of Meta's test number)
The test number only talks to 5 pre-registered phones. For a public demo:
1. Meta app → WhatsApp → API Setup → **Add phone number**: a number that is *not* already
   on the WhatsApp app (a new SIM, or a landline that can receive a voice-call code).
2. Fill the business profile (display name must follow Meta's naming rules; approval can
   take hours/days), verify the number with the code.
3. Put the new **Phone number ID** in `.env` (`WHATSAPP_PHONE_NUMBER_ID`), then
   `make down && make up && make seed-demo` (re-binds the demo clinic to the new number).
4. Meta Business verification may be needed to go beyond the starter messaging limits.

## 4. Deploy to a VPS
Follow `docs/DEPLOY.md` (buy a VPS + domain, DNS A record, `.env`, one compose command).
Then point the Meta webhook to `https://<your-domain>/webhook` (same as §1 step 4) and set
`DEMO_MODE=true` for the public demo.
To see demo mode locally before deploying: `make demo`, then open
http://localhost:8000/demo/admin and send messages with `make simulate`.

## 5. README link + QR code
`make qr NUMBER=<number in international format, digits only>` prints the `wa.me` link and
writes `docs/whatsapp-qr.png`. Add both to the README "Try it" section.

## 6. Record the 60–90 s demo video
Setup: phone with WhatsApp on the left (screen mirroring, e.g. `scrcpy` for Android or
QuickTime for iPhone), browser with `/admin` (logged in) on the right, `make seed-demo` done,
`DEMO_OWNER_WA_ID` set if you want the handoff alert on a second phone.

Script (send these from the phone):
1. "السلام عليكم، بكم تنظيف الأسنان؟" → answer from the KB (400 جنيه, 45 min).
2. "عايز احجز يوم السبت الجاي الساعة 12" → slots / confirmation; show the booking in
   **Bookings** on the dashboard.
3. "عندي شكوى، عايز أكلم حد" → bot hands off; inbox shows "human" with the reason.
4. On the dashboard: open the conversation, type a reply ("أهلاً، معاك د. منى…") → it
   arrives on the phone. Click **Return to bot**.
Record with OBS (or the OS recorder), cut to ≤ 90 s, upload (YouTube unlisted / GitHub
release), and link it at the top of the README.

## 7. Optional
- Rotate `JWT_SECRET` and the WhatsApp token if they were ever shared.
- `make create-admin EMAIL=… PASSWORD=…` on the server for your dashboard login.
