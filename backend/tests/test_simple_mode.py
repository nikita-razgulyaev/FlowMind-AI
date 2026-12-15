"""Simple Mode compile / reverse without DB."""
from app.services.simple_mode import (
    build_graph_from_simple_steps,
    graph_to_simple_steps,
    simple_http_flow,
    validate_simple_steps,
)


def test_simple_http_flow_structure():
    g = simple_http_flow(url="https://example.com/api", method="GET")
    assert len(g["nodes"]) >= 2
    assert any(n["type"] == "manual" for n in g["nodes"])
    assert any(n["type"] == "http" for n in g["nodes"])
    assert len(g["edges"]) >= 1


def test_condition_branches():
    steps = [
        {"kind": "trigger", "type": "manual", "config": {}},
        {
            "kind": "condition",
            "expression": "True",
            "then": [{"kind": "action", "type": "print", "config": {"value": "yes"}}],
            "else": [{"kind": "action", "type": "print", "config": {"value": "no"}}],
        },
    ]
    g = build_graph_from_simple_steps(steps)
    types = [n["type"] for n in g["nodes"]]
    assert "condition" in types
    assert types.count("print") == 2


def test_roundtrip_linear():
    steps = [
        {"kind": "trigger", "type": "webhook", "config": {}},
        {"kind": "action", "type": "set", "config": {"values": "a=1"}},
        {"kind": "action", "type": "print", "config": {"value": "{set_1}"}},
    ]
    g = build_graph_from_simple_steps(steps)
    back = graph_to_simple_steps(g["nodes"], g["edges"])
    assert back[0]["kind"] == "trigger"
    assert any(s.get("type") == "print" for s in back)


def test_validate_empty():
    assert validate_simple_steps([]) == ["steps empty"]
