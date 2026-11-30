"""Wrap in-repo qa/site_checker.py for the AI Research agent (read-only HTTP audit).

Daily default = --quick. Does not start/stop servers. Does not email unless
AI_RESEARCH_CHECKER_EMAIL=1. Never calls site_checker.main() (avoids local backup).
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from argparse import Namespace
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from . import store

logger = logging.getLogger("ai_research.site_checker")

_RUN_LOCK = threading.Lock()
_RUNNING = False


def _base_url(override: str | None = None) -> str:
    return (
        (override or "").strip()
        or os.environ.get("AI_RESEARCH_BASE_URL", "").strip()
        or os.environ.get("AUDIT_BASE_URL", "").strip()
        or "http://127.0.0.1:5122"
    ).rstrip("/")


def _outdir() -> Path:
    d = store.cache_dir() / "site_checker"
    d.mkdir(parents=True, exist_ok=True)
    return d


def latest_path() -> Path:
    return _outdir() / "latest.json"


def daily_stamp_path() -> Path:
    return _outdir() / "last_daily.json"


def _args_for_mode(mode: str) -> Namespace:
    mode = (mode or "quick").strip().lower()
    return Namespace(
        email=False,
        screenshots=False,
        full=(mode == "full"),
        quick=(mode == "quick"),
        ship=(mode == "ship"),
        chrome=(mode == "chrome"),
        pagespeed=(mode == "pagespeed"),
        ux_perf=(mode == "ux_perf"),
        url=None,
        preflight=False,
    )


def _summarize(report) -> dict[str, Any]:
    failures = []
    warnings = []
    for c in getattr(report, "checks", []) or []:
        row = {
            "label": getattr(c, "label", ""),
            "status": getattr(c, "status", ""),
            "message": getattr(c, "message", ""),
            "auditor": getattr(c, "auditor", ""),
            "url": getattr(c, "url", "") or "",
        }
        st = (row["status"] or "").upper()
        if st == "FAIL":
            failures.append(row)
        elif st == "WARN":
            warnings.append(row)
    return {
        "run_id": getattr(report, "run_id", ""),
        "timestamp": getattr(report, "timestamp", ""),
        "base_url": getattr(report, "base_url", ""),
        "duration_sec": round(float(getattr(report, "duration", 0) or 0), 1),
        "overall": getattr(report, "overall", ""),
        "summary": report.summary() if hasattr(report, "summary") else "",
        "pass_count": len(getattr(report, "passes", []) or []),
        "warn_count": len(getattr(report, "warnings", []) or []),
        "fail_count": len(getattr(report, "failures", []) or []),
        "failures": failures[:80],
        "warnings": warnings[:40],
        "source": "qa/site_checker.py",
    }


def run_site_checker(
    *,
    mode: str = "quick",
    base_url: str | None = None,
    save: bool = True,
    mark_daily: bool = False,
) -> dict[str, Any]:
    """Run the real PredictionLab site checker and return a JSON-safe summary."""
    global _RUNNING
    if not _RUN_LOCK.acquire(blocking=False):
        return {
            "ok": False,
            "error": "Site checker already running",
            "data": None,
        }
    _RUNNING = True
    t0 = time.time()
    base = _base_url(base_url)
    mode = (mode or "quick").strip().lower()
    if mode not in {"quick", "full", "ship", "chrome", "pagespeed", "ux_perf"}:
        mode = "quick"
    try:
        # Import inside the call so app boot never loads the heavy checker.
        from qa import site_checker as sc

        args = _args_for_mode(mode)
        report = sc.run_audit(args, base_url=base)
        try:
            sc.save_reports(report)
        except Exception:
            logger.exception("site_checker save_reports failed (summary still kept)")

        if os.environ.get("AI_RESEARCH_CHECKER_EMAIL", "").strip() in {"1", "true", "yes"}:
            try:
                html_path, _json_path, txt_path, prompt_path = sc.save_reports(report)
                sc.send_email_report(report, html_path, txt_path, prompt_path)
            except Exception:
                logger.exception("site_checker email failed")

        summary = _summarize(report)
        summary["mode"] = mode
        summary["elapsed_sec"] = round(time.time() - t0, 1)
        summary["fetched_at"] = datetime.now(timezone.utc).isoformat()
        payload = {
            "ok": True,
            "tool": "run_site_checker",
            "source": f"qa/site_checker.py ({mode}) → {base}",
            "fetched_at": summary["fetched_at"],
            "data": summary,
        }
        if save:
            latest_path().write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
            day_file = _outdir() / f"{date.today().isoformat()}_{mode}.json"
            day_file.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        if mark_daily:
            daily_stamp_path().write_text(
                json.dumps({
                    "day": date.today().isoformat(),
                    "mode": mode,
                    "at": summary["fetched_at"],
                    "overall": summary.get("overall"),
                    "fail_count": summary.get("fail_count"),
                }),
                encoding="utf-8",
            )
        return payload
    except Exception as exc:
        logger.exception("site_checker runner failed")
        return {
            "ok": False,
            "tool": "run_site_checker",
            "source": "qa/site_checker.py",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "error": str(exc),
            "data": None,
        }
    finally:
        _RUNNING = False
        _RUN_LOCK.release()


def load_latest() -> dict[str, Any] | None:
    path = latest_path()
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def daily_already_ran(day: str | None = None) -> bool:
    path = daily_stamp_path()
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("day") == (day or date.today().isoformat())
    except Exception:
        return False


def start_daily_scheduler() -> None:
    """Background: run --quick site checker once per calendar day while the app is up."""
    # Default OFF — admin runs checks from /ai-research. Opt in with
    # AI_RESEARCH_DAILY_CHECKER=1 (do not hammer the live worker by default).
    if os.environ.get("AI_RESEARCH_DAILY_CHECKER", "0").strip() in {"0", "false", "no", "off"}:
        logger.info("ai_research daily site checker disabled (set AI_RESEARCH_DAILY_CHECKER=1 to enable)")
        return

    def _loop():
        # Wait for the local app to finish booting before first probe.
        time.sleep(90)
        while True:
            try:
                if not daily_already_ran():
                    logger.info("ai_research: starting daily site_checker --quick")
                    run_site_checker(mode="quick", mark_daily=True, save=True)
            except Exception:
                logger.exception("ai_research daily site checker loop error")
            time.sleep(3600)  # re-check hourly; runs at most once per day

    threading.Thread(
        target=_loop,
        name="ai-research-daily-site-checker",
        daemon=True,
    ).start()
    logger.info("ai_research daily site checker scheduler started")
