"""Corporate action register for incremental adjustments."""

from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"


def upgrade():
    op.add_column(
        "instrument", sa.Column("actions", sa.JSON, nullable=False, server_default="{}")
    )


def downgrade():
    op.drop_column("instrument", "actions")
