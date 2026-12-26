"""Add analysis schema v2 columns for MultiPV, refutation lines, and mate distance."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005_analysis_v2"
down_revision = "0004_analytics_timestamps_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "game_analyses",
        sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "move_analyses",
        sa.Column("multipv_lines", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "move_analyses",
        sa.Column("refutation_line_uci", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.add_column("move_analyses", sa.Column("mate_before", sa.Integer(), nullable=True))
    op.add_column("move_analyses", sa.Column("mate_after", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("move_analyses", "mate_after")
    op.drop_column("move_analyses", "mate_before")
    op.drop_column("move_analyses", "refutation_line_uci")
    op.drop_column("move_analyses", "multipv_lines")
    op.drop_column("game_analyses", "schema_version")
