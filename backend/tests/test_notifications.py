"""Уведомления владельцу о запросах доступа (колокольчик и письмо)."""
from __future__ import annotations

from datetime import timedelta

import pytest

from app.database import async_session
from app.models import Notification, utcnow
from app.routers import sharing
from app.services import notifications
from tests.conftest import TEST_MODE, register, run, simple_workflow

pytestmark = pytest.mark.skipif(TEST_MODE != "cloud", reason="нужны разные пользователи")


@pytest.fixture
def mails(monkeypatch):
    sent = []

    async def fake_send(to, subject, body):
        sent.append({"to": to, "subject": subject, "body": body})

    monkeypatch.setattr(notifications, "send_email", fake_send)
    return sent


def shared_workflow(owner):
    wf = owner.post("/workflows/", json=simple_workflow("Бот поддержки", active=False)).json()
    owner.post(f"/workflows/{wf['id']}/commits", json={"message": "v1"})
    dto = owner.put(f"/workflows/{wf['id']}/sharing", json={"visibility": "public"}).json()
    return wf, dto["public_id"]


def ask(user, public_id, message="Хочу помочь"):
    return user.post(f"/public/workflows/{public_id}/access-request", json={"message": message})


def unread(user):
    return user.get("/notifications/unread-count").json()["unread"]


def test_request_notifies_the_owner_with_a_link_to_the_decision(client, mails):
    owner, guest = register(client), register(client)
    wf, pid = shared_workflow(owner)
    assert unread(owner) == 0
    assert ask(guest, pid).status_code == 200
    assert unread(owner) == 1 and unread(guest) == 0
    items = owner.get("/notifications").json()["items"]
    assert len(items) == 1
    n = items[0]
    assert n["kind"] == "access_request" and not n["read"]
    assert "Бот поддержки" in n["title"] and n["body"] == "«Хочу помочь»"
    assert n["link"] == f"/workflow/{wf['id']}?share=1"
    assert n["data"]["workflow_id"] == wf["id"] and n["data"]["request_id"]


def test_owner_can_resolve_straight_from_the_notification_and_it_becomes_read(client, mails):
    owner, guest = register(client), register(client)
    wf, pid = shared_workflow(owner)
    ask(guest, pid)
    n = owner.get("/notifications").json()["items"][0]
    r = owner.post(f"/workflows/{n['data']['workflow_id']}/access-requests/{n['data']['request_id']}/approve", json={"role": "editor"})
    assert r.status_code == 200
    assert unread(owner) == 0                                                          # запрос обработан: «новым» он больше не считается
    assert owner.get("/notifications").json()["items"][0]["read"] is True


def test_requester_learns_about_the_decision(client, mails):
    owner, guest, other = register(client), register(client), register(client)
    wf, pid = shared_workflow(owner)
    ask(guest, pid)
    ask(other, pid)
    rid = lambda u: next(r["id"] for r in owner.get(f"/workflows/{wf['id']}/sharing").json()["requests"] if r["user"]["email"] == u.email)
    owner.post(f"/workflows/{wf['id']}/access-requests/{rid(guest)}/approve", json={"role": "editor"})
    owner.post(f"/workflows/{wf['id']}/access-requests/{rid(other)}/deny")
    yes = guest.get("/notifications").json()["items"][0]
    assert yes["kind"] == "access_approved" and yes["link"] == f"/workflow/{wf['id']}" and "редактировать" in yes["title"]
    no = other.get("/notifications").json()["items"][0]
    assert no["kind"] == "access_denied" and no["link"] is None


def test_direct_invitation_notifies_the_invitee(client, mails):
    owner, guest = register(client), register(client)
    wf, _ = shared_workflow(owner)
    owner.post(f"/workflows/{wf['id']}/collaborators", json={"email": guest.email, "role": "editor"})
    n = guest.get("/notifications").json()["items"][0]
    assert n["kind"] == "added_collaborator" and n["link"] == f"/workflow/{wf['id']}"
    owner.post(f"/workflows/{wf['id']}/collaborators", json={"email": guest.email, "role": "viewer"})      # смена роли — не новое приглашение
    assert len(guest.get("/notifications").json()["items"]) == 1


