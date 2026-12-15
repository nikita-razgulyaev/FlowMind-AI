"""Stage 3: variables (org/workspace/project), control-flow prep.

Revision ID: 0009
Revises: 0008
"""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "variables",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("organization_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True),
        sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=True),
        sa.Column("scope", sa.String(length=20), nullable=False),
        sa.Column("key", sa.String(length=120), nullable=False),
        sa.Column("value", sa.JSON(), nullable=True),
        sa.Column("is_secret", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("description", sa.Text(), server_default=""),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("organization_id", "workspace_id", "project_id", "key", name="uq_variable_scope_key"),
    )
    op.create_index("ix_variables_organization_id", "variables", ["organization_id"])
    op.create_index("ix_variables_workspace_id", "variables", ["workspace_id"])
    op.create_index("ix_variables_project_id", "variables", ["project_id"])
    op.create_index("ix_variables_scope_key", "variables", ["scope", "key"])


def downgrade() -> None:
    op.drop_index("ix_variables_scope_key", table_name="variables")
    op.drop_index("ix_variables_project_id", table_name="variables")
    op.drop_index("ix_variables_workspace_id", table_name="variables")
    op.drop_index("ix_variables_organization_id", table_name="variables")
    op.drop_table("variables")
