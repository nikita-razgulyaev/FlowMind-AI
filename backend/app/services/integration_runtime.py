"""Минимальный runtime для Integration SDK packages (Stage 4+).

Пакеты лежат в packages/integration-sdk и user-установленных путях.
На этом этапе: загрузка manifest + validateManifest через Node subprocess,
без выполнения чужого JS в API-процессе.
"""
from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger("flowmind.integration_runtime")

REPO_SDK = Path(__file__).resolve().parents[3] / "packages" / "integration-sdk"


def sdk_root() -> Path:
    return REPO_SDK


def list_local_examples() -> list[dict]:
    """Возвращает известные example integrations из SDK."""
    examples = REPO_SDK / "examples"
    if not examples.is_dir():
        return []
    out = []
    for p in examples.glob("*.js"):
        out.append({"file": p.name, "path": str(p), "slug": p.stem})
    return out


def validate_manifest_dict(manifest: dict) -> list[str]:
    """Чистая Python-валидация (зеркало SDK validateManifest)."""
    errors = []
    if not isinstance(manifest, dict):
        return ["manifest must be an object"]
    for key in ("slug", "name", "version", "sdkVersion"):
        if not manifest.get(key) or not isinstance(manifest.get(key), str):
            errors.append(f"manifest.{key} is required string")
    if not isinstance(manifest.get("auth"), list):
        errors.append("manifest.auth must be an array")
    if not isinstance(manifest.get("actions"), list):
        errors.append("manifest.actions must be an array")
    else:
        keys = set()
        for a in manifest["actions"]:
            if not isinstance(a, dict) or not a.get("key"):
                errors.append("action without key")
            elif a["key"] in keys:
                errors.append(f"duplicate action key: {a['key']}")
            else:
                keys.add(a["key"])
    return errors


def load_example_manifest(slug: str = "example-crm") -> Optional[dict]:
    """Читает manifest из example через Node (изолированно)."""
    example = REPO_SDK / "examples" / f"{slug}.js"
    if not example.is_file():
        # try stem match
        matches = list((REPO_SDK / "examples").glob(f"*{slug}*.js")) if (REPO_SDK / "examples").is_dir() else []
        if not matches:
            return None
        example = matches[0]
    script = f"""
const m = require({json.dumps(str(example))});
const manifest = m.manifest || (m.ExampleCrmIntegration && m.ExampleCrmIntegration.manifest);
process.stdout.write(JSON.stringify(manifest || null));
"""
    try:
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            timeout=10,
            cwd=str(REPO_SDK),
        )
        if not proc.stdout.strip():
            log.warning("empty manifest load: %s", proc.stderr[:300])
            return None
        return json.loads(proc.stdout)
    except Exception as exc:
        log.exception("load_example_manifest failed: %s", exc)
        return None


def resolve_package_dir(slug: str) -> Optional[Path]:
    """Ищет packages/marketplace/{slug} или packages/marketplace/*/manifest.slug."""
    from .marketplace_registry import _marketplace_root, _load_manifest
    root = _marketplace_root()
    if not root.is_dir():
        return None
    direct = root / slug
    if direct.is_dir() and _load_manifest(direct):
        return direct
    for child in root.iterdir():
        if not child.is_dir():
            continue
        man = _load_manifest(child)
        if man and man.get("slug") == slug:
            return child
    return None


def run_action(
    integration: str,
    action: str,
    input_data: Any = None,
    *,
    timeout_seconds: int = 15,
) -> dict[str, Any]:
    """Выполняет action пакета. Чужой JS — только в отдельном Node-процессе.

    Built-in:
      hello-world / greet → { message: "Hello, {name}" }

    Custom: packages/marketplace/<pkg>/handlers.js exports async function(action, input)
    """
    slug = (integration or "").strip()
    act = (action or "").strip()
    if not slug or not act:
        return {"ok": False, "error": "integration and action required"}

    # built-in demo package
    if slug in ("hello-world", "hello") and act == "greet":
        name = "world"
        if isinstance(input_data, dict):
            name = str(input_data.get("name") or input_data.get("input") or "world")
        elif input_data is not None:
            name = str(input_data)
        return {"ok": True, "message": f"Hello, {name}!", "integration": slug, "action": act}

    pkg_dir = resolve_package_dir(slug)
    if not pkg_dir:
        return {"ok": False, "error": f"package not found: {slug}"}

    handlers = pkg_dir / "handlers.js"
    if not handlers.is_file():
        # try index.js
        handlers = pkg_dir / "index.js" if (pkg_dir / "index.js").is_file() else None
        if handlers is None:
            handlers = pkg_dir / "src" / "index.js" if (pkg_dir / "src" / "index.js").is_file() else None
    if not handlers or not handlers.is_file():
        return {
            "ok": False,
            "error": f"no handlers.js for {slug}; built-in actions only or add handlers.js",
            "package_path": str(pkg_dir),
        }

    payload = json.dumps({"action": act, "input": input_data}, ensure_ascii=False)
    script = f"""
const path = {json.dumps(str(handlers))};
const mod = require(path);
const body = {payload};
async function main() {{
  let result;
  if (typeof mod.run === "function") {{
    result = await mod.run(body.action, body.input);
  }} else if (typeof mod[body.action] === "function") {{
    result = await mod[body.action](body.input);
  }} else if (mod.handlers && typeof mod.handlers[body.action] === "function") {{
    result = await mod.handlers[body.action](body.input);
  }} else {{
    throw new Error("action not found: " + body.action);
  }}
  process.stdout.write(JSON.stringify({{ ok: true, result }}));
}}
main().catch((e) => {{
  process.stdout.write(JSON.stringify({{ ok: false, error: String(e && e.message || e) }}));
  process.exitCode = 1;
}});
"""
    try:
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            timeout=max(1, int(timeout_seconds)),
            cwd=str(pkg_dir),
        )
        out = (proc.stdout or "").strip()
        if not out:
            return {"ok": False, "error": (proc.stderr or "empty handler output")[:500]}
        data = json.loads(out)
        if not isinstance(data, dict):
            return {"ok": True, "result": data, "integration": slug, "action": act}
        data.setdefault("integration", slug)
        data.setdefault("action", act)
        return data
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "integration action timeout"}
    except Exception as exc:
        log.exception("run_action failed")
        return {"ok": False, "error": str(exc)[:500]}
