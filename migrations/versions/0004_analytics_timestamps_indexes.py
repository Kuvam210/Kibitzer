"""Store UTC game timestamps and index dashboard filters."""

from __future__ import annotations

from datetime import UTC, date, datetime, time

import sqlalchemy as sa
from alembic import op

revision = "0004_analytics_timestamps_indexes"
down_revision = "0003_engine_version"
branch_labels = None
depends_on = None


def _parse_utc(date_value: str | None, time_value: str | None) -> datetime | None:
    if not date_value or not time_value:
        return None
    try:
        parsed_date = date.fromisoformat(date_value.replace(".", "-"))
        parsed_time = time.fromisoformat(time_value)
    except ValueError:
        return None
    return datetime.combine(parsed_date, parsed_time, tzinfo=UTC)


def upgrade() -> None:
    op.add_column("games", sa.Column("played_at_utc", sa.DateTime(timezone=True)))
    connection = op.get_bind()
    rows = connection.execute(sa.text("SELECT id, played_date, utc_time FROM games")).mappings()
    for row in rows:
        timestamp = _parse_utc(row["played_date"], row["utc_time"])
        if timestamp is not None:
            statement = sa.text(
                "UPDATE games SET played_at_utc = :timestamp WHERE id = :id"
            ).bindparams(sa.bindparam("timestamp", type_=sa.DateTime(timezone=True)))
            connection.execute(
                statement,
                {"timestamp": timestamp, "id": row["id"]},
            )

    op.create_index("ix_games_played_at_utc", "games", ["played_at_utc"])
    op.create_index("ix_games_platform", "games", ["platform"])
    op.create_index("ix_games_time_control", "games", ["time_control"])
    op.create_index("ix_games_user_color", "games", ["user_color"])
    op.create_index("ix_games_platform_played_at_utc", "games", ["platform", "played_at_utc"])
    op.create_index(
        "ix_games_time_control_played_at_utc", "games", ["time_control", "played_at_utc"]
    )
    op.create_index("ix_games_user_color_played_at_utc", "games", ["user_color", "played_at_utc"])
    op.create_index("ix_games_opening", "games", ["opening"])


def downgrade() -> None:
    op.drop_index("ix_games_opening", table_name="games")
    op.drop_index("ix_games_user_color_played_at_utc", table_name="games")
    op.drop_index("ix_games_time_control_played_at_utc", table_name="games")
    op.drop_index("ix_games_platform_played_at_utc", table_name="games")
    op.drop_index("ix_games_user_color", table_name="games")
    op.drop_index("ix_games_time_control", table_name="games")
    op.drop_index("ix_games_platform", table_name="games")
    op.drop_index("ix_games_played_at_utc", table_name="games")
    op.drop_column("games", "played_at_utc")
