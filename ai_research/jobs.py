"""Background research jobs (daemon threads)."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

from . import orchestrator
from . import store

logger = logging.getLogger("ai_research.jobs")

_LOCK = threading.Lock()
_ACTIVE = 0
_MAX_ACTIVE = 2


def start_job(payload: dict[str, Any]) -> str:
    """Queue a research run; returns job_id (same as run_id)."""
    global _ACTIVE
    job_id = store.new_run_id()
    store.write_job(job_id, {
        "job_id": job_id,
        "status": "queued",
        "created_at": time.time(),
        "payload": payload,
    })

    def _worker():
        global _ACTIVE
        with _LOCK:
            if _ACTIVE >= _MAX_ACTIVE:
                store.write_job(job_id, {
                    "job_id": job_id,
                    "status": "error",
                    "error": "Too many research jobs running; try again shortly.",
                    "created_at": time.time(),
                })
                return
            _ACTIVE += 1
        try:
            store.write_job(job_id, {
                "job_id": job_id,
                "status": "running",
                "started_at": time.time(),
                "payload": payload,
            })
            result = orchestrator.run_research(
                message=payload.get("message") or "",
                intent=payload.get("intent"),
                sport=payload.get("sport"),
                game_id=payload.get("game_id"),
                away_team=payload.get("away_team"),
                home_team=payload.get("home_team"),
                run_id=job_id,
            )
            store.write_job(job_id, {
                "job_id": job_id,
                "status": "done" if result.get("ok") else "error",
                "finished_at": time.time(),
                "result": result,
                "error": result.get("error"),
            })
        except Exception as exc:
            logger.exception("research job %s failed", job_id)
            store.write_job(job_id, {
                "job_id": job_id,
                "status": "error",
                "finished_at": time.time(),
                "error": str(exc),
            })
        finally:
            with _LOCK:
                _ACTIVE = max(0, _ACTIVE - 1)

    threading.Thread(target=_worker, name=f"ai-research-{job_id}", daemon=True).start()
    return job_id


def job_status(job_id: str) -> dict[str, Any] | None:
    return store.read_job(job_id)
