"""Marketplace registry v0: filesystem packages under packages/marketplace/.

Позже: DB + signed packages. Сейчас read-only discovery + validateManifest shape.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger("flowmind.marketplace")


def _marketplace_root() -> Path:
    # backend/app/services → backend → flowmind root
    here = Path(__file__).resolve()
    root = here.parents[3] / "packages" / "marketplace"
    if root.is_dir():
        return root
    # fallback: cwd
    alt = Path.cwd() / "packages" / "marketplace"
    return alt if alt.is_dir() else root


def _load_manifest(pkg_dir: Path) -> Optional[dict[str, Any]]:
    for name in ("manifest.json", "package.json"):
        path = pkg_dir / name
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            log.warning("bad manifest %s: %s", path, e)
            return None
        if name == "package.json":
            # optional flowmind section
            fm = data.get("flowmind") or {}
            if not fm and not data.get("slug"):
                continue
            data = {
                "slug": fm.get("slug") or data.get("name", pkg_dir.name),
                "name": fm.get("name") or data.get("displayName") or data.get("name"),
                "version": data.get("version", "0.0.0"),
                "sdkVersion": fm.get("sdkVersion") or "0.1",
                "auth": fm.get("auth") or [],
                "actions": fm.get("actions") or [],
                **{k: v for k, v in fm.items() if k not in ("slug", "name", "auth", "actions", "sdkVersion")},
            }
        if not data.get("slug"):
            data["slug"] = pkg_dir.name
        data["_path"] = str(pkg_dir)
        return data
    return None


def list_packages(include_examples: bool = True) -> list[dict[str, Any]]:
    root = _marketplace_root()
    if not root.is_dir():
        return []
    out = []
    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name.startswith(".") or child.name == "node_modules":
            continue
        if child.name in ("README.md",):
            continue
        man = _load_manifest(child)
        if man and man.get("example") and not include_examples:
            continue          # демонстрационные пакеты для разработчиков в каталог пользователей не попадают
        if man:
            # public view: strip path internals optional
            out.append(
                {
                    "slug": man.get("slug"),
                    "name": man.get("name") or man.get("slug"),
                    "version": man.get("version", "0.0.0"),
                    "sdkVersion": man.get("sdkVersion", "0.1"),
                    "auth": man.get("auth") or [],
                    "example": bool(man.get("example")),
                    "actions": [
                        {
                            "key": a.get("key"),
                            "name": a.get("name") or a.get("key"),
                            "description": a.get("description") or "",
                        }
                        for a in (man.get("actions") or [])
                        if isinstance(a, dict) and a.get("key")
                    ],
                }
            )
    return out


def get_package(slug: str) -> Optional[dict[str, Any]]:
    for p in list_packages():
        if p.get("slug") == slug:
            # reload full
            root = _marketplace_root()
            for child in root.iterdir() if root.is_dir() else []:
                if not child.is_dir():
                    continue
                man = _load_manifest(child)
                if man and man.get("slug") == slug:
                    return man
    return None


def validate_package_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Минимальная проверка manifest (как integration-sdk)."""
    errors = []
    warnings = []
    if not data.get("slug"):
        errors.append({"code": "missing_slug", "message": "slug required"})
    if not data.get("version"):
        warnings.append({"code": "missing_version", "message": "version recommended"})
    actions = data.get("actions") or []
    if not isinstance(actions, list) or not actions:
        warnings.append({"code": "no_actions", "message": "no actions declared"})
    else:
        keys = set()
        for a in actions:
            if not isinstance(a, dict) or not a.get("key"):
                errors.append({"code": "bad_action", "message": "action.key required"})
            elif a["key"] in keys:
                errors.append({"code": "duplicate_action", "message": f"duplicate {a['key']}"})
            else:
                keys.add(a["key"])
    return {"valid": not errors, "errors": errors, "warnings": warnings}
