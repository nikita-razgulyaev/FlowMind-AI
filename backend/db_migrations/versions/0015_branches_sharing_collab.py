"""Ветки и коммиты, доступ по ссылке, совместная работа"""

from alembic import op
import sqlalchemy as sa

revision = "0015_branches_sharing_collab"
down_revision = "0014_totp_last_step"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("workflows") as batch:
        batch.add_column(sa.Column("current_branch_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("public_id", sa.String(16), nullable=True))
        batch.add_column(sa.Column("visibility", sa.String(10), nullable=False, server_default="private"))
        batch.add_column(sa.Column("share_token_hash", sa.String(64), nullable=True))
        batch.add_column(sa.Column("share_token_enc", sa.Text(), nullable=True))
        batch.add_column(sa.Column("forked_from", sa.String(16), nullable=True))
    op.create_index("ix_workflows_public_id", "workflows", ["public_id"], unique=True)

    with op.batch_alter_table("workflow_versions") as batch:
        batch.add_column(sa.Column("message", sa.Text(), nullable=True))
        batch.add_column(sa.Column("parent_version_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("branch_id", sa.String(36), nullable=True))

    op.create_table(
        "workflow_branches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workflow_id", sa.Integer(), sa.ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("head_version_id", sa.String(36), nullable=True),
        sa.Column("draft_version_id", sa.String(36), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("workflow_id", "name", name="uq_workflow_branch_name"),
    )
    op.create_index("ix_workflow_branches_workflow_id", "workflow_branches", ["workflow_id"])

    op.create_table(
        "workflow_collaborators",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workflow_id", sa.Integer(), sa.ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(16), nullable=False, server_default="editor"),
        sa.Column("added_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("workflow_id", "user_id", name="uq_workflow_collaborator"),
    )
    op.create_index("ix_workflow_collaborators_workflow_id", "workflow_collaborators", ["workflow_id"])
    op.create_index("ix_workflow_collaborators_user_id", "workflow_collaborators", ["user_id"])

    op.create_table(
        "workflow_access_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workflow_id", sa.Integer(), sa.ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.Integer(), nullable=True),
    )
    op.create_index("ix_workflow_access_requests_workflow_id", "workflow_access_requests", ["workflow_id"])
    op.create_index("ix_workflow_access_requests_user_id", "workflow_access_requests", ["user_id"])


def downgrade() -> None:
    op.drop_table("workflow_access_requests")
    op.drop_table("workflow_collaborators")
    op.drop_table("workflow_branches")
    with op.batch_alter_table("workflow_versions") as batch:
        batch.drop_column("branch_id")
        batch.drop_column("parent_version_id")
        batch.drop_column("message")
    op.drop_index("ix_workflows_public_id", table_name="workflows")
    with op.batch_alter_table("workflows") as batch:
        for col in ("forked_from", "share_token_enc", "share_token_hash", "visibility", "public_id", "current_branch_id"):
            batch.drop_column(col)
