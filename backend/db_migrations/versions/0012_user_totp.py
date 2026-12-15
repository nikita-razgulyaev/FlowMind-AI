"""user TOTP 2FA fields"""

from alembic import op
import sqlalchemy as sa

revision = "0012_user_totp"
down_revision = "0011_schedules_worker"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("totp_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")))
        batch.add_column(sa.Column("totp_secret", sa.String(512), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("totp_secret")
        batch.drop_column("totp_enabled")
