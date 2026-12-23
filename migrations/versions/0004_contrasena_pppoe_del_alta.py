"""contraseña pppoe del alta."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("secret_encrypted", sa.String()))


def downgrade() -> None:
    op.drop_column("jobs", "secret_encrypted")
