"""Operator-scoped signal journal and worker state."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    op.create_table(
        "signal_hub",
        sa.Column("owner", sa.String(64), primary_key=True),
        sa.Column("data", sa.JSON, nullable=False),
    )
    op.create_table(
        "signal_record",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "owner",
            sa.String(64),
            sa.ForeignKey("signal_hub.owner"),
            nullable=False,
            index=True,
        ),
        sa.Column("key", sa.String(200), nullable=False),
        sa.Column("source", sa.String(64), nullable=False, index=True),
        sa.Column("data", sa.JSON, nullable=False),
        sa.UniqueConstraint("owner", "key"),
    )


def downgrade():
    op.drop_table("signal_record")
    op.drop_table("signal_hub")
