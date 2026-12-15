"""Публичные сценарии, доступ по обновляемой ссылке, запросы на редактирование."""
from __future__ import annotations

import pytest

from tests.conftest import TEST_MODE, register, simple_workflow

pytestmark = pytest.mark.skipif(TEST_MODE != "cloud", reason="нужны разные пользователи — только облачный режим")


def make(owner, text="привет", secret_token="super-secret-token"):
    b = simple_workflow("Публичный", active=False)
    b["nodes"][1]["config"]["value"] = text
    b["nodes"].append({"id": "h", "type": "http_request", "config": {"url": "https://example.org", "api_key": secret_token, "connection_id": 42}})
    wf = owner.post("/workflows/", json=b).json()
    assert "id" in wf, wf
    return wf


def committed(owner, **kw):
    wf = make(owner, **kw)
    assert owner.post(f"/workflows/{wf['id']}/commits", json={"message": "v1"}).status_code == 200
    return wf


def sharing(owner, wf, visibility=None):
    if visibility:
        r = owner.put(f"/workflows/{wf['id']}/sharing", json={"visibility": visibility})
    else:
        r = owner.get(f"/workflows/{wf['id']}/sharing")
    assert r.status_code == 200, r.text
    return r.json()


def key_of(dto):
    return dto["path"].split("key=")[1]


def view(client, public_id, key=None, session=None):
    params = {"key": key} if key else {}
    if session:
        return session.get(f"/public/workflows/{public_id}", params=params)
    return client.get(f"/api/public/workflows/{public_id}", params=params)


def test_new_scenario_is_private_and_has_a_stable_public_id(client):
    a = register(client)
    wf = committed(a)
    dto = sharing(a, wf)
    assert dto["visibility"] == "private" and len(dto["public_id"]) == 10
    assert view(client, dto["public_id"]).status_code == 404
    assert sharing(a, wf)["public_id"] == dto["public_id"]


def test_link_access_needs_the_key_and_can_be_rotated_without_changing_id(client):
    a = register(client)
    wf = committed(a)
    dto = sharing(a, wf, "link")
    pid, key1 = dto["public_id"], key_of(dto)
    assert view(client, pid).status_code == 404                                  # без ключа — нет
    assert view(client, pid, "чужой-ключ").status_code == 404
    ok = view(client, pid, key1)
    assert ok.status_code == 200 and ok.json()["my_role"] is None
    rotated = a.post(f"/workflows/{wf['id']}/sharing/rotate").json()
    key2 = key_of(rotated)
    assert rotated["public_id"] == pid and key2 != key1                          # id тот же, ключ новый
    assert view(client, pid, key1).status_code == 404                            # старая ссылка мертва
    assert view(client, pid, key2).status_code == 200


def test_closing_access_kills_links_and_a_new_link_gets_a_new_key(client):
    a = register(client)
    wf = committed(a)
    k1 = key_of(sharing(a, wf, "link"))
    sharing(a, wf, "private")
    assert view(client, sharing(a, wf)["public_id"], k1).status_code == 404
    k2 = key_of(sharing(a, wf, "link"))
    assert k1 != k2


def test_public_scenario_is_visible_by_id_without_key_and_hides_secrets(client):
    a = register(client)
    wf = committed(a)
    pid = sharing(a, wf, "public")["public_id"]
    r = view(client, pid)
    assert r.status_code == 200
    data = r.json()
    assert data["owner"] and data["version"]["message"] == "v1"
    http_cfg = next(n for n in data["nodes"] if n["id"] == "h")["config"]
    assert http_cfg["url"] == "https://example.org"
    assert http_cfg["api_key"] == "" and http_cfg["connection_id"] == ""          # секреты и подключения не уходят наружу
    assert "super-secret-token" not in r.text


def test_link_hides_the_owner_and_uncommitted_scenario_is_not_shown(client):
    a = register(client)
    wf = committed(a)
    dto = sharing(a, wf, "link")
    assert view(client, dto["public_id"], key_of(dto)).json()["owner"] is None
    empty = a.post("/workflows/", json=simple_workflow("пустой", active=False)).json()
    d2 = sharing(a, empty, "public")
    r = view(client, d2["public_id"])
    assert r.status_code == 404 and r.json()["detail"]["code"] == "no_commits"


