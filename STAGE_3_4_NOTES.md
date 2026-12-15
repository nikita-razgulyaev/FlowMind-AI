# FlowMind Stages 3–4 (implementation notes)

## Stage 3
- Expressions / mapping (`app/services/expressions.py`)
- Condition / Router / Loop / Merge handlers
- Subworkflow + Replay API
- Validation Errors/Warnings/Recommendations
- Variables Org/Workspace/Project
- Wait node: inline ≤30s, else Waiting + auto-resume (`wait_scheduler`)
- Testing Engine: `workflow_test_cases`, mocks, assertions, API under `/api/workflows/{id}/test-cases`
- Compensation plan for failed executions (`POST /api/executions/{id}/compensate`)
- DLQ list (`GET /api/dlq`)

## Stage 4
- Code node JS/TS sandbox (subprocess Node, not in API process)
- Integration SDK minimum (`packages/integration-sdk`)
- Import/export without secrets + `schema_version`
- Audit on publish/import/export
- Minimal Developer Mode UI (code config, export/import, schema badge, test cases panel)

## Migrations
- `0009_stage3_variables_control_flow.py` — variables
- `0010_stage3_testing_engine.py` — workflow_test_cases

## Not in this slice (later stages)
- Full Mapping Editor drag-and-drop
- Marketplace / signed packages
- Hybrid K8s workers
- Real-time collab editor
- Full Simple Mode UX

## Continued (2026-12-05)

### Mapping
- Generic `input_mapping` / `output_mapping` in `_execute_node`
- UI `MappingEditor` (rows target←source|expr) on HTTP and Code nodes

### Simple Mode
- API: `POST /api/simple/compile`, `POST /api/simple/from-graph`, `GET /api/workflows/{id}/simple`
- `graph_to_simple_steps` + `validate_simple_steps`
- UI panel **Simple** in editor (JSON steps → same graph)


## Continued (2026-12-05 evening)

- Simple Mode **Wizard** UI (tabs Wizard/JSON, add/reorder steps)
- MappingEditor **suggestions** from graph node ids
- Subworkflow in palette + config (workflow_id, input_mapping)
- Chat log: **Replay** / **Resume** buttons
- API client: replayExecution, resumeExecution, compensateExecution


## Continued (vars + loop)

- API `GET/POST /api/variables/mine` for personal hierarchy
- UI **Vars** panel in editor (CRUD non-secret vars)
- Loop: `{item}`/`{index}` in body context; checkbox multi-select body nodes
- Mapping suggestions include `{vars}`, `{item}`, `{index}`

