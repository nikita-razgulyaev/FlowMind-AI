"""Живое совместное редактирование: операции над графом и WebSocket-комната."""
from __future__ import annotations

import time

import pytest
from starlette.websockets import WebSocketDisconnect

from app.config import settings
from app.services.collab import GraphState, OpError, apply_op
from tests.conftest import TEST_MODE, register, simple_workflow


# ---------------------------------------------------------------- операции (чистая логика, любой режим)

def graph():
    return GraphState.from_lists("Тест", "", [
        {"id": "a", "type": "manual", "config": {"x": 1}, "position": {"x": 0, "y": 0}},
        {"id": "b", "type": "print", "config": {"value": "привет"}},
    ], [{"id": "e1", "from_node": "a", "to_node": "b", "type": "next"}])


def test_config_ops_change_single_keys_and_keep_the_rest():
    g = graph()
    out = apply_op(g, {"t": "node.config", "id": "b", "set": {"value": "пока", "extra": 2}, "unset": []})
    assert g.nodes["b"]["config"] == {"value": "пока", "extra": 2} and out["set"]["value"] == "пока"
    apply_op(g, {"t": "node.config", "id": "b", "set": {}, "unset": ["extra"]})
    assert g.nodes["b"]["config"] == {"value": "пока"}


def test_removing_a_node_removes_its_edges_and_is_idempotent():
    g = graph()
    assert apply_op(g, {"t": "node.remove", "id": "b"}) == {"t": "node.remove", "id": "b"}
    assert g.edges == {} and "b" not in g.nodes
    assert apply_op(g, {"t": "node.remove", "id": "b"}) is None           # уже удалён другим участником — не ошибка


def test_ops_on_vanished_nodes_are_ignored_not_errors():
    g = graph()
    assert apply_op(g, {"t": "node.config", "id": "zzz", "set": {"k": 1}}) is None
    assert apply_op(g, {"t": "node.move", "id": "zzz", "position": {"x": 1, "y": 2}}) is None
    assert apply_op(g, {"t": "edge.add", "edge": {"id": "e9", "from_node": "a", "to_node": "zzz"}}) is None


def test_positions_are_rounded_and_edges_get_defaults():
    g = graph()
    apply_op(g, {"t": "node.move", "id": "a", "position": {"x": 10.04, "y": 20.96}})
    assert g.nodes["a"]["position"] == {"x": 10.0, "y": 21.0}
    apply_op(g, {"t": "edge.add", "edge": {"id": "e2", "from_node": "b", "to_node": "a", "condition": "да"}})
    assert g.edges["e2"] == {"id": "e2", "from_node": "b", "to_node": "a", "type": "next", "condition": "да"}


@pytest.mark.parametrize("op", [
    "не объект", {"t": "что-то"}, {"t": "node.add", "node": {"id": "", "type": "x"}},
    {"t": "node.add", "node": {"id": "n", "type": "x", "config": "строка"}},
    {"t": "node.move", "id": "a", "position": {"x": "1", "y": 2}},
    {"t": "node.move", "id": "a", "position": {"x": float("nan"), "y": 2}},
    {"t": "node.config", "id": "a", "set": [], "unset": []},
    {"t": "meta", "name": 5},
])
def test_malformed_ops_are_rejected(op):
    with pytest.raises(OpError):
        apply_op(graph(), op)


def test_limits_on_nodes_and_config_size():
    g = graph()
    with pytest.raises(OpError):
        apply_op(g, {"t": "node.add", "node": {"id": "c", "type": "print"}}, max_nodes=2)
    apply_op(g, {"t": "node.add", "node": {"id": "a", "type": "manual"}}, max_nodes=2)      # замена существующего лимит не трогает
    with pytest.raises(OpError):
        apply_op(g, {"t": "node.config", "id": "a", "set": {"big": "x" * 300_000}})


def test_state_loading_skips_broken_legacy_data():
    g = GraphState.from_lists("x", "", [{"id": "a", "type": "m"}, {"bad": True}], [{"id": "e", "from_node": "a", "to_node": "нет"}])
    assert list(g.nodes) == ["a"] and g.edges == {}


# ---------------------------------------------------------------- WebSocket (нужны пользователи — облачный режим)

cloud_only = pytest.mark.skipif(TEST_MODE != "cloud", reason="нужны разные пользователи")


def make(owner):
    b = simple_workflow("Совместный", active=False)
    wf = owner.post("/workflows/", json=b).json()
    assert "id" in wf, wf
    return wf


def url(wf):
    return f"/api/ws/workflows/{wf['id']}"


