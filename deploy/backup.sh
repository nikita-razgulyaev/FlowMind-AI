#!/bin/sh
# Ежедневная копия PostgreSQL: pg_dump в /backups, старые файлы удаляются через BACKUP_KEEP_DAYS дней.
# Переменные PGHOST, PGUSER, PGPASSWORD, PGDATABASE задаёт docker-compose.
set -eu
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
INTERVAL="${BACKUP_INTERVAL_SECONDS:-86400}"
mkdir -p /backups
while true; do
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  tmp="/backups/.flowmind-$stamp.dump.part"
  if pg_dump --format=custom --no-owner --file="$tmp"; then
    mv "$tmp" "/backups/flowmind-$stamp.dump"        # файл появляется целиком или не появляется вовсе
    echo "backup ok: flowmind-$stamp.dump"
    find /backups -name 'flowmind-*.dump' -mtime "+$KEEP_DAYS" -delete
  else
    rm -f "$tmp"
    echo "backup FAILED at $stamp" >&2
  fi
  sleep "$INTERVAL"
done
