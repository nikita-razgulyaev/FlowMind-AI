# FlowMind API — Stages 3–4

Краткая справка по эндпоинтам ядра (поверх базовых workflows/executions).

## Validation & publish

| Method | Path | Notes |
|--------|------|--------|
| POST | `/api/workflows/{id}/validate` | Errors / Warnings / Recommendations |
| POST | `/api/workflows/{id}/publish` | Блокируется при validation errors |
| GET | `/api/workflows/{id}/versions` | Список версий + `schema_version` |

## Replay / Wait / Compensation / DLQ

| Method | Path | Notes |
|--------|------|--------|
| POST | `/api/executions/{id}/replay` | Новый execution + seed upstream |
| POST | `/api/executions/{id}/resume` | Waiting → running |
| POST | `/api/executions/{id}/compensate` | Plan из `config.compensation` |
| GET | `/api/dlq` | Dead-letter entries (outbox) |

Wait node: `seconds ≤ 30` — inline sleep; иначе status `waiting` и auto-resume по `resume_at` (scheduler ~1 min).

## Variables

| Method | Path | Notes |
|--------|------|--------|
| GET | `/api/variables/mine` | Личная org/ws/project |
| POST | `/api/variables/mine` | Upsert `{ key, value, scope }` |
| GET | `/api/variables?organization_id=` | Scoped list |
| POST | `/api/variables` | Upsert with org/ws/project ids |
| DELETE | `/api/variables/{id}?organization_id=` | |

В runtime: `context.vars` / `{var_key}` (секреты не в context).

## Testing Engine

| Method | Path | Notes |
|--------|------|--------|
| GET | `/api/workflows/{id}/test-cases` | |
| POST | `/api/workflows/{id}/test-cases` | `trigger_data`, `mocks`, `assertions` |
| PUT | `/api/workflows/{id}/test-cases/{case_id}` | |
| DELETE | `/api/workflows/{id}/test-cases/{case_id}` | |
| POST | `/api/workflows/{id}/test-cases/{case_id}/run` | Dry-run + HTTP mocks |
| POST | `/api/workflows/{id}/test-cases/run-all` | |

Mock: `{ match: { url_contains, method }, response: { status, body } }`  
Assert: `{ type: "status", equals: "success" }` или `{ type: "node", node_id, path, equals }`.

## Simple Mode

| Method | Path | Notes |
|--------|------|--------|
| POST | `/api/simple/compile` | steps → nodes/edges; `save: true` → draft |
| POST | `/api/simple/from-graph` | graph → steps (best-effort) |
| GET | `/api/workflows/{id}/simple` | |

Один канонический граф — без отдельной runtime-модели.

## Import / Export / Code

| Method | Path | Notes |
|--------|------|--------|
| GET | `/api/workflows/{id}/export` | JSON без секретов + `schema_version` |
| POST | `/api/workflows/import` | |
| POST | `/api/workflows/test-node` | В т.ч. `code`, `loop`, `wait` |

Code node исполняется в **отдельном Node-процессе** (не в API event loop).

## Migrations

- `0009` — `variables`
- `0010` — `workflow_test_cases`

## Versions

| Method | Path | Notes |
|--------|------|--------|
| GET | `/api/workflows/{id}/versions` | list |
| GET | `/api/workflows/{id}/versions/{vid}` | detail nodes/edges |
| POST | `/api/workflows/{id}/versions/{vid}/restore` | copy → new draft |
| POST | `/api/workflows/{id}/publish` | draft → published (validation gate) |

Node `config.retry_policy`: `{ max_attempts, backoff_seconds, retry_on[] }`.


## Marketplace v0

| Method | Path | Notes |
|--------|------|--------|
| GET | `/api/marketplace/packages` | filesystem catalog |
| GET | `/api/marketplace/packages/{slug}` | |
| POST | `/api/marketplace/validate` | `{ manifest }` |

## Hybrid Worker lease

- Claim: PostgreSQL `FOR UPDATE SKIP LOCKED`
- `payload.lease_until` (~120s); stale `processing` → `pending`
