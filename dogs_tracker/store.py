"""Own SQLite for Dogs selections — never writes the predictions database."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent

SCHEMA = """
CREATE TABLE IF NOT EXISTS dog_picks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sport TEXT NOT NULL,
    game_id TEXT NOT NULL,
    game_date TEXT NOT NULL,
    home_team TEXT NOT NULL,
    away_team TEXT NOT NULL,
    model_id TEXT NOT NULL,
    model_name TEXT NOT NULL,
    market TEXT NOT NULL,          -- moneyline | spread | total
    pick_side TEXT NOT NULL,       -- HOME | AWAY | OVER | UNDER
    line REAL,                     -- spread for picked side, or total line
    selection TEXT NOT NULL,       -- human label
    american_odds INTEGER,         -- NULL = unavailable (not fabricated)
    odds_source TEXT,              -- lock_card | price_snapshots | betting_lines | none
    stake_cents INTEGER NOT NULL DEFAULT 10000,
    result TEXT NOT NULL DEFAULT 'pending',  -- pending | win | loss | push
    profit_cents INTEGER,
    home_score INTEGER,
    away_score INTEGER,
    selected_at TEXT NOT NULL,
    settled_at TEXT,
    UNIQUE(sport, game_id, model_id, market, pick_side, line)
);
CREATE INDEX IF NOT EXISTS dog_picks_day ON dog_picks(game_date);
CREATE INDEX IF NOT EXISTS dog_picks_sport ON dog_picks(sport);
CREATE INDEX IF NOT EXISTS dog_picks_model ON dog_picks(model_id);
CREATE INDEX IF NOT EXISTS dog_picks_market ON dog_picks(market);
"""


def db_path() -> str:
    explicit = (os.environ.get("DOGS_DB_PATH") or "").strip()
    if explicit:
        return explicit
    if os.path.isdir("/data"):
        return "/data/dogs.db"
    return str(_ROOT / "data" / "dogs.db")


def connect(path: str | None = None) -> sqlite3.Connection:
    path = path or db_path()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.Error:
        pass
    conn.executescript(SCHEMA)
    return conn


@contextmanager
def session(path: str | None = None):
    conn = connect(path)
    try:
        yield conn
    finally:
        conn.close()
