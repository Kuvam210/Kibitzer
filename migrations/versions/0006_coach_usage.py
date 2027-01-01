"""Track the coach's paid request reservations by UTC day."""

import sqlalchemy as sa
from alembic import op

revision = "0006_coach_usage"
down_revision = "0005_analysis_v2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "coach_usage",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("request_day", sa.String(10), nullable=False),
        sa.Column("reserved_microusd", sa.Integer(), nullable=False),
    )
    op.create_index("ix_coach_usage_request_day", "coach_usage", ["request_day"])


def downgrade() -> None:
    op.drop_index("ix_coach_usage_request_day", table_name="coach_usage")
    op.drop_table("coach_usage")
