"""Marketplace registry API v0 (read-only + validate)."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..deps import get_current_user
from ..config import settings
from ..models import User
from ..services import marketplace_registry as reg

router = APIRouter(tags=["marketplace"])


@router.get("/marketplace/packages")
async def list_packages(user: User = Depends(get_current_user)):
    """Каталог integration-пакетов (filesystem packages/marketplace)."""
    items = reg.list_packages(include_examples=settings.marketplace_show_examples)
    return {"items": items, "count": len(items)}


@router.get("/marketplace/packages/{slug}")
async def get_package(slug: str, user: User = Depends(get_current_user)):
    pkg = reg.get_package(slug)
    if not pkg:
        raise HTTPException(404, "Package not found")
    # strip internal _path for response
    public = {k: v for k, v in pkg.items() if not k.startswith("_")}
    return public


class ManifestValidateIn(BaseModel):
    manifest: dict[str, Any] = Field(default_factory=dict)


@router.post("/marketplace/validate")
async def validate_manifest(
    body: ManifestValidateIn,
    user: User = Depends(get_current_user),
):
    return reg.validate_package_dict(body.manifest or {})
