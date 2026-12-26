"""Alembic environment for online and offline schema migrations."""

from logging.config import fileConfig

from alembic import context

from chess_tracker.config import get_settings
from chess_tracker.database import make_engine
from chess_tracker.models import Base

config = context.config
if config.get_main_option("sqlalchemy.url") == "sqlite:///./data/chess_tracker.db":
    config.set_main_option("sqlalchemy.url", get_settings().database_url)
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Generate SQL without opening a database connection."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Apply migrations to the configured database."""
    database_url = config.get_main_option("sqlalchemy.url")
    assert database_url is not None
    connectable = make_engine(database_url, allow_demo=bool(config.attributes.get("allow_demo")))
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