def test_reading_and_isolation_between_users(client, mails):
    owner, guest, stranger = register(client), register(client), register(client)
    _, pid = shared_workflow(owner)
    ask(guest, pid)
    n = owner.get("/notifications").json()["items"][0]
    assert stranger.post(f"/notifications/{n['id']}/read").status_code == 404           # чужое уведомление не тронуть
    assert stranger.get("/notifications").json() == {"items": [], "unread": 0}
    assert owner.post(f"/notifications/{n['id']}/read").json() == {"unread": 0}
    assert owner.get("/notifications", params={"unread_only": True}).json()["items"] == []
    assert len(owner.get("/notifications").json()["items"]) == 1


def test_read_all_and_pagination(client, mails):
    owner = register(client)
    guests = [register(client) for _ in range(3)]
    wf, pid = shared_workflow(owner)
    for g in guests:
        ask(g, pid)
    first = owner.get("/notifications", params={"limit": 2}).json()
    assert len(first["items"]) == 2 and first["unread"] == 3
    assert first["items"][0]["id"] > first["items"][1]["id"]                            # новые сверху
    rest = owner.get("/notifications", params={"limit": 2, "before_id": first["items"][-1]["id"]}).json()
    assert len(rest["items"]) == 1
    assert owner.post("/notifications/read-all").json() == {"unread": 0}
    assert unread(owner) == 0


def test_email_goes_out_once_per_ten_minutes_and_can_be_switched_off(client, mails):
    owner, g1, g2, g3 = register(client), register(client), register(client), register(client)
    wf, pid = shared_workflow(owner)
    ask(g1, pid)
    assert len(mails) == 1 and mails[0]["to"] == owner.email
    assert f"/workflow/{wf['id']}?share=1" in mails[0]["body"]
    assert "просит доступ" in mails[0]["subject"] and "Бот поддержки" in mails[0]["subject"]
    ask(g2, pid)
    assert len(mails) == 1                                                              # письма не чаще раза в 10 минут
    assert unread(owner) == 2                                                           # а в колокольчике видно всё

    async def age_email():
        from sqlalchemy import update
        async with async_session() as db:
            await db.execute(update(Notification).values(emailed_at=utcnow() - timedelta(minutes=11)))
            await db.commit()

    run(client, age_email)
    ask(g3, pid)
    assert len(mails) == 2


def test_owner_can_opt_out_of_email_but_keeps_the_bell(client, mails):
    owner, guest = register(client), register(client)
    assert owner.put("/me/settings", json={"notifyEmail": False}).status_code == 200
    _, pid = shared_workflow(owner)
    ask(guest, pid)
    assert mails == [] and unread(owner) == 1


def test_flood_protection(client, mails, monkeypatch):
    monkeypatch.setattr(sharing, "MAX_PENDING_REQUESTS", 2)
    owner = register(client)
    _, pid = shared_workflow(owner)
    a, b, c = register(client), register(client), register(client)
    assert ask(a, pid).status_code == 200 and ask(b, pid).status_code == 200
    r = ask(c, pid)
    assert r.status_code == 429 and r.json()["detail"]["code"] == "too_many_pending"
    assert unread(owner) == 2


def test_one_account_cannot_spam_many_scenarios(client, mails, monkeypatch):
    monkeypatch.setattr(sharing, "MAX_REQUESTS_PER_HOUR", 2)
    spammer = register(client)
    ids = []
    for _ in range(3):
        owner = register(client)
        ids.append(shared_workflow(owner)[1])
    assert ask(spammer, ids[0]).status_code == 200 and ask(spammer, ids[1]).status_code == 200
    r = ask(spammer, ids[2])
    assert r.status_code == 429 and r.json()["detail"]["code"] == "slow_down"


def test_old_notifications_are_cleaned_up(client, mails):
    owner, guest = register(client), register(client)
    _, pid = shared_workflow(owner)
    ask(guest, pid)

    async def go():
        from sqlalchemy import func, select, update
        async with async_session() as db:
            await db.execute(update(Notification).values(created_at=utcnow() - timedelta(days=200)))
            await db.commit()
            removed = await notifications.cleanup_notifications(db)
            left = (await db.execute(select(func.count()).select_from(Notification))).scalar()
            return removed, left

    removed, left = run(client, go)
    assert removed >= 1 and left == 0
