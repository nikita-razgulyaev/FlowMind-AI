"""totp recovery codes"""

from alembic import op
import sqlalchemy as sa

revision = "0013_totp_recovery"
down_revision = "0012_user_totp"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("totp_recovery_codes", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("totp_recovery_codes")
