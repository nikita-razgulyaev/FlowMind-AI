"""Упрощённый Git для сценариев: коммиты, переход к версии, ветки, боевая версия."""
from __future__ import annotations

import copy
import time

import pytest

from tests.conftest import TEST_MODE, register, simple_workflow


class _Local:
    """В локальном режиме вход не нужен: тот же интерфейс без заголовков."""
    def __init__(self, client): self.client = client
    def get(self, url, **kw): return self.client.get(f"/api{url}", **kw)
    def post(self, url, **kw): return self.client.post(f"/api{url}", **kw)
    def put(self, url, **kw): return self.client.put(f"/api{url}", **kw)
    def delete(self, url, **kw): return self.client.request("DELETE", f"/api{url}", **kw)


def make_user(client):
    return register(client) if TEST_MODE == "cloud" else _Local(client)


def body(text="один", name="Сценарий"):
    b = simple_workflow(name, active=False)
    b["nodes"][1]["config"]["value"] = text
    return b


def create(s, text="один"):
    wf = s.post("/workflows/", json=body(text)).json()
    assert "id" in wf, wf
    return wf


def save(s, wf, text, **extra):
    b = body(text)
    b.update(extra)
    r = s.put(f"/workflows/{wf['id']}", json=b)
    assert r.status_code == 200, r.text
    return r.json()


