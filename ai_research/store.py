"""Research history + audit log under .cache/ai_research/."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
_LOCK = threading.Lock()


def cache_dir() -> Path:
    data = Path("/data")
    if data.is_dir():
        return data / ".cache" / "ai_research"
    return _ROOT / ".cache" / "ai_research"


def ensure_dirs() -> Path:
    root = cache_dir()
    (root / "jobs").mkdir(parents=True, exist_ok=True)
    (root / "reports").mkdir(parents=True, exist_ok=True)
    db = root / "research.db"
    with sqlite3.connect(str(db), timeout=15) as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS research_runs (
                   id TEXT PRIMARY KEY,
                   created_at TEXT NOT NULL,
                   intent TEXT NOT NULL,
                   sport TEXT,
                   status TEXT NOT NULL,
                   title TEXT,
                   summary TEXT,
                   report_json TEXT,
                   audit_json TEXT
               )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS audit_steps (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   run_id TEXT NOT NULL,
                   step_index INTEGER NOT NULL,
                   tool_name TEXT NOT NULL,
                   args_json TEXT,
                   source TEXT,
                   ok INTEGER NOT NULL,
                   error TEXT,
                   created_at TEXT NOT NULL
               )"""
        )
        conn.commit()
    return root


def _db() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(str(cache_dir() / "research.db"), timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def new_run_id() -> str:
    return uuid.uuid4().hex[:16]


def save_run(
    run_id: str,
    *,
    intent: str,
    sport: str | None,
    status: str,
    title: str,
    summary: str,
    report: dict[str, Any],
    audit: list[dict[str, Any]],
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with _LOCK:
        with _db() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO research_runs
                   (id, created_at, intent, sport, status, title, summary, report_json, audit_json)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    run_id,
                    now,
                    intent,
                    sport or "",
                    status,
                    title,
                    summary,
                    json.dumps(report, default=str),
                    json.dumps(audit, default=str),
                ),
            )
            conn.execute("DELETE FROM audit_steps WHERE run_id=?", (run_id,))
            for i, step in enumerate(audit):
                conn.execute(
                    """INSERT INTO audit_steps
                       (run_id, step_index, tool_name, args_json, source, ok, error, created_at)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (
                        run_id,
                        i,
                        step.get("tool") or "",
                        json.dumps(step.get("args") or {}, default=str),
                        step.get("source") or "",
                        1 if step.get("ok") else 0,
                        step.get("error") or "",
                        step.get("at") or now,
                    ),
                )
            conn.commit()
        reports = cache_dir() / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        (reports / f"{run_id}.json").write_text(
            json.dumps({"report": report, "audit": audit}, default=str, indent=2),
            encoding="utf-8",
        )


def get_report(run_id: str) -> dict[str, Any] | None:
    path = cache_dir() / "reports" / f"{run_id}.json"
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    with _db() as conn:
        row = conn.execute(
            "SELECT report_json, audit_json, title, summary, intent, sport, status, created_at "
            "FROM research_runs WHERE id=?",
            (run_id,),
        ).fetchone()
    if not row:
        return None
    try:
        report = json.loads(row["report_json"] or "{}")
        audit = json.loads(row["audit_json"] or "[]")
    except Exception:
        report, audit = {}, []
    return {
        "report": report,
        "audit": audit,
        "title": row["title"],
        "summary": row["summary"],
        "intent": row["intent"],
        "sport": row["sport"],
        "status": row["status"],
        "created_at": row["created_at"],
        "id": run_id,
    }


def list_history(limit: int = 30) -> list[dict[str, Any]]:
    lim = max(1, min(int(limit or 30), 100))
    with _db() as conn:
        rows = conn.execute(
            """SELECT id, created_at, intent, sport, status, title, summary
               FROM research_runs ORDER BY created_at DESC LIMIT ?""",
            (lim,),
        ).fetchall()
    return [
        {
            "id": r["id"],
            "created_at": r["created_at"],
            "intent": r["intent"],
            "sport": r["sport"],
            "status": r["status"],
            "title": r["title"],
            "summary": r["summary"],
        }
        for r in rows
    ]


def job_path(job_id: str) -> Path:
    ensure_dirs()
    return cache_dir() / "jobs" / f"{job_id}.json"


def write_job(job_id: str, payload: dict[str, Any]) -> None:
    path = job_path(job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, default=str), encoding="utf-8")
    tmp.replace(path)


def read_job(job_id: str) -> dict[str, Any] | None:
    path = job_path(job_id)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
