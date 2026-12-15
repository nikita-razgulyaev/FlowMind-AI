#!/usr/bin/env bash
# Проверка /api/metrics и webhook при деградации.
# ALERT_WEBHOOK_URL — Slack/Telegram bot/Discord incoming webhook
set -euo pipefail

BASE_URL="${PUBLIC_BASE_URL:-http://127.0.0.1:8000}"
METRICS_URL="${METRICS_URL:-$BASE_URL/api/metrics}"
TOKEN="${METRICS_TOKEN:-}"
QUEUE_WARN="${QUEUE_WARN:-50}"
WEBHOOK="${ALERT_WEBHOOK_URL:-}"

HDR=()
if [[ -n "$TOKEN" ]]; then
  HDR=(-H "Authorization: Bearer $TOKEN")
fi

JSON=$(curl -fsS "${HDR[@]}" "$METRICS_URL" || echo '{"status":"unreachable"}')
STATUS=$(echo "$JSON" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('status',''))" 2>/dev/null || echo error)
QUEUED=$(echo "$JSON" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('executions_queued',0))" 2>/dev/null || echo 0)

MSG=""
if [[ "$STATUS" != "ok" ]]; then
  MSG="FlowMind metrics status=$STATUS body=$JSON"
elif [[ "${QUEUED:-0}" -ge "$QUEUE_WARN" ]]; then
  MSG="FlowMind queue backlog executions_queued=$QUEUED (warn>=$QUEUE_WARN)"
fi

if [[ -n "$MSG" ]]; then
  echo "$MSG" >&2
  if [[ -n "$WEBHOOK" ]]; then
    curl -fsS -X POST -H 'Content-Type: application/json' \
      -d "$(python3 -c "import json,os; print(json.dumps({'text': os.environ['MSG']}))" MSG="$MSG")" \
      "$WEBHOOK" || true
  fi
  exit 2
fi
echo "metrics ok queued=$QUEUED"
