"""Тихая иерархия Organization → Workspace → Project.

При регистрации / первом входе создаётся личная организация.
Существующие пользователи и Workflow мигрируются автоматически.
"""
from __future__ import annotations

import logging
import re
from typing import Optional, Tuple

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import (
    Organization,
    OrganizationMembership,
    Project,
    User,
    Workflow,
    WorkflowVersion,
    new_uuid,
    utcnow,
)

log = logging.getLogger("flowmind.hierarchy")


def _slugify(text: str, fallback: str = "workspace") -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"[^a-z0-9а-яё\-_]+", "-", text, flags=re.IGNORECASE)
    text = re.sub(r"-+", "-", text).strip("-")
    return (text[:80] or fallback)


async def ensure_personal_hierarchy(
    db: AsyncSession,
    user: User,
    *,
    commit: bool = False,
) -> Tuple[Organization, "Workspace", Project]:
    """Возвращает (или создаёт) личную Organization + Workspace + Project пользователя."""
    from ..models import Workspace  # local import to avoid circular at module level

    # Ищем существующее членство
    membership = (
        await db.execute(
            select(OrganizationMembership)
            .where(
                OrganizationMembership.user_id == user.id,
                OrganizationMembership.status == "active",
            )
            .limit(1)
        )
    ).scalar_one_or_none()

    if membership:
        org = await db.get(Organization, membership.organization_id)
        if org:
            ws = (
                await db.execute(
                    select(Workspace)
                    .where(Workspace.organization_id == org.id, Workspace.status == "active")
                    .order_by(Workspace.created_at)
                    .limit(1)
                )
            ).scalar_one_or_none()
            if ws:
                project = (
                    await db.execute(
                        select(Project)
                        .where(Project.workspace_id == ws.id, Project.status == "active")
                        .order_by(Project.created_at)
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if project:
                    return org, ws, project

    # Создаём новую иерархию
    display = (user.name or user.email or f"user-{user.id}").strip()
    org_slug = _slugify(f"personal-{user.id}", f"org-{user.id}")
    org = Organization(
        id=new_uuid(),
        slug=org_slug,
        name=f"{display}'s Organization" if display else "Personal Organization",
        description="Personal organization (auto-created)",
        status="active",
        created_by=user.id,
    )
    db.add(org)
    await db.flush()

    membership = OrganizationMembership(
        id=new_uuid(),
        organization_id=org.id,
        user_id=user.id,
        role="owner",
        status="active",
        joined_at=utcnow(),
    )
    db.add(membership)

    ws = Workspace(
        id=new_uuid(),
        organization_id=org.id,
        name="Personal Workspace",
        slug="personal",
        description="",
        status="active",
        created_by=user.id,
    )
    db.add(ws)
    await db.flush()

    project = Project(
        id=new_uuid(),
        organization_id=org.id,
        workspace_id=ws.id,
        name="Default Project",
        slug="default",
        description="",
        status="active",
        created_by=user.id,
    )
    db.add(project)
    await db.flush()

    log.info(
        "Created personal hierarchy for user %s: org=%s workspace=%s project=%s",
        user.id, org.id, ws.id, project.id,
    )

    if commit:
        await db.commit()
    return org, ws, project


async def migrate_user_workflows_to_project(
    db: AsyncSession,
    user: User,
    project: Project,
) -> int:
    """Привязывает существующие Workflow пользователя к project и создаёт начальные версии."""
    result = await db.execute(
        select(Workflow).where(
            Workflow.user_id == user.id,
            Workflow.project_id.is_(None),
        )
    )
    workflows = result.scalars().all()
    count = 0
    for wf in workflows:
        wf.project_id = project.id
        wf.organization_id = project.organization_id

        # Создаём draft-версию из текущих nodes/edges, если версий ещё нет
        existing_version = (
            await db.execute(
                select(WorkflowVersion)
                .where(WorkflowVersion.workflow_id == wf.id)
                .limit(1)
            )
        ).scalar_one_or_none()

        if existing_version is None:
            version = WorkflowVersion(
                id=new_uuid(),
                workflow_id=wf.id,
                version_number=1,
                status="published" if wf.is_active else "draft",
                name=wf.name or "",
                description=wf.description or "",
                nodes=wf.nodes or [],
                edges=wf.edges or [],
                definition={"nodes": wf.nodes or [], "edges": wf.edges or []},
                is_ai=bool(wf.is_ai),
                has_telegram_trigger=bool(wf.has_telegram_trigger),
                created_by=user.id,
                published_at=utcnow() if wf.is_active else None,
            )
            db.add(version)
            await db.flush()
            if wf.is_active:
                wf.published_version_id = version.id
            else:
                wf.draft_version_id = version.id
            count += 1
        else:
            if not wf.draft_version_id and not wf.published_version_id:
                if existing_version.status == "published":
                    wf.published_version_id = existing_version.id
                else:
                    wf.draft_version_id = existing_version.id

    if count:
        log.info("Migrated %s workflows for user %s to project %s", count, user.id, project.id)
    return count


async def ensure_user_hierarchy_and_migrate(db: AsyncSession, user: User) -> None:
    """Полный цикл: создать иерархию (если нужно) и мигрировать Workflow."""
    org, ws, project = await ensure_personal_hierarchy(db, user)
    await migrate_user_workflows_to_project(db, user, project)
