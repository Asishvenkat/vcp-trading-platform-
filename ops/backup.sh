#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
: "${BACKUP_DIR:?Choose a protected path outside the checkout}"
mkdir -p "$BACKUP_DIR"
tmp=$(mktemp "$BACKUP_DIR/.pivot-XXXXXXXX")
docker compose exec -T db pg_dump -U pivot --exclude-table-data=public.login_session -Fc pivot > "$tmp"
docker compose exec -T db pg_restore --list < "$tmp" >/dev/null
mv "$tmp" "$BACKUP_DIR/pivot-$(date -u +%Y%m%dT%H%M%SZ).dump"
