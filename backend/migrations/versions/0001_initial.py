"""Single operator paper ledger, expiring sessions and market history."""

from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None


def upgrade():
    op.create_table(
        "desk",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("body", sa.JSON, nullable=False),
    )
    op.create_table(
        "login_session",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("expires", sa.Float(53), nullable=False),
        sa.Column("identity", sa.String(64), nullable=False),
    )
    op.create_table(
        "instrument",
        sa.Column("symbol", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("sector", sa.String(100), nullable=False),
    )
    op.create_table(
        "candle",
        sa.Column("symbol", sa.String(32), primary_key=True),
        sa.Column("resolution", sa.String(8), primary_key=True),
        sa.Column("stamp", sa.String(24), primary_key=True),
        sa.Column("data", sa.JSON, nullable=False),
    )


def downgrade():
    for name in ("candle", "instrument", "login_session", "desk"):
        op.drop_table(name)
