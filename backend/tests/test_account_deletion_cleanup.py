"""Удаление аккаунта не оставляет данных его организации, а повторная регистрация не конфликтует со старыми записями."""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.database import async_session
from app.models import Organization, Project, Variable, Workspace
from tests.conftest import TEST_MODE, register, run

pytestmark = pytest.mark.skipif(TEST_MODE != "cloud", reason="только облачный режим")


def _count_org_rows(client, org_id):
    async def go():
        async with async_session() as db:
            out = {}
            for model in (Organization, Workspace, Project, Variable):
                col = model.id if model is Organization else model.organization_id
                out[model.__name__] = (await db.execute(select(func.count()).select_from(model).where(col == org_id))).scalar()
            return out
    return run(client, go)


def test_deleting_account_removes_its_organization_data(client):
    user = register(client)
    assert user.post("/variables/mine", json={"key": "api_token", "value": "secret", "scope": "project"}).status_code < 400
    org_id = user.get("/variables/mine").json().get("organization_id")
    assert org_id and _count_org_rows(client, org_id)["Organization"] == 1
    r = user.delete("/me", json={"password": "password123"})
    assert r.status_code == 200, r.text
    assert _count_org_rows(client, org_id) == {"Organization": 0, "Workspace": 0, "Project": 0, "Variable": 0}


def test_recreated_account_with_same_email_is_a_fresh_user(client):
    user = register(client)
    email = user.email
    assert user.delete("/me", json={"password": "password123"}).status_code == 200
    again = register(client, email=email)
    assert again.get("/workflows/").json() == []
