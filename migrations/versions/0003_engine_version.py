"""Record engine version in analysis cache identity."""

import sqlalchemy as sa
from alembic import op

revision = "0003_engine_version"
down_revision = "0002_analysis"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("game_analyses") as batch:
        batch.add_column(
            sa.Column(
                "engine_version", sa.String(length=50), nullable=False, server_default="unknown"
            )
        )
        batch.drop_constraint("uq_analysis_game_engine_depth", type_="unique")
        batch.create_unique_constraint(
            "uq_analysis_game_engine_version_depth",
            ["game_id", "engine_name", "engine_version", "depth"],
        )


def downgrade() -> None:
    with op.batch_alter_table("game_analyses") as batch:
        batch.drop_constraint("uq_analysis_game_engine_version_depth", type_="unique")
        batch.drop_column("engine_version")
        batch.create_unique_constraint(
            "uq_analysis_game_engine_depth", ["game_id", "engine_name", "depth"]
        )
