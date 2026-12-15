# Патчи карты §1–§3 (фундамент / runtime / интеграции)

## §1 Фундамент

- **Гонка версий**: `SELECT … FOR UPDATE` на save/publish; клиент шлёт `expected_updated_at` → **409 version_conflict**
- **pytest**: markers `ai` / `integration`; default `-m "not ai and not integration"`
- **test_ai.py** вынесен в `backend/scripts/manual/probe_openai.py`
- **CI**: `.github/workflows/ci.yml` (Postgres service + pytest + smoke + frontend build)
- **Prod**: Postgres в `docker-compose.prod.yml` (как и было) + worker service

## §2 Runtime

- Hybrid worker: **heartbeat**, **recover stuck** running, **tick schedules**
- Таблицы: `workflow_schedules`, `worker_heartbeats`; `executions.worker_id` / `heartbeat_at` (миграция **0011**)
- API: `GET/POST/DELETE /api/schedules`
- Webhook: **идемпотентность** по `Idempotency-Key` / `X-Delivery-Id` / body.id / hash
- Compose prod: `HYBRID_WORKER_ENABLED=true`, сервис `worker`

## §3 Интеграции (клин МСП РФ)

Пакеты Marketplace (handlers.js, Node subprocess):

| slug | actions |
|------|---------|
| bitrix24 | crm_lead_add, crm_deal_list, raw |
| amocrm | create_lead, list_leads |
| vk-api | wall_post, messages_send |
| yandex-mail | send_smtp_info |
| hello-world | greet |

- **OpenAPI → HTTP nodes**: `POST /api/workflows/from-openapi`
- Универсальный HTTP-узел остаётся основным «хвостом»

## Как включить worker

```bash
# .env / compose
HYBRID_WORKER_ENABLED=true
python worker_main.py
```

## Клиент save

После GET workflow сохраняйте `updated_at` и при PUT передавайте `expected_updated_at`.

## Telegram process

| Режим | API | Отдельный процесс |
|-------|-----|-------------------|
| cloud + PUBLIC_BASE_URL | webhook | не нужен |
| local auto | polling в API | — |
| `TELEGRAM_WORKER_EXTERNAL=true` | poller **не** стартует | `python telegram_worker_main.py` |

## Tenant isolation tests

`tests/test_tenant_isolation_extended.py` — workflows, executions, connections, variables, schedules, replay, webhook token.

## §4 Security (partial)

- Cloud: Code node **off** unless `CODE_SANDBOX_ALLOW_IN_CLOUD=true`
- Validation error `code_disabled` on publish/validate
- Rate limit: **Redis** if `REDIS_URL`, else memory
- Encryption: `ENCRYPTION_KEY_PREVIOUS` for rotation (decrypt old → encrypt current)
- Metrics: `GET /api/metrics` (optional `METRICS_TOKEN`)
- Sentry: `SENTRY_DSN` (optional sentry-sdk)

## §5 Ops (minimal)

- `/api/health`, `/api/metrics` (queue depth, workers)

## 2FA (TOTP)

- Миграция `0012_user_totp`
- `POST /api/auth/2fa/setup` → secret + otpauth_url
- `POST /api/auth/2fa/confirm` `{ code }`
- `POST /api/auth/2fa/disable` `{ password, code }`
- Login: при включённой 2FA → `{ mfa_required, mfa_token }` → `POST /api/auth/login/mfa`

## Reencrypt

```bash
cd backend && PYTHONPATH=. python scripts/reencrypt_secrets.py --dry-run
PYTHONPATH=. python scripts/reencrypt_secrets.py
```
