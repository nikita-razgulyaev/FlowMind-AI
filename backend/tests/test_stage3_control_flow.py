"""Stage 3: expressions, validation, loop/merge, simple_mode graph."""
import asyncio

from app.services.expressions import (
    apply_mapping,
    build_context,
    evaluate_expression,
    render_template,
)
from app.services.validation import validate_workflow_graph
from app.services.control_flow import normalize_loop_items, route_switch, merge_results
from app.services.simple_mode import build_graph_from_simple_steps, simple_http_flow
from app.worker import WorkflowEngine


def test_render_and_expression():
    ctx = build_context({"a": {"x": 2}}, trigger={"input": "hello"}, variables={"token": "t1"})
    assert render_template("Hi {input} / {a.x}", ctx) == "Hi hello / 2"
    assert evaluate_expression("len(input) > 3", ctx) is True
    assert evaluate_expression("a['x'] + 1", {"a": {"x": 2}}) == 3
    mapped = apply_mapping({"name": "{input}", "n": "{a.x}"}, ctx)
    assert mapped["name"] == "hello"
    assert mapped["n"] == "2"


def test_validation_errors_and_warnings():
    bad = validate_workflow_graph(
        [{"id": "n1", "type": "http", "config": {}}],
        [],
    )
    assert bad["valid"] is False
    assert any(e["code"] == "no_trigger" for e in bad["errors"])

    good = validate_workflow_graph(
        [
            {"id": "t", "type": "manual", "config": {}},
            {"id": "c", "type": "condition", "config": {"expression": "True"}},
            {"id": "y", "type": "print", "config": {"value": "ok"}},
        ],
        [
            {"id": "e1", "from_node": "t", "to_node": "c"},
            {"id": "e2", "from_node": "c", "to_node": "y", "condition": "true"},
        ],
    )
    assert good["valid"] is True

    cycle = validate_workflow_graph(
        [
            {"id": "t", "type": "manual", "config": {}},
            {"id": "a", "type": "print", "config": {}},
            {"id": "b", "type": "print", "config": {}},
        ],
        [
            {"from_node": "t", "to_node": "a"},
            {"from_node": "a", "to_node": "b"},
            {"from_node": "b", "to_node": "a"},
        ],
    )
    assert any(e["code"] == "unsupported_cycle" for e in cycle["errors"])


def test_loop_and_merge_in_engine():
    wf = {
        "nodes": [
            {"id": "t", "type": "manual", "config": {}},
            {
                "id": "lp",
                "type": "loop",
                "config": {"items": ["a", "b"], "body_node_ids": ["p"]},
            },
            {"id": "p", "type": "print", "config": {"value": "item={item}"}},
            {"id": "m", "type": "merge", "config": {"branch_node_ids": "lp", "policy": "all"}},
        ],
        "edges": [
            {"from_node": "t", "to_node": "lp"},
            {"from_node": "lp", "to_node": "m"},
        ],
    }
    engine = WorkflowEngine(wf, 1)
    asyncio.run(engine.execute({"input": "x"}))
    assert "lp" in engine.context
    assert engine.context["lp"]["count"] == 2
    assert "m" in engine.context


def test_simple_mode_builds_same_graph_shape():
    g = simple_http_flow(url="https://example.com/api", method="GET")
    assert any(n["type"] == "manual" for n in g["nodes"])
    assert any(n["type"] == "http" for n in g["nodes"])
    assert len(g["edges"]) >= 1
    report = validate_workflow_graph(g["nodes"], g["edges"])
    assert report["valid"] is True

    g2 = build_graph_from_simple_steps([
        {"kind": "trigger", "type": "webhook", "config": {}},
        {"kind": "action", "type": "print", "config": {"value": "{input}"}},
    ])
    assert len(g2["nodes"]) == 2


def test_route_switch_and_merge_helpers():
    assert route_switch("Sales", "support, sales") == "sales"
    assert route_switch("other", ["a", "b"], default="default") == "default"
    assert merge_results({"a": 1, "b": 2}, "array")["result"] == [1, 2]
    items = normalize_loop_items({"count": 3}, {})
    assert items == [0, 1, 2]
