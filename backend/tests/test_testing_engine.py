"""Unit tests for Testing Engine assertions and mocks."""
from app.services.testing_engine import evaluate_assertions, _match_mock, _get_path


def test_get_path():
    obj = {"a": {"b": [1, {"c": 42}]}}
    assert _get_path(obj, "a.b.1.c") == 42
    assert _get_path(obj, "missing") is None


def test_match_mock():
    mocks = [
        {"match": {"url_contains": "/orders", "method": "GET"}, "response": {"status": 200, "body": {"ok": 1}}},
        {"match": {"url_equals": "https://x.test/y"}, "response": {"status": 404}},
    ]
    m = _match_mock("https://api.example.com/orders/1", "GET", mocks)
    assert m is not None
    assert m["response"]["status"] == 200
    assert _match_mock("https://x.test/y", "POST", mocks) is not None
    assert _match_mock("https://no.match", "GET", mocks) is None


def test_evaluate_assertions_node_equals():
    context = {"http_1": {"status_code": 200, "json": {"id": 7}}}
    logs = [{"node_id": "http_1", "output": context["http_1"]}]
    assertions = [
        {"node_id": "http_1", "path": "json.id", "equals": 7},
        {"node_id": "http_1", "path": "status_code", "equals": 200},
        {"type": "status", "equals": "success"},
    ]
    results = evaluate_assertions(context, logs, assertions)
    assert all(r["passed"] for r in results)


def test_evaluate_assertions_fail():
    context = {"print_1": "hello"}
    logs = [{"node_id": "print_1", "output": "hello"}]
    assertions = [{"node_id": "print_1", "equals": "bye"}]
    results = evaluate_assertions(context, logs, assertions)
    assert results[0]["passed"] is False
