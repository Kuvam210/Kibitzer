"""Create game storage and sync cursor tables."""

import sqlalchemy as sa
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "games",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("platform", sa.String(length=20), nullable=False),
        sa.Column("external_id", sa.String(length=100), nullable=False),
        sa.Column("username", sa.String(length=100), nullable=False),
        sa.Column("raw_pgn", sa.Text(), nullable=False),
        sa.Column("result", sa.String(length=10), nullable=False),
        sa.Column("user_color", sa.String(length=10), nullable=False),
        sa.Column("played_date", sa.String(length=10)),
        sa.Column("utc_time", sa.String(length=8)),
        sa.Column("white", sa.String(length=100), nullable=False),
        sa.Column("black", sa.String(length=100), nullable=False),
        sa.Column("white_rating", sa.Integer()),
        sa.Column("black_rating", sa.Integer()),
        sa.Column("time_control", sa.String(length=40)),
        sa.Column("opening", sa.String(length=200)),
        sa.Column("moves_san", sa.JSON(), nullable=False),
        sa.Column("clocks_seconds", sa.JSON(), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("platform", "external_id", name="uq_games_platform_external_id"),
    )
    op.create_table(
        "import_cursors",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("platform", sa.String(length=20), nullable=False),
        sa.Column("username", sa.String(length=100), nullable=False),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("platform", "username", name="uq_import_cursors_platform_username"),
    )
    op.create_table(
        "archive_states",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("platform", sa.String(length=20), nullable=False),
        sa.Column("username", sa.String(length=100), nullable=False),
        sa.Column("archive_url", sa.String(length=300), nullable=False),
        sa.Column("etag", sa.String(length=200)),
        sa.Column("last_modified", sa.String(length=100)),
        sa.UniqueConstraint(
            "platform", "username", "archive_url", name="uq_archive_states_account_archive"
        ),
    )
    op.execute(
        "CREATE TRIGGER prevent_raw_pgn_update BEFORE UPDATE OF raw_pgn ON games "
        "BEGIN SELECT RAISE(ABORT, 'raw imported PGN is immutable'); END"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS prevent_raw_pgn_update")
    op.drop_table("archive_states")
    op.drop_table("import_cursors")
    op.drop_table("games")