def test_viewer_requests_edit_access_owner_approves_and_editor_can_work(client):
    a, b = register(client), register(client)
    wf = committed(a)
    dto = sharing(a, wf, "link")
    pid, key = dto["public_id"], key_of(dto)
    assert b.get(f"/workflows/{wf['id']}").status_code == 404                     # посмотреть по ссылке можно, править — нет
    assert b.put(f"/workflows/{wf['id']}", json=simple_workflow("x", active=False)).status_code == 404
    seen = view(client, pid, key, session=b).json()
    assert seen["my_role"] is None and seen["request_status"] is None and seen["workflow_id"] is None

    ask = b.post(f"/public/workflows/{pid}/access-request", params={"key": key}, json={"message": "Хочу помочь"})
    assert ask.status_code == 200
    again = b.post(f"/public/workflows/{pid}/access-request", params={"key": key}, json={})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "request_pending"

    pending = sharing(a, wf)["requests"]
    assert len(pending) == 1 and pending[0]["message"] == "Хочу помочь" and pending[0]["user"]["email"] == b.email
    assert view(client, pid, key, session=b).json()["request_status"] == "pending"

    approved = a.post(f"/workflows/{wf['id']}/access-requests/{pending[0]['id']}/approve", json={"role": "editor"})
    assert approved.status_code == 200 and approved.json()["requests"] == []
    assert [(c["email"], c["role"]) for c in approved.json()["collaborators"]] == [(b.email, "editor")]

    got = b.get(f"/workflows/{wf['id']}")
    assert got.status_code == 200 and got.json()["my_role"] == "editor"
    body = simple_workflow("Публичный", active=False)
    body["nodes"][1]["config"]["value"] = "правка редактора"
    assert b.put(f"/workflows/{wf['id']}", json=body).status_code == 200
    commit = b.post(f"/workflows/{wf['id']}/commits", json={"message": "правка от Б"})
    assert commit.status_code == 200 and commit.json()["author"]["id"] is not None
    assert [w["id"] for w in b.get("/workflows/shared-with-me").json()] == [wf["id"]]
    assert view(client, pid, key, session=b).json()["workflow_id"] == wf["id"]


def test_editor_cannot_publish_share_or_delete_only_the_owner_can(client):
    a, b = register(client), register(client)
    wf = committed(a)
    pid = sharing(a, wf, "public")["public_id"]
    b.post(f"/public/workflows/{pid}/access-request", json={})
    rid = sharing(a, wf)["requests"][0]["id"]
    a.post(f"/workflows/{wf['id']}/access-requests/{rid}/approve", json={"role": "editor"})
    assert b.post(f"/workflows/{wf['id']}/publish", json={}).status_code == 404
    assert b.put(f"/workflows/{wf['id']}/sharing", json={"visibility": "private"}).status_code == 404
    assert b.get(f"/workflows/{wf['id']}/sharing").status_code == 404
    assert b.delete(f"/workflows/{wf['id']}").status_code == 404
    assert b.post(f"/workflows/{wf['id']}/execute", json={"input": ""}).status_code == 404
    # редактор не может включить сценарий в работу через сохранение
    body = simple_workflow("Публичный", active=True)
    saved = b.put(f"/workflows/{wf['id']}", json=body)
    assert saved.status_code == 200 and saved.json()["is_active"] is False


def test_denied_request_and_removed_editor(client):
    a, b = register(client), register(client)
    wf = committed(a)
    pid = sharing(a, wf, "public")["public_id"]
    b.post(f"/public/workflows/{pid}/access-request", json={})
    rid = sharing(a, wf)["requests"][0]["id"]
    assert a.post(f"/workflows/{wf['id']}/access-requests/{rid}/deny").status_code == 200
    assert view(client, pid, session=b).json()["request_status"] == "denied"
    assert b.get(f"/workflows/{wf['id']}").status_code == 404
    # прямое приглашение по почте, потом отзыв
    assert a.post(f"/workflows/{wf['id']}/collaborators", json={"email": b.email, "role": "editor"}).status_code == 200
    assert b.get(f"/workflows/{wf['id']}").status_code == 200
    assert a.delete(f"/workflows/{wf['id']}/collaborators/{next(c['user_id'] for c in sharing(a, wf)['collaborators'])}").status_code == 200
    assert b.get(f"/workflows/{wf['id']}").status_code == 404
    assert a.post(f"/workflows/{wf['id']}/collaborators", json={"email": "net-takogo@example.org"}).status_code == 404


def test_requests_for_private_scenario_are_impossible_without_the_link(client):
    a, b = register(client), register(client)
    wf = committed(a)
    pid = sharing(a, wf)["public_id"]
    r = b.post(f"/public/workflows/{pid}/access-request", json={})
    assert r.status_code == 404                                                   # закрытого сценария «нет»


def test_fork_creates_private_sanitized_copy_for_the_viewer(client):
    a, b = register(client), register(client)
    wf = committed(a)
    pid = sharing(a, wf, "public")["public_id"]
    assert client.post(f"/api/public/workflows/{pid}/fork").status_code == 401   # нужен вход
    r = b.post(f"/public/workflows/{pid}/fork")
    assert r.status_code == 200
    copy = b.get(f"/workflows/{r.json()['id']}").json()
    assert copy["name"].endswith("(копия)") and copy["is_active"] is False and copy["visibility"] == "private"
    cfg = next(n for n in copy["nodes"] if n["id"] == "h")["config"]
    assert cfg["api_key"] == "" and cfg["connection_id"] == ""
    assert copy["public_id"] and copy["public_id"] != pid
    assert a.get(f"/workflows/{wf['id']}").json()["name"] == "Публичный"          # оригинал не тронут


def test_stranger_cannot_read_history_or_sharing(client):
    a, c = register(client), register(client)
    wf = committed(a)
    for url in (f"/workflows/{wf['id']}/history", f"/workflows/{wf['id']}/sharing"):
        assert c.get(url).status_code == 404
    assert c.post(f"/workflows/{wf['id']}/commits", json={"message": "взлом"}).status_code == 404
