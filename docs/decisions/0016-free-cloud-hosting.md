# 0016 — Free hosting on a Google Cloud e2-micro

## Context
The bot must run 24/7 without my laptop, for free. It needs five long-running containers and a
persistent WhatsApp login, but no public URL: WAHA connects out to WhatsApp.

## Decision
- One Google Cloud **e2-micro** (free tier: 1 GB RAM, 30 GB standard disk, US regions).
- `docker-compose.prod.yml` tuned for it: one uvicorn worker, small Postgres buffers, Redis
  capped at 64 MB with `noeviction` (the job queue must never lose data). Measured: ~650 MB.
- `deploy/setup.sh` turns a fresh Ubuntu server into a running bot with one command: swap, Docker,
  code, generated secrets (never printed), start, nightly backup, QR login. Idempotent, so it is
  also the manual update command.
- `deploy/backup.sh`: nightly `pg_dump` + WhatsApp session archive, 7 days kept, private folder.
- `.github/workflows/deploy.yml`: after CI passes on `main`, SSH to the server, pull, rebuild.
  It skips quietly until the deploy secrets exist, so forks and CI never fail because of it.

## Trade-offs
- 1 GB is tight. Swap keeps it alive under peaks; a build is slower than on a bigger machine.
- Building on the server avoids a container registry, at the cost of a few minutes per deploy.
- Rejected: GitHub (no long-running processes), Render/Railway/Koyeb free plans (sleep, no
  persistent volume for the WhatsApp login), Oracle Always Free as default (idle servers can be
  reclaimed, and this bot is idle most of the time).
- The public IPv4 address may cost ~$3.65/month despite the free tier; a $1 budget alert catches it.