def join(client, wf, who):
    ws = client.websocket_connect(url(wf))
    sock = ws.__enter__()
    sock.send_json({"type": "auth", "token": who.token})
    ready = sock.receive_json()
    return ws, sock, ready


def drain(sock):
    """Дочитывает всё, что уже отправлено участнику: ping → pong встаёт в ту же очередь после предыдущих сообщений."""
    sock.send_json({"type": "ping"})
    out = []
    while True:
        m = sock.receive_json()
        if m["type"] == "pong":
            return out
        out.append(m)


def invite(owner, wf, editor, role="editor"):
    r = owner.post(f"/workflows/{wf['id']}/collaborators", json={"email": editor.email, "role": role})
    assert r.status_code == 200, r.text


def config_of(session, wf, node="p"):
    return next(n for n in session.get(f"/workflows/{wf['id']}").json()["nodes"] if n["id"] == node)["config"]


@cloud_only
def test_join_gets_current_state_and_empty_peer_list(client):
    a = register(client)
    wf = make(a)
    ws, sock, ready = join(client, wf, a)
    try:
        assert ready["type"] == "ready" and ready["peers"] == [] and ready["color"].startswith("#")
        assert {n["id"] for n in ready["state"]["nodes"]} == {n["id"] for n in wf["nodes"]}
        assert ready["state"]["name"] == "Совместный"
    finally:
        ws.__exit__(None, None, None)


@cloud_only
def test_two_people_see_each_others_changes_and_presence(client):
    a, b = register(client), register(client)
    wf = make(a)
    invite(a, wf, b)
    wa, sa, _ = join(client, wf, a)
    wb, sb, ready_b = join(client, wf, b)
    try:
        assert [p["user_id"] for p in ready_b["peers"]] and ready_b["peers"][0]["color"] != ready_b["color"]
        joined = [m for m in drain(sa) if m["type"] == "peer.join"]
        assert len(joined) == 1 and joined[0]["peer"]["id"] == ready_b["peer_id"]

        sa.send_json({"type": "ops", "ops": [{"t": "node.config", "id": "p", "set": {"value": "правка Анны"}, "unset": []}]})
        mine = drain(sa)
        assert [m["type"] for m in mine] == ["ack"]
        theirs = drain(sb)
        ops = [m for m in theirs if m["type"] == "ops"]
        assert len(ops) == 1 and ops[0]["ops"][0]["set"] == {"value": "правка Анны"} and ops[0]["from"] != ready_b["peer_id"]

        sb.send_json({"type": "ops", "ops": [{"t": "node.move", "id": "t", "position": {"x": 300, "y": 40}}]})
        drain(sb)
        got = [m for m in drain(sa) if m["type"] == "ops"]
        assert got and got[0]["ops"][0] == {"t": "node.move", "id": "t", "position": {"x": 300.0, "y": 40.0}}
    finally:
        wb.__exit__(None, None, None)
        wa.__exit__(None, None, None)


@cloud_only
def test_flush_saves_to_database_for_every_participant(client):
    a, b = register(client), register(client)
    wf = make(a)
    invite(a, wf, b)
    wa, sa, _ = join(client, wf, a)
    wb, sb, _ = join(client, wf, b)
    try:
        sb.send_json({"type": "ops", "ops": [{"t": "node.config", "id": "p", "set": {"value": "от редактора"}, "unset": []}]})
        sb.send_json({"type": "flush"})
        saved = [m for m in drain(sb) if m["type"] == "saved"]
        assert saved and saved[-1]["updated_at"]
        assert config_of(a, wf)["value"] == "от редактора"                    # владелец видит в базе то, что сделал редактор
        assert any(m["type"] == "saved" for m in drain(sa))
        assert a.get(f"/workflows/{wf['id']}/history").json()["has_uncommitted"] is True
    finally:
        wb.__exit__(None, None, None)
        wa.__exit__(None, None, None)


@cloud_only
def test_autosave_happens_without_a_flush(client):
    a = register(client)
    wf = make(a)
    wa, sa, _ = join(client, wf, a)
    try:
        sa.send_json({"type": "ops", "ops": [{"t": "node.config", "id": "p", "set": {"value": "само сохранится"}, "unset": []}]})
        drain(sa)
        deadline = time.time() + 6
        while time.time() < deadline and config_of(a, wf).get("value") != "само сохранится":
            time.sleep(0.25)
        assert config_of(a, wf)["value"] == "само сохранится"
    finally:
        wa.__exit__(None, None, None)


