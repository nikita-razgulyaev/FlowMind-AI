"""users.totp_last_step — защита от повторного использования TOTP-кода"""

from alembic import op
import sqlalchemy as sa

revision = "0014_totp_last_step"
down_revision = "0013_totp_recovery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("totp_last_step", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("totp_last_step")
