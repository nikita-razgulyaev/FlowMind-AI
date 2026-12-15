"""Stage 3/4: workflow_test_cases for Testing Engine.

Revision ID: 0010
Revises: 0009
"""
from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_test_cases",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("workflow_id", sa.Integer(), sa.ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False, server_default="Test case"),
        sa.Column("description", sa.Text(), server_default=""),
        sa.Column("trigger_data", sa.JSON(), nullable=True),
        sa.Column("mocks", sa.JSON(), nullable=True),
        sa.Column("assertions", sa.JSON(), nullable=True),
        sa.Column("last_result", sa.JSON(), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_workflow_test_cases_workflow_id", "workflow_test_cases", ["workflow_id"])


def downgrade() -> None:
    op.drop_index("ix_workflow_test_cases_workflow_id", table_name="workflow_test_cases")
    op.drop_table("workflow_test_cases")
