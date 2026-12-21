# Deploying to a VPS (Docker Compose + Caddy + HTTPS)

Target: one small VPS (1–2 vCPU, 2 GB RAM is plenty), Ubuntu 24.04, a domain name.
Everything runs in Docker; Caddy gets and renews the TLS certificate automatically.

## 1. Server preparation (once)
```bash
# as root on the VPS
adduser deploy && usermod -aG sudo deploy
curl -fsSL https://get.docker.com | sh && usermod -aG docker deploy
ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443/tcp && ufw enable
```
Point a DNS **A record** (e.g. `bot.example.com`) to the VPS IP and wait until
`dig +short bot.example.com` returns it (Caddy needs this to get a certificate).

## 2. Code and configuration
```bash
# as deploy
git clone https://github.com/mohamed-yehia311/whatsapp-ai-agent.git && cd whatsapp-ai-agent
cp .env.example .env && nano .env
```
In `.env` set at least:
- `DOMAIN=bot.example.com`
- `POSTGRES_PASSWORD=` a long random string (`openssl rand -hex 24`)
- `JWT_SECRET=` (`openssl rand -base64 48`)
- `GEMINI_API_KEY`
- `WAHA_API_KEY=` and `WAHA_HMAC_KEY=` (`openssl rand -hex 32` for each)
- remove the `DATABASE_URL` / `REDIS_URL` lines (the prod compose file sets them)

`APP_ENV=prod` is forced by the compose file: the webhook then refuses unsigned requests and
the admin cookie is `Secure`.

## 3. Start
```bash
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps        # all healthy
curl https://bot.example.com/health                  # {"status":"ok",...}
docker compose -f docker-compose.prod.yml exec api python -m scripts.check_config
```
Business data and a dashboard login:
```bash
docker compose -f docker-compose.prod.yml exec api python -m scripts.setup_business
docker compose -f docker-compose.prod.yml exec api python -m scripts.create_admin \
  --email you@example.com --password 'a long password'
```

## 4. Link WhatsApp
```bash
docker compose -f docker-compose.prod.yml exec api python -m scripts.whatsapp_login
```
Scan the QR code with the bot's phone (**Linked devices → Link a device**). Link the number in
one place only: stop the bot on your laptop first (`make down`). WAHA and `/webhook` are not
reachable from the internet.

## 5. Operations
- The `waha_sessions` volume holds the WhatsApp login: treat it like a password.
- Logs: `docker compose -f docker-compose.prod.yml logs -f api worker` (JSON lines).
- Metrics: `GET /admin/api/metrics` with an admin token (p50/p95 latency, jobs/min).
- Update: `git pull && docker compose -f docker-compose.prod.yml up -d --build`
  (migrations run on api start).
- Backup (daily cron):
  `docker compose -f docker-compose.prod.yml exec -T postgres pg_dump -U agent agent | gzip > ~/backup-$(date +%F).sql.gz`
- Restore: `gunzip -c backup.sql.gz | docker compose -f docker-compose.prod.yml exec -T postgres psql -U agent agent`
