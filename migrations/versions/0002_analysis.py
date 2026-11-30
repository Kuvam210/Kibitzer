"""Add cached game and per-move engine analysis."""

import sqlalchemy as sa
from alembic import op

revision = "0002_analysis"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "game_analyses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "game_id", sa.Integer(), sa.ForeignKey("games.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("engine_name", sa.String(length=100), nullable=False),
        sa.Column("depth", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("white_accuracy", sa.Float()),
        sa.Column("black_accuracy", sa.Float()),
        sa.Column("error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint(
            "game_id", "engine_name", "depth", name="uq_analysis_game_engine_depth"
        ),
    )
    op.create_table(
        "move_analyses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "analysis_id",
            sa.Integer(),
            sa.ForeignKey("game_analyses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("ply", sa.Integer(), nullable=False),
        sa.Column("fen", sa.Text(), nullable=False),
        sa.Column("san", sa.String(length=20), nullable=False),
        sa.Column("uci", sa.String(length=10), nullable=False),
        sa.Column("best_move_uci", sa.String(length=10)),
        sa.Column("best_line_uci", sa.JSON(), nullable=False),
        sa.Column("eval_before_cp", sa.Integer(), nullable=False),
        sa.Column("eval_after_cp", sa.Integer(), nullable=False),
        sa.Column("centipawn_loss", sa.Integer(), nullable=False),
        sa.Column("classification", sa.String(length=20), nullable=False),
        sa.Column("phase", sa.String(length=20), nullable=False),
        sa.Column("critical", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("analysis_id", "ply", name="uq_move_analysis_ply"),
    )


def downgrade() -> None:
    op.drop_table("move_analyses")
    op.drop_table("game_analyses")
