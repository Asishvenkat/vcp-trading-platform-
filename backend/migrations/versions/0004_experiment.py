"""Append-only research results."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.create_table(
        "experiment",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "owner",
            sa.String(64),
            sa.ForeignKey("signal_hub.owner"),
            nullable=False,
            index=True,
        ),
        sa.Column("kind", sa.String(24), nullable=False, index=True),
        sa.Column("stamp", sa.String(40), nullable=False),
        sa.Column("body", sa.JSON, nullable=False),
    )


def downgrade():
    op.drop_table("experiment")
