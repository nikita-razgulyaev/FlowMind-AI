# Hybrid Worker (Stage 6 skeleton)

## Режимы

| `HYBRID_WORKER_ENABLED` | Поведение API |
|-------------------------|---------------|
| `false` (default) | `start_in_background` → asyncio task в API-процессе |
| `true` | outbox `execution.queued` → отдельный worker |

## Запуск worker

```bash
cd backend
# та же DATABASE_URL / .env, что у API
python worker_main.py
# или
python -m app.services.hybrid_worker
```

Опционально:

```bash
export HYBRID_WORKER_ID=worker-a
export HYBRID_WORKER_POLL_SECONDS=2
export HYBRID_WORKER_BATCH_SIZE=10
```

## Поток

1. API создаёт `Execution` (status pending/queued)
2. `enqueue_execution_job` → `outbox_events` (`execution.queued`, pending)
3. Worker claim → `processing`
4. `execute_execution` (тот же runner, что API)
5. outbox → `published` / `failed`

## Ограничения MVP

- Нет жёсткой блокировки строк (SKIP LOCKED) — возможны редкие double-claim
- Нет отдельной queue-таблицы leases
- Нет горизонтального autoscaling по метрикам

Следующий шаг: PostgreSQL `FOR UPDATE SKIP LOCKED` + lease TTL.
