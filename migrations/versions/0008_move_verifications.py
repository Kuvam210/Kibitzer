"""Store separate verification evidence for flagged moves."""

import sqlalchemy as sa
from alembic import op

revision = "0008_move_verifications"
down_revision = "0007_groq_coach"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "move_verifications",
        sa.Column("move_id", sa.Integer(), nullable=False),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("engine_name", sa.String(100), nullable=False),
        sa.Column("engine_version", sa.String(50), nullable=False),
        sa.Column("hash_mb", sa.Integer(), nullable=False),
        sa.Column("threads", sa.Integer(), nullable=False),
        sa.Column("preferred_uci", sa.String(10)),
        sa.Column("played_uci", sa.String(10), nullable=False),
        sa.Column("checks", sa.JSON(), nullable=False),
        sa.Column(
            "checked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "status IN ('confirmed', 'unstable')", name="ck_move_verification_status"
        ),
        sa.ForeignKeyConstraint(["move_id"], ["move_analyses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("move_id", "policy_version"),
    )
    op.create_index(
        "ix_move_verifications_policy_status", "move_verifications", ["policy_version", "status"]
    )


def downgrade() -> None:
    op.drop_index("ix_move_verifications_policy_status", table_name="move_verifications")
    op.drop_table("move_verifications")
