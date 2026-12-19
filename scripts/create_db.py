"""Create the PostgreSQL database named in DATABASE_URL if it does not exist.

Usage (from the project root, after filling in .env):

    .venv\\Scripts\\python scripts/create_db.py
"""

import sys
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def split_database_url(database_url: str) -> tuple[URL, str]:
    """Return (URL of the server's maintenance database, target database name)."""
    url = make_url(database_url)
    if not url.database:
        raise ValueError("DATABASE_URL has no database name")
    return url.set(database="postgres"), url.database


def create_database(database_url: str) -> bool:
    """Create the database if missing. Return True if it was created."""
    admin_url, name = split_database_url(database_url)
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": name}
            ).scalar()
            if exists:
                return False
            quoted = conn.dialect.identifier_preparer.quote(name)
            conn.execute(text(f"CREATE DATABASE {quoted}"))
            return True
    finally:
        engine.dispose()


def main() -> int:
    from app.config import get_settings

    database_url = get_settings().database_url
    _, name = split_database_url(database_url)
    try:
        created = create_database(database_url)
    except Exception as exc:  # noqa: BLE001 - report any connection problem plainly
        print(f"Could not create database {name!r}: {exc}", file=sys.stderr)
        return 1
    print(f"Created database {name!r}." if created else f"Database {name!r} already exists.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
