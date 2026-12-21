# Run it 24/7 on a server

A small Linux server (1–2 vCPU, 2 GB RAM) with Docker is enough. No domain and no open port are
needed: WAHA connects out to WhatsApp, and nothing is reachable from the internet.

```bash
git clone https://github.com/mohamed-yehia311/whatsapp-ai-agent.git && cd whatsapp-ai-agent
cp .env.example .env && chmod 600 .env && nano .env
```
Set `GEMINI_API_KEY`, `OWNER_PHONE`, and random values (`openssl rand -hex 32`) for
`WAHA_API_KEY`, `WAHA_HMAC_KEY` and `POSTGRES_PASSWORD`. Remove `DATABASE_URL` and `REDIS_URL`.

Link the number in one place only: run `make down` on your laptop first, then on the server:
```bash
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml exec api python -m scripts.whatsapp_login
```

- Logs: `docker compose -f docker-compose.prod.yml logs -f api worker`
- Update: `git pull`, then the `up -d --build` command again (migrations run by themselves).
- The `waha_sessions` volume holds the WhatsApp login: treat it like a password.
