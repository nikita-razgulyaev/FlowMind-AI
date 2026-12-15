#!/usr/bin/env python3
"""Standalone smoke checks for Stages 3–6 (no DB / FastAPI required)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    from app.services.expressions import apply_mapping, build_context, resolve_template
    from app.services.control_flow import evaluate_condition, normalize_loop_items
    from app.services.simple_mode import build_graph_from_simple_steps
    from app.services.validation import validate_workflow_graph
    from app.services.integration_runtime import run_action
    from app.services.marketplace_registry import list_packages
    from app.services.presence import heartbeat, leave
    from app.services.workflow_io import SCHEMA_VERSION, _strip_secrets

    ctx = build_context({"n1": {"json": {"id": 7}}}, trigger={"input": "world"})
    assert resolve_template("hi {input}", ctx) == "hi world"
    mapped = apply_mapping(
        [{"target": "x", "source": "{input}"}, {"target": "id", "source": "{n1.json.id}"}],
        ctx,
    )
    assert mapped["x"] == "world"
    assert str(mapped["id"]) == "7"

    assert normalize_loop_items({"items": "[10,20]"}, {}) == [10, 20]
    assert evaluate_condition("1 == 1", {}) is True

    g = build_graph_from_simple_steps(
        [
            {"kind": "trigger", "type": "manual"},
            {"kind": "action", "type": "print", "config": "{input}"},
        ]
    )
    assert validate_workflow_graph(g["nodes"], g["edges"]).get("valid")

    r = run_action("hello-world", "greet", {"name": "Smoke"})
    assert r.get("ok") and "Smoke" in str(r.get("message"))
    assert any(p.get("slug") == "hello-world" for p in list_packages())

    heartbeat(1, 1, name="t")
    leave(1, 1)
    stripped = _strip_secrets({"api_key": "SECRET", "url": "https://ok"})
    assert "SECRET" not in str(stripped.values())
    assert SCHEMA_VERSION

    print("smoke_stage3_6: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
