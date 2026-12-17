import os
import sqlite3
from pathlib import Path
from typing import Optional


def get_default_db_path() -> str:
    """
    Returns the database file path.
    Prioritizes the INTERNSHIP_AI_DB_PATH environment variable if set.
    Otherwise defaults to 'backend/app/data/applications.db'.
    """
    env_path = os.getenv("INTERNSHIP_AI_DB_PATH")
    if env_path:
        # If a directory path is in the env var, ensure parent directories exist
        if env_path != ":memory:":
            Path(env_path).parent.mkdir(parents=True, exist_ok=True)
        return env_path

    # Default location: backend/app/data/applications.db
    data_dir = Path(__file__).resolve().parent.parent / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return str(data_dir / "applications.db")


def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """
    Creates and returns a configured sqlite3 Connection.
    Enables foreign keys and uses sqlite3.Row for dictionary-like column access.
    """
    target_path = db_path if db_path is not None else get_default_db_path()

    if target_path != ":memory:":
        Path(target_path).parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(target_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    if target_path != ":memory:":
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
        except sqlite3.OperationalError:
            pass
    return conn

