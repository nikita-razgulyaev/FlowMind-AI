"""Import / Export Workflow без секретов (Stage 4).

Формат переносимый: schema_version + nodes/edges + metadata.
connection_id в узлах заменяются на connection_ref (provider/name), секреты не экспортируются.
"""
from __future__ import annotations

from typing import Any, Optional

SCHEMA_VERSION = "1.0.0"

SECRET_CONFIG_KEYS = {
    "password", "secret", "token", "api_key", "apikey", "authorization",
    "access_token", "refresh_token", "private_key", "client_secret",
}


def export_workflow_document(
    *,
    name: str,
    description: str = "",
    nodes: list,
    edges: list,
    version_number: Optional[int] = None,
    plan_hash: Optional[str] = None,
    connections_index: Optional[dict] = None,
) -> dict:
    """
    connections_index: connection_id -> {provider, name, category} (без секретов)
    """
    safe_nodes = []
    for n in nodes or []:
        if not isinstance(n, dict):
            continue
        node = {k: v for k, v in n.items() if k != "config"}
        cfg = dict(n.get("config") or {})
        cfg = _strip_secrets(cfg)
        # заменяем connection_id на ref
        cid = cfg.pop("connection_id", None) or cfg.pop("connection", None)
        if cid is not None and connections_index and cid in connections_index:
            cfg["connection_ref"] = connections_index[cid]
        elif cid is not None:
            cfg["connection_ref"] = {"id": str(cid), "unresolved": True}
        node["config"] = cfg
        safe_nodes.append(node)

    return {
        "schema_version": SCHEMA_VERSION,
        "format": "flowmind.workflow",
        "name": name,
        "description": description or "",
        "version_number": version_number,
        "plan_hash": plan_hash,
        "nodes": safe_nodes,
        "edges": edges or [],
        "meta": {"exported_without_secrets": True},
    }


def import_workflow_document(doc: dict) -> tuple[list, list, dict]:
    """
    Возвращает (nodes, edges, meta).
    meta: schema_version, name, description, warnings
    """
    if not isinstance(doc, dict):
        raise ValueError("Document must be an object")
    schema = str(doc.get("schema_version") or "1.0.0")
    # major must be 1 for now
    major = schema.split(".")[0]
    if major != "1":
        raise ValueError(f"Unsupported schema_version major: {schema}")

    nodes = doc.get("nodes") or []
    edges = doc.get("edges") or []
    if not isinstance(nodes, list) or not isinstance(edges, list):
        raise ValueError("nodes and edges must be arrays")

    warnings = []
    cleaned = []
    for n in nodes:
        if not isinstance(n, dict) or not n.get("id"):
            warnings.append("skipped node without id")
            continue
        cfg = _strip_secrets(dict(n.get("config") or {}))
        # connection_ref остаётся — пользователь подключит вручную
        if cfg.get("connection_ref"):
            warnings.append(f"node {n['id']}: connection must be rebound after import")
        nn = dict(n)
        nn["config"] = cfg
        cleaned.append(nn)

    meta = {
        "schema_version": schema,
        "name": doc.get("name") or "Imported Workflow",
        "description": doc.get("description") or "",
        "warnings": warnings,
    }
    return cleaned, edges, meta


def _strip_secrets(cfg: dict) -> dict:
    out = {}
    for k, v in (cfg or {}).items():
        lk = str(k).lower()
        if any(s in lk for s in SECRET_CONFIG_KEYS):
            continue
        if isinstance(v, dict):
            out[k] = _strip_secrets(v)
        else:
            out[k] = v
    return out


# aliases
export_workflow_dict = export_workflow_document
