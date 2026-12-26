"""Identify the separate SQLite database reserved for fictional demo data."""

from contextlib import closing
from pathlib import Path
from sqlite3 import Error, connect
from urllib.parse import unquote, urlsplit

from sqlalchemy.engine import make_url

DEMO_APPLICATION_ID = 0x4B44454D


def demo_database_path() -> Path:
    """Keep demo data separate from the configured personal database."""
    return Path.cwd() / "data" / "demo" / "chess_tracker_demo.db"


def demo_database_url() -> str:
    return f"sqlite:///{demo_database_path().resolve().as_posix()}"


def demo_database_ro_url() -> str:
    """Return a SQLite URI URL that enforces read-only access at the SQLite layer."""
    return f"sqlite:///{demo_database_path().resolve().as_uri()}?mode=ro&uri=true"


def sqlite_path(database_url: str) -> Path | None:
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        return None
    database = url.database
    if database.startswith("file:"):
        # SQLAlchemy's SQLite URL parser may leave file:///C:/... as
        # file:///C:/..., or collapse it to file:/C:/.... Handle both forms.
        parsed = urlsplit(database)
        if parsed.netloc not in {"", "localhost"}:
            return None
        raw_path = unquote(parsed.path)
        if not raw_path and database.startswith("file:"):
            raw_path = unquote(database.removeprefix("file:"))
        if not raw_path or raw_path == ":memory:":
            return None
        if (
            len(raw_path) >= 3
            and raw_path[0] == "/"
            and raw_path[1].isalpha()
            and raw_path[2] == ":"
        ):
            raw_path = raw_path[1:]
        return Path(raw_path).resolve()
    return Path(database).resolve()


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
