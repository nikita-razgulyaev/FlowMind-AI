"""Боевая готовность: 2FA, закрытые метрики, проверка настроек облака, расписания и выбор главного процесса."""
from __future__ import annotations

import time
from datetime import timedelta

import pytest

from app.config import settings
from app.database import async_session, engine
from app.models import AppSetting
from app.services import maintenance
from app.services.leader import LeaderLock
from app.services.totp import match_step, totp_code
from tests.conftest import TEST_MODE, register, run, simple_workflow

cloud_only = pytest.mark.skipif(TEST_MODE != "cloud", reason="только облачный режим")


# ---------- проверка настроек облака ----------

def test_cloud_config_problems_are_reported():
    bad = settings.model_copy(update={"deployment_mode": "cloud", "secret_key": "short", "public_base_url": "", "payment_provider": "mock", "demo_mode": False})
    text = " ".join(bad.fatal_config_problems)
    assert "SECRET_KEY" in text and "PUBLIC_BASE_URL" in text
    prod_mock = settings.model_copy(update={"deployment_mode": "cloud", "secret_key": "x" * 40, "public_base_url": "https://f.example", "payment_provider": "mock", "demo_mode": False})
    assert any("mock" in p for p in prod_mock.fatal_config_problems)


def test_mock_payments_are_allowed_for_local_development_in_cloud_mode():
    dev = settings.model_copy(update={"deployment_mode": "cloud", "secret_key": "x" * 40, "public_base_url": "http://localhost:5173", "payment_provider": "mock", "demo_mode": False})
    assert dev.fatal_config_problems == []


def test_good_cloud_config_and_local_mode_have_no_problems():
    good = settings.model_copy(update={"deployment_mode": "cloud", "secret_key": "x" * 40, "public_base_url": "https://f.example", "payment_provider": "robokassa"})
    assert good.fatal_config_problems == []
    assert settings.model_copy(update={"deployment_mode": "local", "secret_key": "dev-insecure-change-me"}).fatal_config_problems == []


# ---------- метрики ----------

@cloud_only
def test_metrics_closed_in_cloud_without_token_and_open_with_it(client, monkeypatch):
    monkeypatch.setattr(settings, "metrics_token", "")
    assert client.get("/api/metrics").status_code == 401
    monkeypatch.setattr(settings, "metrics_token", "secret-metrics-token")
    assert client.get("/api/metrics").status_code == 401
    assert client.get("/api/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/api/metrics", headers={"Authorization": "Bearer secret-metrics-token"}).status_code == 200


# ---------- 2FA ----------

def _enable_2fa(client):
    user = register(client)
    setup = user.post("/auth/2fa/setup").json()
    secret = setup["secret"]
    confirm = user.post("/auth/2fa/confirm", json={"code": totp_code(secret)})
    assert confirm.status_code == 200, confirm.text
    return user, secret, confirm.json()["recovery_codes"]


def _mfa_token(client, user):
    r = client.post("/api/auth/login", json={"email": user.email, "password": "password123"})
    assert r.status_code == 200 and r.json()["mfa_required"] is True, r.text
    return r.json()["mfa_token"]


@cloud_only
def test_2fa_login_accepts_code_once_and_rejects_replay(client):
    user, secret, _ = _enable_2fa(client)
    next_code = totp_code(secret, for_time=time.time() + 30)      # код следующего интервала (допуск ±1 шаг)
    ok = client.post("/api/auth/login/mfa", json={"mfa_token": _mfa_token(client, user), "code": next_code})
    assert ok.status_code == 200 and ok.json().get("access_token")
    replay = client.post("/api/auth/login/mfa", json={"mfa_token": _mfa_token(client, user), "code": next_code})
    assert replay.status_code == 401 and replay.json()["detail"]["code"] == "totp_reused"


