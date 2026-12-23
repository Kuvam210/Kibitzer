"""Identify the separate SQLite database reserved for fictional demo data."""

from contextlib import closing
from pathlib import Path
from sqlite3 import Error, connect

from sqlalchemy.engine import make_url

DEMO_APPLICATION_ID = 0x4B44454D


def demo_database_path() -> Path:
    """Keep demo data separate from the configured personal database."""
    return Path.cwd() / "data" / "demo" / "chess_tracker_demo.db"


def demo_database_url() -> str:
    return f"sqlite:///{demo_database_path().resolve().as_posix()}"


def sqlite_path(database_url: str) -> Path | None:
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        return None
    return Path(url.database).resolve()


def is_demo_database(path: Path) -> bool:
    """Check the SQLite marker without creating or modifying the file."""
    if not path.is_file():
        return False
    try:
        with closing(connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as connection:
            row = connection.execute("PRAGMA application_id").fetchone()
            return bool(row == (DEMO_APPLICATION_ID,))
    except Error:
        return False


def prepare_demo_database() -> Path:
    """Create a marked file, or refuse to touch an existing unmarked file."""
    path = demo_database_path().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb"):
            pass
    except FileExistsError:
        if not is_demo_database(path):
            raise ValueError("Existing file is not a demo database; refusing to write") from None
    else:
        with closing(connect(path)) as connection:
            connection.execute(f"PRAGMA application_id = {DEMO_APPLICATION_ID}")
    return path
