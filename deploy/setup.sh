#!/usr/bin/env bash
# One-time setup of a fresh Ubuntu/Debian server (for example a free Google Cloud e2-micro).
# Safe to run again: every step checks first. See docs/DEPLOY.md.
#
#   curl -fsSL https://raw.githubusercontent.com/mohamed-yehia311/whatsapp-ai-agent/main/deploy/setup.sh | bash
#
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/mohamed-yehia311/whatsapp-ai-agent.git}"
APP_DIR="${APP_DIR:-$HOME/whatsapp-ai-agent}"
COMPOSE=(docker compose -f docker-compose.prod.yml)

say() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
need_sudo() { if [ "$(id -u)" -eq 0 ]; then "$@"; else sudo "$@"; fi; }

# 1. Swap: a 1 GB server needs it for the Docker build and for peaks.
mem_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
if [ "$mem_mb" -lt 2048 ] && ! swapon --show | grep -q /swapfile; then
  say "Adding a 2 GB swap file (RAM is ${mem_mb} MB)"
  need_sudo fallocate -l 2G /swapfile
  need_sudo chmod 600 /swapfile
  need_sudo mkswap /swapfile >/dev/null
  need_sudo swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | need_sudo tee -a /etc/fstab >/dev/null
  echo 'vm.swappiness=10' | need_sudo tee /etc/sysctl.d/99-swappiness.conf >/dev/null
  need_sudo sysctl -q -p /etc/sysctl.d/99-swappiness.conf
fi

# 2. Docker, started at boot, usable without sudo.
if ! command -v docker >/dev/null; then
  say "Installing Docker"
  curl -fsSL https://get.docker.com | need_sudo sh
fi
need_sudo systemctl enable --now docker >/dev/null
if ! docker info >/dev/null 2>&1; then
  need_sudo usermod -aG docker "$USER"
  say "Added $USER to the docker group. Log out, log in again, and run this script once more."
  exit 0
fi

# 3. The code.
command -v git >/dev/null || { need_sudo apt-get update -qq && need_sudo apt-get install -y -qq git; }
if [ -d "$APP_DIR/.git" ]; then
  say "Updating the code"
  git -C "$APP_DIR" pull --ff-only
else
  say "Downloading the code"
  git clone --depth 1 "$REPO_URL" "$APP_DIR"
fi
cd "$APP_DIR"

# 4. Settings. Secrets are typed or generated here and never printed.
if [ ! -f .env ]; then
  say "Creating .env"
  umask 077
  read -r -s -p "Gemini API key (from Google AI Studio, hidden): " gemini_key </dev/tty; echo
  read -r -p "Your phone number for notes, digits only (e.g. 2010...): " owner_phone </dev/tty
  {
    echo "APP_ENV=prod"
    echo "LOG_LEVEL=INFO"
    echo "LOG_JSON=true"
    echo "LLM_PROVIDER=gemini"
    echo "GEMINI_API_KEY=${gemini_key}"
    echo "OWNER_PHONE=${owner_phone//[^0-9]/}"
    echo "WAHA_API_KEY=$(openssl rand -hex 32)"
    echo "WAHA_HMAC_KEY=$(openssl rand -hex 32)"
    echo "POSTGRES_PASSWORD=$(openssl rand -hex 24)"
  } > .env
  unset gemini_key
  chmod 600 .env
fi

# 5. Start (or update) everything. Migrations and the knowledge load run on api start.
say "Building and starting (the first build takes a few minutes)"
"${COMPOSE[@]}" up -d --build --wait --wait-timeout 600 api worker postgres redis
"${COMPOSE[@]}" up -d waha

# 6. Nightly backup at 03:30.
if ! crontab -l 2>/dev/null | grep -q deploy/backup.sh; then
  say "Scheduling a nightly backup"
  (crontab -l 2>/dev/null; echo "30 3 * * * cd $APP_DIR && ./deploy/backup.sh >> $HOME/backup.log 2>&1") | crontab -
fi

# 7. Link WhatsApp if needed (shows a QR code; already linked = returns at once).
say "Linking WhatsApp (scan the QR with: WhatsApp > Linked devices > Link a device)"
"${COMPOSE[@]}" exec -T api python -m scripts.whatsapp_login
"${COMPOSE[@]}" exec -T api python -m scripts.check_config || true
say "Done. Logs: cd $APP_DIR && docker compose -f docker-compose.prod.yml logs -f api worker"
