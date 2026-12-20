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
