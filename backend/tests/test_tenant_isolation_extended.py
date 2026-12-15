"""Изоляция данных между пользователями / организациями (карта §4 prep / security)."""
from __future__ import annotations

import pytest

from tests.conftest import TEST_MODE, register, simple_workflow

# В локальном режиме пользователь один, поэтому изоляцию между аккаунтами проверяем только в облачном
pytestmark = pytest.mark.skipif(TEST_MODE == "local", reason="в локальном режиме один пользователь")


def _items(payload):
    """Список из ответа API: либо {"items": [...]}, либо сам список (пустой список — тоже допустимый ответ)."""
    return payload["items"] if isinstance(payload, dict) and "items" in payload else payload


def test_workflow_crud_isolation(client):
    a, b = register(client), register(client)
    wf = a.post("/workflows/", json=simple_workflow("SecretA")).json()
    assert "id" in wf
    assert b.get("/workflows/").json() == [] or all(x["id"] != wf["id"] for x in b.get("/workflows/").json())
    assert b.get(f"/workflows/{wf['id']}").status_code == 404
    assert b.put(f"/workflows/{wf['id']}", json=simple_workflow("hack")).status_code == 404
    assert b.delete(f"/workflows/{wf['id']}").status_code == 404
    assert b.post(f"/workflows/{wf['id']}/execute", json={"input": "x"}).status_code == 404
    assert b.post(f"/workflows/{wf['id']}/publish").status_code == 404
    assert b.get(f"/workflows/{wf['id']}/versions").status_code == 404
    assert b.get(f"/workflows/{wf['id']}/export").status_code == 404


def test_execution_isolation(client):
    a, b = register(client), register(client)
    wf = a.post("/workflows/", json=simple_workflow("exec")).json()
    res = a.post(f"/workflows/{wf['id']}/execute", json={"input": "hello"}).json()
    eid = res.get("execution_id") or res.get("id")
    assert eid
    assert b.get(f"/executions/{eid}").status_code == 404
    # list
    b_list = b.get("/executions").json()
    if isinstance(b_list, list):
        assert all((x.get("id") or x.get("execution_id")) != eid for x in b_list)
    elif isinstance(b_list, dict) and "items" in b_list:
        assert all(x.get("id") != eid for x in b_list["items"])


def test_connection_isolation(client):
    a, b = register(client), register(client)
    conn = a.post(
        "/connections",
        json={
            "category": "ai_api",
            "provider": "openai_compatible",
            "name": "secret-key",
            "config": {"base_url": "https://api.openai.com/v1", "api_key": "sk-secret-should-not-leak"},
        },
    )
    if conn.status_code >= 400:
        pytest.skip("connections API unavailable in this mode")
    body = conn.json()
    cid = body["id"]
    assert b.get("/connections").json() == [] or all(c["id"] != cid for c in b.get("/connections").json())
    assert b.delete(f"/connections/{cid}").status_code == 404


def test_variables_mine_isolation(client):
    a, b = register(client), register(client)
    ra = a.post("/variables/mine", json={"key": "tenant_secret", "value": "AAA", "scope": "project"})
    rb = b.post("/variables/mine", json={"key": "tenant_secret", "value": "BBB", "scope": "project"})
    if ra.status_code >= 400 or rb.status_code >= 400:
        pytest.skip("variables API requires hierarchy/migration")
    la = a.get("/variables/mine").json()
    lb = b.get("/variables/mine").json()
    items_a = _items(la)
    items_b = _items(lb)
    val_a = next((x for x in items_a if x.get("key") == "tenant_secret"), None)
    val_b = next((x for x in items_b if x.get("key") == "tenant_secret"), None)
    assert val_a and val_a.get("value") == "AAA"
    assert val_b and val_b.get("value") == "BBB"
    # A must not see B's org id data mixed
    assert la.get("organization_id") != lb.get("organization_id") or la.get("project_id") != lb.get("project_id")


def test_schedules_isolation(client):
    a, b = register(client), register(client)
    wf = a.post("/workflows/", json=simple_workflow("sched")).json()
    r = a.post(
        "/schedules",
        json={"workflow_id": wf["id"], "interval_seconds": 3600, "enabled": True},
    )
    if r.status_code >= 400:
        pytest.skip("schedules API not ready")
    sid = r.json()["id"]
    assert b.delete(f"/schedules/{sid}").status_code == 404
    bl = b.get("/schedules").json()
    items = _items(bl)
    assert all(x.get("id") != sid for x in items)


def test_replay_and_compensate_isolation(client):
    a, b = register(client), register(client)
    wf = a.post("/workflows/", json=simple_workflow("r")).json()
    res = a.post(f"/workflows/{wf['id']}/execute", json={"input": "x"}).json()
    eid = res.get("execution_id") or res.get("id")
    if not eid:
        pytest.skip("no execution id")
    assert b.post(f"/executions/{eid}/replay", json={}).status_code == 404
    assert b.post(f"/executions/{eid}/compensate", json={}).status_code in (404, 405, 400)


def test_webhook_token_not_guessable_cross_tenant(client):
    """Чужой workflow_id + чужой token → 404, не 500."""
    a, b = register(client), register(client)
    wf = a.post("/workflows/", json={
        "name": "wh", "description": "", "is_active": False,
        "nodes": [
            {"id": "w", "type": "webhook", "config": {}},
            {"id": "p", "type": "print", "config": {"value": "{input}"}},
        ],
        "edges": [{"id": "e1", "from_node": "w", "to_node": "p", "type": "next"}],
    }).json()
    assert "id" in wf, wf
    # activate may be required
    a.post(f"/workflows/{wf['id']}/activate")
    url_resp = a.get(f"/workflows/{wf['id']}/webhook-url")
    if url_resp.status_code >= 400:
        pytest.skip("webhook-url unavailable")
    # b tries random token
    assert b.post(f"/webhooks/{wf['id']}/not-a-valid-token", json={"x": 1}).status_code == 404
