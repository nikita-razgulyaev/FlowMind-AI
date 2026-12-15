# FlowMind AI — Changelog Stages 3–6 (skeleton)

Сводка изменений относительно Stage 1–2 (hierarchy, WorkflowVersion, NodeExecution/Attempt, outbox, publish/resume, Idempotency-Key).

## Stage 3 — Control flow & data

- **Expressions / mapping**: `resolve_template`, `apply_mapping`, `safe_eval`
- **Nodes**: Condition, Router, Loop/Iterator, Merge, Wait, Subworkflow
- **Variables**: Org → Workspace → Project (`/api/variables`, `/variables/mine`)
- **Validation**: Errors / Warnings / Recommendations; publish gated
- **Replay API**: `POST /executions/{id}/replay`
- **Simple Mode**: compile steps ↔ same `nodes/edges` (wizard + JSON)
- **Wait scheduler**: short sleep vs `waiting` + `resume_at`

## Stage 4 — Developer / IO

- **Code node**: sandbox Node subprocess (not in API event loop)
- **Import/export**: без секретов, `schema_version`
- **Audit** trail hooks (publish, replay, …)
- **Integration SDK** minimum + **Testing Engine** (mocks/assertions)
- **DLQ / compensation** plan API

## Stage 5 — UX around core (product polish)

- MappingEditor + suggestions + **schema path chips** from last outputs
- Retry policy + compensation config on nodes
- Versions panel (publish / restore draft)
- Test cases form UI, Vars panel, Simple wizard
- Replay / Resume / Compensate in execution log
- Backend+local validation on «Проверить»

## Stage 6 — Hybrid & Marketplace (skeleton)

- **Hybrid Worker**: outbox `execution.queued`, claim, `FOR UPDATE SKIP LOCKED` (PG), lease TTL
- `HYBRID_WORKER_ENABLED` — API queues instead of in-process task
- **Marketplace v0**: filesystem packages, `/api/marketplace/*`
- **Integration** node + `run_action` (built-in hello-world, optional handlers.js)
- **Presence** MVP: heartbeat viewers (in-memory)

## Not done (later)

- Full CRDT/OT collab editing
- Redis-backed presence & worker leases
- Signed marketplace registry + install pipeline
- Full drag-drop Mapping designer with formal JSON Schema editor
- K8s operator / autoscaling workers

## Key invariant

**Одна модель Workflow** (nodes/edges JSONB / WorkflowVersion) для Visual, Simple и Developer modes.

## Smoke

```bash
cd backend && PYTHONPATH=. python3 scripts/smoke_stage3_6.py
```

