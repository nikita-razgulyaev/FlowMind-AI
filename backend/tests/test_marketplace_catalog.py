"""Каталог расширений: демонстрационный пакет скрыт от пользователей, но остаётся доступен разработчикам."""
from __future__ import annotations

from app.config import settings
from app.services import marketplace_registry as reg
from tests.conftest import register


def test_demo_package_is_hidden_from_catalog_by_default(client, monkeypatch):
    user = register(client)
    monkeypatch.setattr(settings, "marketplace_show_examples", False)
    slugs = [p["slug"] for p in user.get("/marketplace/packages").json()["items"]]
    assert "hello-world" not in slugs
    assert {"bitrix24", "amocrm", "vk-api"} <= set(slugs)


def test_demo_package_can_be_shown_and_is_still_reachable_by_slug(client, monkeypatch):
    user = register(client)
    monkeypatch.setattr(settings, "marketplace_show_examples", True)
    items = user.get("/marketplace/packages").json()["items"]
    assert any(p["slug"] == "hello-world" and p["example"] for p in items)
    monkeypatch.setattr(settings, "marketplace_show_examples", False)
    assert user.get("/marketplace/packages/hello-world").status_code == 200      # сценарии, где он уже используется, продолжают работать
    assert reg.get_package("hello-world") is not None


def test_every_catalog_action_has_a_readable_name():
    for p in reg.list_packages(include_examples=False):
        assert p["name"] and p["actions"], p["slug"]
        for a in p["actions"]:
            assert a["name"], (p["slug"], a["key"])
