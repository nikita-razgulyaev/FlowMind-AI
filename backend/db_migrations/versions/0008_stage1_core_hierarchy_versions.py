"""Stage 1: Organization/Workspace/Project hierarchy, WorkflowVersion, NodeExecution, Outbox.

Revision ID: 0008
Revises: 0007
"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── Hierarchy ──────────────────────────────────────────────
    op.create_table(
        "organizations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=180), nullable=False),
        sa.Column("description", sa.Text(), server_default=""),
        sa.Column("status", sa.String(length=20), server_default="active", nullable=False),
        sa.Column("settings", sa.JSON(), server_default="{}"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_organizations_slug", "organizations", ["slug"], unique=True)

    op.create_table(
        "organization_memberships",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("organization_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(length=30), server_default="owner", nullable=False),
        sa.Column("status", sa.String(length=20), server_default="active", nullable=False),
        sa.Column("invited_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("organization_id", "user_id", name="uq_org_membership"),
    )
    op.create_index("ix_organization_memberships_organization_id", "organization_memberships", ["organization_id"])
    op.create_index("ix_organization_memberships_user_id", "organization_memberships", ["user_id"])

    op.create_table(
        "workspaces",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("organization_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), server_default=""),
        sa.Column("status", sa.String(length=20), server_default="active", nullable=False),
        sa.Column("settings", sa.JSON(), server_default="{}"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("organization_id", "slug", name="uq_workspace_slug"),
    )
    op.create_index("ix_workspaces_organization_id", "workspaces", ["organization_id"])

    op.create_table(
        "projects",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("organization_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), server_default=""),
        sa.Column("category", sa.String(length=80), server_default=""),
        sa.Column("status", sa.String(length=20), server_default="active", nullable=False),
        sa.Column("settings", sa.JSON(), server_default="{}"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("workspace_id", "slug", name="uq_project_slug"),
    )
    op.create_index("ix_projects_organization_id", "projects", ["organization_id"])
    op.create_index("ix_projects_workspace_id", "projects", ["workspace_id"])

    # ── WorkflowVersion ────────────────────────────────────────
    op.create_table(
        "workflow_versions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("workflow_id", sa.Integer(), sa.ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(length=20), server_default="draft", nullable=False),
        sa.Column("name", sa.String(), server_default=""),
        sa.Column("description", sa.Text(), server_default=""),
        sa.Column("nodes", sa.JSON(), server_default="[]"),
        sa.Column("edges", sa.JSON(), server_default="[]"),
        sa.Column("definition", sa.JSON(), server_default="{}"),
        sa.Column("plan_hash", sa.String(length=64), nullable=True),
        sa.Column("is_ai", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("has_telegram_trigger", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("workflow_id", "version_number", name="uq_workflow_version_num"),
    )
    op.create_index("ix_workflow_versions_workflow_id", "workflow_versions", ["workflow_id"])
    op.create_index("ix_workflow_versions_status", "workflow_versions", ["workflow_id", "status"])

    # ── Extend workflows ───────────────────────────────────────
    with op.batch_alter_table("workflows") as batch:
        batch.add_column(sa.Column("project_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("organization_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("draft_version_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("published_version_id", sa.String(length=36), nullable=True))
    op.create_index("ix_workflows_project_id", "workflows", ["project_id"])
    op.create_index("ix_workflows_organization_id", "workflows", ["organization_id"])

    # ── Extend executions ──────────────────────────────────────
    with op.batch_alter_table("executions") as batch:
        batch.add_column(sa.Column("workflow_version_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("organization_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("project_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("correlation_id", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("parent_execution_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_executions_workflow_version_id", "executions", ["workflow_version_id"])
    op.create_index("ix_executions_organization_id", "executions", ["organization_id"])
    op.create_index("ix_executions_correlation_id", "executions", ["correlation_id"])

    # ── NodeExecution + Attempt ────────────────────────────────
    op.create_table(
        "node_executions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("execution_id", sa.Integer(), sa.ForeignKey("executions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("node_id", sa.String(length=120), nullable=False),
        sa.Column("iteration_path", sa.String(length=255), server_default=""),
        sa.Column("branch_id", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=30), server_default="pending"),
        sa.Column("input_data", sa.JSON(), nullable=True),
        sa.Column("output_data", sa.JSON(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("error_details", sa.JSON(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_node_executions_execution_id", "node_executions", ["execution_id"])
    op.create_index("ix_node_exec_execution_node", "node_executions", ["execution_id", "node_id"])

    op.create_table(
        "node_execution_attempts",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("node_execution_id", sa.String(length=36), sa.ForeignKey("node_executions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("attempt_number", sa.Integer(), server_default="1", nullable=False),
        sa.Column("status", sa.String(length=30), server_default="running"),
        sa.Column("worker_id", sa.String(length=80), nullable=True),
        sa.Column("lease_id", sa.String(length=64), nullable=True),
        sa.Column("input_data", sa.JSON(), nullable=True),
        sa.Column("output_data", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("error_details", sa.JSON(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("resource_usage", sa.JSON(), nullable=True),
    )
    op.create_index("ix_node_execution_attempts_node_execution_id", "node_execution_attempts", ["node_execution_id"])

    # ── Outbox ─────────────────────────────────────────────────
    op.create_table(
        "outbox_events",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("aggregate_type", sa.String(length=60), nullable=False),
        sa.Column("aggregate_id", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=80), nullable=False),
        sa.Column("payload", sa.JSON(), server_default="{}"),
        sa.Column("status", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_outbox_pending", "outbox_events", ["status", "available_at"])

    # ── Connections: optional organization_id ──────────────────
    with op.batch_alter_table("connections") as batch:
        batch.add_column(sa.Column("organization_id", sa.String(length=36), nullable=True))
    op.create_index("ix_connections_organization_id", "connections", ["organization_id"])


def downgrade() -> None:
    op.drop_index("ix_connections_organization_id", table_name="connections")
    with op.batch_alter_table("connections") as batch:
        batch.drop_column("organization_id")

    op.drop_table("outbox_events")
    op.drop_table("node_execution_attempts")
    op.drop_table("node_executions")

    op.drop_index("ix_executions_correlation_id", table_name="executions")
    op.drop_index("ix_executions_organization_id", table_name="executions")
    op.drop_index("ix_executions_workflow_version_id", table_name="executions")
    with op.batch_alter_table("executions") as batch:
        batch.drop_column("created_at")
        batch.drop_column("cancel_requested_at")
        batch.drop_column("parent_execution_id")
        batch.drop_column("correlation_id")
        batch.drop_column("project_id")
        batch.drop_column("organization_id")
        batch.drop_column("workflow_version_id")

    op.drop_index("ix_workflows_organization_id", table_name="workflows")
    op.drop_index("ix_workflows_project_id", table_name="workflows")
    with op.batch_alter_table("workflows") as batch:
        batch.drop_column("published_version_id")
        batch.drop_column("draft_version_id")
        batch.drop_column("updated_at")
        batch.drop_column("organization_id")
        batch.drop_column("project_id")

    op.drop_table("workflow_versions")
    op.drop_table("projects")
    op.drop_table("workspaces")
    op.drop_table("organization_memberships")
    op.drop_table("organizations")
