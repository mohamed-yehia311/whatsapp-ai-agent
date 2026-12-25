#!/usr/bin/env bash
# Back up the database and the WhatsApp login, keep the last 7 days.
# Run from the repo folder; setup.sh schedules it every night.
# The WhatsApp login archive is as sensitive as a password: the folder is private (chmod 700).
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
BACKUP_DIR="${BACKUP_DIR:-$HOME/backups}"
KEEP_DAYS="${KEEP_DAYS:-7}"
stamp=$(date +%Y%m%d-%H%M%S)
project=$(docker compose -f "$COMPOSE_FILE" config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])')

umask 077
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

docker compose -f "$COMPOSE_FILE" exec -T postgres pg_dump -U agent -d agent --no-owner \
  | gzip > "$BACKUP_DIR/db-$stamp.sql.gz"

volume="${project}_waha_sessions"
if docker volume inspect "$volume" >/dev/null 2>&1; then
  docker run --rm -v "$volume":/data:ro alpine tar -czf - -C /data . > "$BACKUP_DIR/waha-$stamp.tar.gz"
fi

find "$BACKUP_DIR" -name 'db-*.sql.gz' -mtime +"$KEEP_DAYS" -delete
find "$BACKUP_DIR" -name 'waha-*.tar.gz' -mtime +"$KEEP_DAYS" -delete
echo "$(date -Is) backup ok: $(du -sh "$BACKUP_DIR" | cut -f1) in $BACKUP_DIR"