def history(s, wf, **params):
    r = s.get(f"/workflows/{wf['id']}/history", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def printed(w):
    return next(n for n in w["nodes"] if n["id"] == "p")["config"]["value"]


def test_commit_requires_message_and_changes(client):
    s = make_user(client)
    wf = create(s)
    assert s.post(f"/workflows/{wf['id']}/commits", json={"message": "  "}).status_code in (400, 422)
    r = s.post(f"/workflows/{wf['id']}/commits", json={"message": "Первая версия"})
    assert r.status_code == 200 and r.json()["message"] == "Первая версия" and r.json()["is_head"]
    again = s.post(f"/workflows/{wf['id']}/commits", json={"message": "Ещё раз"})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "nothing_to_commit"
    h = history(s, wf)
    assert [c["message"] for c in h["commits"]] == ["Первая версия"] and not h["has_uncommitted"]


def test_uncommitted_flag_ignores_node_positions_but_sees_real_edits(client):
    s = make_user(client)
    wf = create(s)
    s.post(f"/workflows/{wf['id']}/commits", json={"message": "v1"})
    moved = copy.deepcopy(body())
    for n in moved["nodes"]:
        n["position"] = {"x": 500, "y": 300}
    assert s.put(f"/workflows/{wf['id']}", json=moved).status_code == 200
    assert history(s, wf)["has_uncommitted"] is False
    save(s, wf, "другой текст")
    assert history(s, wf)["has_uncommitted"] is True


def test_checkout_replaces_working_copy_and_keeps_history(client):
    s = make_user(client)
    wf = create(s, "один")
    v1 = s.post(f"/workflows/{wf['id']}/commits", json={"message": "v1"}).json()
    save(s, wf, "два")
    s.post(f"/workflows/{wf['id']}/commits", json={"message": "v2"})
    save(s, wf, "три, не зафиксировано")
    blocked = s.post(f"/workflows/{wf['id']}/checkout", json={"version_id": v1["id"]})
    assert blocked.status_code == 409 and blocked.json()["detail"]["code"] == "uncommitted_changes"
    ok = s.post(f"/workflows/{wf['id']}/checkout", json={"version_id": v1["id"], "discard_changes": True})
    assert ok.status_code == 200 and printed(ok.json()) == "один"
    assert printed(s.get(f"/workflows/{wf['id']}").json()) == "один"
    assert [c["message"] for c in history(s, wf)["commits"]] == ["v2", "v1"]       # история не пострадала


def test_discard_changes_returns_to_last_commit(client):
    s = make_user(client)
    wf = create(s, "один")
    s.post(f"/workflows/{wf['id']}/commits", json={"message": "v1"})
    save(s, wf, "черновик")
    r = s.post(f"/workflows/{wf['id']}/discard-changes")
    assert r.status_code == 200 and printed(r.json()) == "один"


def test_branches_keep_independent_working_copies(client):
    s = make_user(client)
    wf = create(s, "основа")
    s.post(f"/workflows/{wf['id']}/commits", json={"message": "основа"})
    main_id = history(s, wf)["current_branch_id"]
    br = s.post(f"/workflows/{wf['id']}/branches", json={"name": "эксперимент"})
    assert br.status_code == 200 and br.json()["current_branch_id"] != main_id
    save(s, wf, "в эксперименте")
    sw = s.post(f"/workflows/{wf['id']}/branches/{main_id}/switch")
    assert sw.status_code == 200 and printed(sw.json()) == "основа"              # main не затронут
    exp_id = next(b["id"] for b in history(s, wf)["branches"] if b["name"] == "эксперимент")
    back = s.post(f"/workflows/{wf['id']}/branches/{exp_id}/switch")
    assert printed(back.json()) == "в эксперименте"                              # несохранённое в историю тоже на месте


def test_branch_rules(client):
    s = make_user(client)
    wf = create(s)
    s.post(f"/workflows/{wf['id']}/commits", json={"message": "v1"})
    assert s.post(f"/workflows/{wf['id']}/branches", json={"name": "a"}).status_code == 200
    assert s.post(f"/workflows/{wf['id']}/branches", json={"name": "a"}).status_code == 409        # имя занято
    assert s.post(f"/workflows/{wf['id']}/branches", json={"name": "bad/name"}).status_code == 400
    h = history(s, wf)
    current = next(b for b in h["branches"] if b["is_current"])
    main = next(b for b in h["branches"] if b["name"] == "main")
    assert s.delete(f"/workflows/{wf['id']}/branches/{current['id']}").status_code == 409          # открытую нельзя
    s.post(f"/workflows/{wf['id']}/branches/{main['id']}/switch")
    assert s.delete(f"/workflows/{wf['id']}/branches/{main['id']}").status_code == 409             # main нельзя
    assert s.delete(f"/workflows/{wf['id']}/branches/{current['id']}").status_code == 200
    assert [b["name"] for b in history(s, wf)["branches"]] == ["main"]


def test_branch_from_old_commit_starts_with_its_content(client):
    s = make_user(client)
    wf = create(s, "один")
    v1 = s.post(f"/workflows/{wf['id']}/commits", json={"message": "v1"}).json()
    save(s, wf, "два")
    s.post(f"/workflows/{wf['id']}/commits", json={"message": "v2"})
    r = s.post(f"/workflows/{wf['id']}/branches", json={"name": "от-первой", "from_version_id": v1["id"]})
    assert r.status_code == 200 and printed(r.json()) == "один"


def test_manual_run_uses_working_copy_but_live_version_stays_put(client, fake_net):   # fake_net: в локальном режиме у общего пользователя могут быть чужие подключения от других тестов
    s = make_user(client)
    wf = create(s, "ВЕРСИЯ-1")
    pub = s.post(f"/workflows/{wf['id']}/publish", json={"message": "в работу"})
    assert pub.status_code == 200 and pub.json()["published_version_id"]
    live_id = pub.json()["published_version_id"]
    save(s, wf, "ВЕРСИЯ-2")
    run = s.post(f"/workflows/{wf['id']}/execute", json={"input": ""})
    assert run.status_code == 200 and run.json()["result"]["p"] == "ВЕРСИЯ-2"             # «Запустить» гоняет то, что на холсте
    assert s.get(f"/workflows/{wf['id']}").json()["published_version_id"] == live_id       # боевая версия не сдвинулась


def test_publish_specific_old_commit_and_validation(client):
    s = make_user(client)
    wf = create(s, "один")
    v1 = s.post(f"/workflows/{wf['id']}/commits", json={"message": "v1"}).json()
    save(s, wf, "два")
    s.post(f"/workflows/{wf['id']}/commits", json={"message": "v2"})
    r = s.post(f"/workflows/{wf['id']}/publish", json={"version_id": v1["id"]})
    assert r.status_code == 200 and r.json()["published_version_id"] == v1["id"]
    live = [c for c in history(s, wf)["commits"] if c["is_live"]]
    assert [c["message"] for c in live] == ["v1"]
    assert s.post(f"/workflows/{wf['id']}/publish", json={"version_id": "нет-такой"}).status_code == 404


def test_first_activation_publishes_automatically(client):
    s = make_user(client)
    wf = create(s)
    r = s.put(f"/workflows/{wf['id']}", json={**body(), "is_active": True})
    assert r.status_code == 200 and r.json()["published_version_id"]
    assert any(c["is_live"] and c["message"] == "Первая публикация" for c in history(s, wf)["commits"])


def test_old_workflow_gets_main_branch_lazily(client):
    s = make_user(client)
    wf = s.post("/workflows/", json={**body("старый"), "is_active": True}).json()       # так сценарии создавались раньше: сразу опубликованная версия
    h = history(s, wf)
    assert [b["name"] for b in h["branches"]] == ["main"]
    assert len(h["commits"]) == 1 and h["commits"][0]["is_live"]
    assert printed(s.get(f"/workflows/{wf['id']}").json()) == "старый"
    save(s, wf, "после миграции")
    assert history(s, wf)["has_uncommitted"] is True


def test_one_broken_google_connection_does_not_break_other_runs(client, fake_net):
    """Раньше ответ не-JSON при обновлении токена Google ронял запуск любого сценария пользователя."""
    from app.database import async_session
    from app.models import Connection, Workflow
    from app.security import encrypt_config
    from tests.conftest import run

    s = make_user(client)
    wf = create(s, "работает")

    async def add_expired_google_connection():
        async with async_session() as db:
            owner_id = (await db.get(Workflow, wf["id"])).user_id
            db.add(Connection(user_id=owner_id, category="tool", provider="google_sheets", name="google",
                              config=encrypt_config({"refresh_token": "r", "access_token": "a", "expires_at": 1})))
            await db.commit()

    run(client, add_expired_google_connection)
    r = s.post(f"/workflows/{wf['id']}/execute", json={"input": ""})
    assert r.status_code == 200 and r.json()["result"]["p"] == "работает", r.text[:200]