@cloud_only
def test_last_person_leaving_saves_unsaved_work(client):
    a = register(client)
    wf = make(a)
    wa, sa, _ = join(client, wf, a)
    sa.send_json({"type": "ops", "ops": [{"t": "node.config", "id": "p", "set": {"value": "при выходе"}, "unset": []}]})
    drain(sa)
    wa.__exit__(None, None, None)
    deadline = time.time() + 5
    while time.time() < deadline and config_of(a, wf).get("value") != "при выходе":
        time.sleep(0.2)
    assert config_of(a, wf)["value"] == "при выходе"


@cloud_only
def test_strangers_viewers_and_bad_tokens_are_refused(client):
    a, stranger, viewer = register(client), register(client), register(client)
    wf = make(a)
    invite(a, wf, viewer, "viewer")
    for who in (stranger, viewer):
        ws = client.websocket_connect(url(wf))
        sock = ws.__enter__()
        sock.send_json({"type": "auth", "token": who.token})
        assert sock.receive_json()["code"] == "forbidden"
        with pytest.raises(WebSocketDisconnect) as exc:
            sock.receive_json()
        assert exc.value.code == 4003
        ws.__exit__(None, None, None)
    ws = client.websocket_connect(url(wf))
    sock = ws.__enter__()
    sock.send_json({"type": "auth", "token": "подделка"})
    assert sock.receive_json()["code"] == "not_authenticated"
    ws.__exit__(None, None, None)


@cloud_only
def test_bad_operation_gets_an_error_and_a_fresh_snapshot_and_does_not_reach_others(client):
    a, b = register(client), register(client)
    wf = make(a)
    invite(a, wf, b)
    wa, sa, _ = join(client, wf, a)
    wb, sb, _ = join(client, wf, b)
    try:
        drain(sa)
        sa.send_json({"type": "ops", "ops": [
            {"t": "node.config", "id": "p", "set": {"value": "хорошая"}, "unset": []},
            {"t": "node.move", "id": "p", "position": {"x": "плохая", "y": 1}},
        ]})
        mine = drain(sa)
        kinds = [m["type"] for m in mine]
        assert "error" in kinds and "snapshot" in kinds
        snap = next(m for m in mine if m["type"] == "snapshot")
        assert next(n for n in snap["state"]["nodes"] if n["id"] == "p")["config"]["value"] == "хорошая"   # валидная часть применена
        assert [m for m in drain(sb) if m["type"] == "ops"][0]["ops"][0]["set"] == {"value": "хорошая"}
    finally:
        wb.__exit__(None, None, None)
        wa.__exit__(None, None, None)


@cloud_only
def test_cursors_and_selection_are_relayed_but_not_echoed(client):
    a, b = register(client), register(client)
    wf = make(a)
    invite(a, wf, b)
    wa, sa, _ = join(client, wf, a)
    wb, sb, _ = join(client, wf, b)
    try:
        drain(sa)
        sa.send_json({"type": "cursor", "x": 120.55, "y": 80})
        sa.send_json({"type": "select", "id": "p"})
        assert drain(sa) == []                                                   # себе курсор не возвращается
        got = drain(sb)
        assert [m["type"] for m in got] == ["cursor", "select"]
        assert got[0]["x"] in (120.5, 120.6) and got[0]["y"] == 80.0
        assert got[1]["node"] == "p"
    finally:
        wb.__exit__(None, None, None)
        wa.__exit__(None, None, None)


@cloud_only
def test_leaving_is_announced(client):
    a, b = register(client), register(client)
    wf = make(a)
    invite(a, wf, b)
    wa, sa, _ = join(client, wf, a)
    wb, sb, ready_b = join(client, wf, b)
    drain(sa)
    wb.__exit__(None, None, None)
    deadline = time.time() + 3
    left = []
    while time.time() < deadline and not left:
        left = [m for m in drain(sa) if m["type"] == "peer.leave"]
        time.sleep(0.1)
    assert left and left[0]["id"] == ready_b["peer_id"]
    wa.__exit__(None, None, None)


@cloud_only
def test_replacing_the_working_copy_through_history_reloads_open_editors(client):
    a, b = register(client), register(client)
    wf = make(a)
    invite(a, wf, b)
    first = a.post(f"/workflows/{wf['id']}/commits", json={"message": "v1"}).json()
    wa, sa, _ = join(client, wf, a)
    wb, sb, _ = join(client, wf, b)
    try:
        sb.send_json({"type": "ops", "ops": [{"t": "node.config", "id": "p", "set": {"value": "правка"}, "unset": []}]})
        drain(sb)
        r = a.post(f"/workflows/{wf['id']}/checkout", json={"version_id": first["id"], "discard_changes": True})
        assert r.status_code == 200
        seen = []
        try:
            while True:                                   # после «reload» сервер закрывает соединение
                m = sb.receive_json()
                seen.append(m["type"])
                if m["type"] == "reload":
                    break
        except WebSocketDisconnect:
            pass
        assert "reload" in seen
    finally:
        wb.__exit__(None, None, None)
        wa.__exit__(None, None, None)
    # новое подключение получает уже восстановленную версию
    wc, sc, ready = join(client, wf, a)
    try:
        assert next(n for n in ready["state"]["nodes"] if n["id"] == "p")["config"] != {"value": "правка"}
    finally:
        wc.__exit__(None, None, None)


