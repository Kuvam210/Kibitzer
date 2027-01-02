"""Persist Groq request limits and accepted proposals."""

import sqlalchemy as sa
from alembic import op

revision = "0007_groq_coach"
down_revision = "0006_coach_usage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "coach_groq_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("requested_ms", sa.BigInteger(), nullable=False),
        sa.Column("tokens", sa.Integer(), nullable=False),
        sa.Column("cooldown_until_ms", sa.BigInteger(), nullable=False, server_default="0"),
    )
    op.create_index("ix_coach_groq_requests_requested_ms", "coach_groq_requests", ["requested_ms"])
    op.create_table(
        "coach_groq_answers",
        sa.Column("cache_key", sa.String(64), primary_key=True),
        sa.Column("proposal", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("coach_groq_answers")
    op.drop_index("ix_coach_groq_requests_requested_ms", table_name="coach_groq_requests")
    op.drop_table("coach_groq_requests")
