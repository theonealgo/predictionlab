"""Read-only access to the main predictions database."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent


def main_db_path() -> str:
    explicit = (
        os.environ.get("AI_RESEARCH_DB_PATH")
        or os.environ.get("DATABASE_PATH")
        or os.environ.get("LADDER_MAIN_DB_PATH")
        or os.environ.get("DOGS_MAIN_DB_PATH")
        or ""
    ).strip()
    if explicit:
        return explicit
    if Path("/data/sports_predictions_original.db").is_file():
        return "/data/sports_predictions_original.db"
    return str(_ROOT / "sports_predictions_original.db")


def connect_ro(path: str | None = None) -> sqlite3.Connection:
    db = path or main_db_path()
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn
