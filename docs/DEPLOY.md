# Run it 24/7 in the cloud for free

The bot needs no domain, no open port and no public website: WAHA connects **out** to WhatsApp,
and the five containers talk to each other inside Docker. So one small Linux server is enough.

Measured with `docker-compose.prod.yml`: about **650 MB of RAM** for everything (WAHA ~460 MB,
api ~65 MB, worker ~60 MB, Postgres ~20 MB, Redis ~10 MB). That fits Google Cloud's free
**e2-micro** server (1 GB RAM) with a swap file, which `deploy/setup.sh` adds by itself.

| | Google Cloud e2-micro (recommended) | Oracle Cloud Always Free |
|---|---|---|
| Cost | Free, no end date | Free, no end date |
| Size | 2 shared vCPU, 1 GB RAM, 30 GB disk | Up to 2–4 ARM CPUs and 12–24 GB RAM |
| Risk | Tight memory (swap helps) | Idle servers can be taken back; free capacity often unavailable |
| Card | Needed for sign-up | Needed for sign-up |

## Before you start: avoid surprise costs
1. Sign up at <https://cloud.google.com/free>. A card is needed to verify you; the free tier is
   not charged.
2. **Billing → Budgets & alerts → Create budget**: amount **$1**, alerts at 50% and 100%.
   You get an email if anything ever costs money.
3. After 2–3 days, open **Billing → Reports** and check that the total is $0. Google's free tier
   page says the server's public IP address is free, but some users report about $3.65 a month
   for it. If you see that charge, you can keep it or move to Oracle (below).

## 1. Create the server (about 5 minutes)
**Compute Engine → VM instances → Create instance** (enable the Compute Engine API if asked):

| Setting | Value | Why |
|---|---|---|
| Name | `whatsapp-bot` | any name |
| Region | `us-central1`, `us-west1` or `us-east1` | only these are free |
| Machine type | **e2-micro** | the free one |
| Boot disk | **Ubuntu 24.04 LTS**, **Standard persistent disk**, 30 GB | "Balanced" disks are not free |
| Firewall | leave HTTP and HTTPS **unchecked** | nothing needs to be reachable |

Click **Create**. Everything else stays at the default.

## 2. Install the bot (one command)
First stop the bot on your laptop, so the number is linked in **one place only**:
```bash
make down
```
On your phone: **WhatsApp → Linked devices**, tap the old laptop entry → **Log out**.

Then, in the Google Cloud console, click **SSH** next to the server. In the window that opens:
```bash
curl -fsSL https://raw.githubusercontent.com/mohamed-yehia311/whatsapp-ai-agent/main/deploy/setup.sh | bash
```
The script asks for your Gemini API key (hidden while you type) and your phone number, and
creates every other secret by itself. It installs Docker and a swap file, starts the bot, and
schedules a nightly backup. If it says you were added to the docker group, close the SSH window,
open it again and run the same command once more.

At the end it shows a **QR code**: scan it with **WhatsApp → Linked devices → Link a device**.
It then prints two `OK` lines (WhatsApp connected, Gemini key working). Send a message to your
number from another phone to test.

## 3. Automatic deploys from GitHub (optional, recommended)
After this, every push to `main` that passes CI updates the server by itself
(`.github/workflows/deploy.yml`). Until the secrets exist, the workflow just skips.

On the server:
```bash
ssh-keygen -t ed25519 -f ~/.ssh/github_deploy -N "" -C "$USER"
cat ~/.ssh/github_deploy.pub    # public key: goes to Google Cloud
cat ~/.ssh/github_deploy        # private key: goes to GitHub, then delete it
```
1. Google Cloud: **VM instance → Edit → Security and access → SSH keys → Add item**, paste the
   public key, **Save**. (Google manages the server's SSH keys; a key added only to
   `~/.ssh/authorized_keys` can be removed by it.)
2. GitHub: **repo → Settings → Secrets and variables → Actions → New repository secret**:
   - `DEPLOY_HOST`: the server's **External IP** (VM instances list)
   - `DEPLOY_USER`: the output of `whoami` on the server
   - `DEPLOY_SSH_KEY`: the whole private key, including the `BEGIN` and `END` lines
3. Delete the private key from the server: `rm ~/.ssh/github_deploy`.
4. Test: **Actions → Deploy → Run workflow**.

The external IP changes only if you stop and start the server; then update `DEPLOY_HOST`.

## Keeping it working
- **Restarts by itself**: Docker starts at boot and every container has `restart: unless-stopped`.
  WAHA reconnects to WhatsApp without a new QR code.
- **Messages during downtime**: WAHA retries delivery for about two minutes. Messages older than one
  hour are not answered, so the bot never replies to a long-forgotten backlog.
- **Check it** (from the repo folder on the server, `cd ~/whatsapp-ai-agent`):

  | What | Command |
  |---|---|
  | Status | `docker compose -f docker-compose.prod.yml ps` |
  | Logs | `docker compose -f docker-compose.prod.yml logs -f --tail 100 api worker` |
  | WhatsApp + Gemini | `docker compose -f docker-compose.prod.yml exec api python -m scripts.check_config` |
  | Memory | `free -h` and `docker stats --no-stream` |
  | Update by hand | run `deploy/setup.sh` again (it pulls and rebuilds) |

- **Change what it knows**: edit `data/profile.json` / `data/knowledge.md`, push to `main`. The
  deploy rebuilds and the api reloads the knowledge on start.
- **A WhatsApp warning** (`paused after a WhatsApp restriction` in the logs): do nothing. The bot
  pauses itself for 24 hours. Do not re-link or restart in a loop.
- **Gemini free tier limits**: if the logs show many `429` errors, the daily free quota is used
  up; replies come back the next day.

## Backups
`deploy/backup.sh` runs every night at 03:30 and keeps 7 days in `~/backups` (private folder):
- `db-*.sql.gz`: the conversations
- `waha-*.tar.gz`: the WhatsApp login. **Treat it like a password.** Never upload it anywhere.

Restore the database:
```bash
gunzip -c ~/backups/db-YYYYMMDD-HHMMSS.sql.gz \
  | docker compose -f docker-compose.prod.yml exec -T postgres psql -U agent -d agent
```
Restore the WhatsApp login (avoids scanning again, for example on a new server):
```bash
docker compose -f docker-compose.prod.yml stop waha
docker run --rm -v whatsapp-ai-agent_waha_sessions:/data -v ~/backups:/b alpine \
  sh -c 'rm -rf /data/* && tar -xzf /b/waha-YYYYMMDD-HHMMSS.tar.gz -C /data'
docker compose -f docker-compose.prod.yml start waha
```

## Alternative: Oracle Cloud Always Free
More memory, but read the risks first. Oracle may take back an Always Free server that stays below
20% CPU, network and memory use for 7 days, and this bot is idle most of the time. Upgrading the
account to Pay As You Go (still free within the limits) is reported to avoid that. Use an
**Ubuntu** image; the same `setup.sh` command works. On an ARM (Ampere) server, check that the WAHA
image tag in `docker-compose.prod.yml` supports ARM in WAHA's documentation.
