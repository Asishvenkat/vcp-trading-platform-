"""Corporate action register for incremental adjustments."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    op.add_column(
        "instrument", sa.Column("actions", sa.JSON, nullable=False, server_default="{}")
    )


def downgrade():
    op.drop_column("instrument", "actions")
