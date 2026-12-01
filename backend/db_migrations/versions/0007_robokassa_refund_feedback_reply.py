"""Робокасса: поля возврата платежа и ответа на feedback.

Revision ID: 0007
Revises: 0006
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("refunded_amount", sa.Integer(), server_default="0", nullable=False))
    op.add_column("payments", sa.Column("refunded_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("feedback", sa.Column("reply_text", sa.Text(), server_default="", nullable=True))
    op.add_column("feedback", sa.Column("replied_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("feedback", sa.Column("replied_by", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("feedback", "replied_by")
    op.drop_column("feedback", "replied_at")
    op.drop_column("feedback", "reply_text")
    op.drop_column("payments", "refunded_at")
    op.drop_column("payments", "refunded_amount")