@cloud_only
def test_regular_http_save_updates_open_editors(client):
    a, b = register(client), register(client)
    wf = make(a)
    invite(a, wf, b)
    wb, sb, _ = join(client, wf, b)
    try:
        body = simple_workflow("Совместный", active=False)
        body["nodes"][1]["config"]["value"] = "по HTTP"
        assert a.put(f"/workflows/{wf['id']}", json=body).status_code == 200
        snaps = [m for m in drain(sb) if m["type"] == "snapshot"]
        assert snaps and snaps[0]["reason"] == "saved_elsewhere"
        assert next(n for n in snaps[0]["state"]["nodes"] if n["id"] == "p")["config"]["value"] == "по HTTP"
    finally:
        wb.__exit__(None, None, None)


@cloud_only
def test_save_problems_are_reported_and_retried(client, monkeypatch):
    from fastapi import HTTPException
    from app.services import collab
    a = register(client)
    wf = make(a)
    wa, sa, _ = join(client, wf, a)
    try:
        real = collab.hub._write
        state = {"fail": True}

        async def flaky(room, payload):
            if state["fail"]:
                raise HTTPException(400, detail={"code": "quota", "message": "Лимит тарифа"})
            return await real(room, payload)

        monkeypatch.setattr(collab.hub, "_write", flaky)
        sa.send_json({"type": "ops", "ops": [{"t": "node.config", "id": "p", "set": {"value": "x"}, "unset": []}]})
        sa.send_json({"type": "flush"})
        errs = [m for m in drain(sa) if m["type"] == "save_error"]
        assert errs and errs[0]["message"] == "Лимит тарифа"
        state["fail"] = False
        sa.send_json({"type": "flush"})
        assert any(m["type"] == "saved" for m in drain(sa))
        assert config_of(a, wf)["value"] == "x"
    finally:
        wa.__exit__(None, None, None)


@cloud_only
def test_node_limit_is_enforced_in_live_mode(client, monkeypatch):
    a = register(client)
    wf = make(a)
    monkeypatch.setattr(settings, "max_nodes_per_workflow", 2)
    wa, sa, _ = join(client, wf, a)
    try:
        sa.send_json({"type": "ops", "ops": [{"t": "node.add", "node": {"id": "n3", "type": "print", "config": {}}}]})
        got = drain(sa)
        assert any(m["type"] == "error" for m in got)
    finally:
        wa.__exit__(None, None, None)


@cloud_only
def test_feature_can_be_switched_off(client, monkeypatch):
    a = register(client)
    wf = make(a)
    monkeypatch.setattr(settings, "collab_enabled", False)
    ws = client.websocket_connect(url(wf))
    sock = ws.__enter__()
    assert sock.receive_json()["code"] == "disabled"
    ws.__exit__(None, None, None)


@cloud_only
def test_room_hosted_by_another_instance_refuses_with_a_clear_code(client):
    """При нескольких копиях сервера комнату сценария ведёт ровно одна; остальные отказывают, чтобы правки не разошлись."""
    from app.database import engine
    from app.services.leader import LeaderLock
    from tests.conftest import run
    if engine.dialect.name != "postgresql":
        pytest.skip("advisory-блокировки есть только в PostgreSQL")
    a = register(client)
    wf = make(a)
    other_instance = LeaderLock(key=8_000_000 + wf["id"])
    assert run(client, other_instance.acquire) is True
    try:
        ws = client.websocket_connect(url(wf))
        sock = ws.__enter__()
        sock.send_json({"type": "auth", "token": a.token})
        assert sock.receive_json()["code"] == "room_elsewhere"
        with pytest.raises(WebSocketDisconnect) as exc:
            sock.receive_json()
        assert exc.value.code == 4009
        ws.__exit__(None, None, None)
    finally:
        run(client, other_instance.release)
    wa, sa, ready = join(client, wf, a)          # после освобождения подключение проходит
    assert ready["type"] == "ready"
    wa.__exit__(None, None, None)