@cloud_only
def test_2fa_setup_code_cannot_be_reused_to_log_in(client):
    user, secret, _ = _enable_2fa(client)
    r = client.post("/api/auth/login/mfa", json={"mfa_token": _mfa_token(client, user), "code": totp_code(secret)})
    assert r.status_code == 401


@cloud_only
def test_2fa_recovery_code_works_once(client):
    user, _, codes = _enable_2fa(client)
    first = client.post("/api/auth/login/mfa", json={"mfa_token": _mfa_token(client, user), "code": codes[0]})
    assert first.status_code == 200
    again = client.post("/api/auth/login/mfa", json={"mfa_token": _mfa_token(client, user), "code": codes[0]})
    assert again.status_code == 401


@cloud_only
def test_2fa_attempts_are_rate_limited_even_for_correct_code(client):
    user, secret, _ = _enable_2fa(client)
    token = _mfa_token(client, user)
    for _ in range(12):
        client.post("/api/auth/login/mfa", json={"mfa_token": token, "code": "000000"})
    good = client.post("/api/auth/login/mfa", json={"mfa_token": token, "code": totp_code(secret, for_time=time.time() + 30)})
    assert good.status_code == 429


def test_totp_match_step_rejects_wrong_length_and_garbage():
    secret = "JBSWY3DPEHPK3PXP"
    assert match_step(secret, totp_code(secret)) is not None
    assert match_step(secret, "12345") is None
    assert match_step(secret, "abcdef") is None
    assert match_step(secret, "") is None


# ---------- расписания переживают перезапуск ----------

@cloud_only
def test_schedule_state_survives_restart_and_does_not_fire_twice(client, monkeypatch):
    user = register(client)
    wf = user.post("/workflows/", json=simple_workflow("sched-node", [{"id": "s", "type": "schedule", "config": {"interval_minutes": 5}}], [], active=True)).json()
    assert "id" in wf, wf
    fired: list[int] = []

    async def fake_fire(workflow_id: int, interval: int):
        fired.append(workflow_id)

    monkeypatch.setattr(maintenance, "_fire_schedule", fake_fire)

    async def tick(clear_memory: bool = False, age_minutes: int | None = None) -> int:
        if clear_memory:
            maintenance._last_fired.clear()               # «перезапуск сервера»
        async with async_session() as db:
            if age_minutes is not None:
                key = maintenance._setting_key("sched_last", wf["id"], "s")
                row = await db.get(AppSetting, key)
                row.value = (maintenance.utcnow() - timedelta(minutes=age_minutes)).isoformat()
                await db.commit()
            n = await maintenance.run_due_schedules(db)
        import asyncio
        await asyncio.sleep(0)                            # дать выполниться созданной задаче
        return n

    assert run(client, lambda: tick()) == 0                          # отсчёт только начался
    assert run(client, lambda: tick(clear_memory=True)) == 0         # после «перезапуска» отсчёт не сброшен и не запущен заново
    assert run(client, lambda: tick(clear_memory=True, age_minutes=6)) >= 1   # интервал прошёл — запуск
    assert run(client, lambda: tick()) == 0                          # сразу повторно — не запускается
    assert wf["id"] in fired


# ---------- главный процесс для фоновых задач ----------

@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="advisory-блокировки есть только в PostgreSQL")
def test_only_one_process_is_leader_at_a_time(client):
    a, b = LeaderLock(key=9_990_001), LeaderLock(key=9_990_001)

    async def scenario():
        assert await a.acquire() is True
        assert await a.acquire() is True        # повторный вызов у владельца остаётся True
        assert await b.acquire() is False       # второй экземпляр ждёт
        await a.release()
        assert await b.acquire() is True        # после ухода первого блокировку берёт второй
        await b.release()

    run(client, scenario)


def test_leader_lock_is_always_on_for_sqlite(client):
    if engine.dialect.name == "postgresql":
        pytest.skip("проверка для SQLite")
    lock = LeaderLock(key=1)
    assert run(client, lock.acquire) is True
