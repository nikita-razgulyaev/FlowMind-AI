#!/usr/bin/env bash
# Ежедневный бэкап Postgres (карта §5).
# Пример cron: 0 3 * * * /opt/flowmind/deploy/scripts/backup_postgres.sh
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/var/backups/flowmind}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
SERVICE_DB="${SERVICE_DB:-db}"
DB_USER="${POSTGRES_USER:-flowmind}"
DB_NAME="${POSTGRES_DB:-flowmind}"

mkdir -p "$BACKUP_DIR"
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
OUT="$BACKUP_DIR/flowmind_${STAMP}.sql.gz"

if command -v docker >/dev/null 2>&1 && [[ -f "$COMPOSE_FILE" || -f "./$COMPOSE_FILE" ]]; then
  docker compose -f "${COMPOSE_FILE}" exec -T "$SERVICE_DB" \
    pg_dump -U "$DB_USER" "$DB_NAME" | gzip -c > "$OUT"
elif [[ -n "${DATABASE_URL:-}" ]]; then
  # postgresql://user:pass@host:5432/db
  pg_dump "$DATABASE_URL" | gzip -c > "$OUT"
else
  echo "Need docker compose or DATABASE_URL" >&2
  exit 1
fi

echo "Wrote $OUT ($(du -h "$OUT" | cut -f1))"
find "$BACKUP_DIR" -name 'flowmind_*.sql.gz' -mtime +"$RETENTION_DAYS" -delete
