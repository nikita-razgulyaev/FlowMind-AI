"""Import OpenAPI 3.x → список HTTP-шагов (тот же graph model).

Не полноценный codegen: method + url + headers placeholders.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import urljoin


def openapi_to_http_nodes(
    spec: dict[str, Any],
    *,
    base_url: str | None = None,
    limit: int = 40,
) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise ValueError("spec must be object")
    servers = spec.get("servers") or []
    root = base_url or (servers[0].get("url") if servers else "")
    paths = spec.get("paths") or {}
    nodes = []
    edges = []
    prev = None
    n = 0
    for path, item in paths.items():
        if not isinstance(item, dict):
            continue
        for method, op in item.items():
            if method.startswith("x-") or method in ("parameters", "summary", "description"):
                continue
            method_u = method.upper()
            if method_u not in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"):
                continue
            n += 1
            if n > limit:
                break
            op_id = (op or {}).get("operationId") or f"{method}_{path}".replace("/", "_").replace("{", "").replace("}", "")
            node_id = f"http_{n}_{op_id}"[:80]
            url = urljoin(root.rstrip("/") + "/", path.lstrip("/")) if root else path
            nodes.append(
                {
                    "id": node_id,
                    "type": "http",
                    "config": {
                        "method": method_u,
                        "url": url,
                        "headers": "",
                        "body": "",
                        "step_name": (op or {}).get("summary") or op_id,
                    },
                    "position": {"x": 120 + (n % 5) * 220, "y": 80 + (n // 5) * 120},
                }
            )
            if prev:
                edges.append(
                    {
                        "id": f"e_{prev}_{node_id}",
                        "from_node": prev,
                        "to_node": node_id,
                        "type": "next",
                    }
                )
            prev = node_id
        if n > limit:
            break
    return {
        "nodes": nodes,
        "edges": edges,
        "count": len(nodes),
        "base_url": root,
    }
