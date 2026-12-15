# FlowMind Marketplace v0 (skeleton)

Цель: публиковать **Integration packages** (manifest + actions) без секретов в графе.

## Package layout

```
my-integration/
  package.json          # name, version, flowmind.sdkVersion
  manifest.json         # slug, auth[], actions[]
  src/index.js          # action handlers (Node)
  README.md
```

## Manifest (минимум)

```json
{
  "slug": "example-crm",
  "name": "Example CRM",
  "version": "0.1.0",
  "sdkVersion": "0.1",
  "auth": [{ "type": "api_key", "fields": ["api_key"] }],
  "actions": [
    { "key": "get_contact", "name": "Get contact", "input": {}, "output": {} }
  ]
}
```

Валидация: `packages/integration-sdk` (`validateManifest`).

## Signing (позже)

- checksum + detached signature в `package.sig`
- registry API: `POST /api/marketplace/packages` (не реализовано в v0)

## Runtime

Worker резолвит action по `node.config.integration = "slug:action"`.
Скелет загрузчика: `app/services/integration_runtime.py`.
