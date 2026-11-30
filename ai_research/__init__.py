"""Admin-only AI Research Agent — tools-first, no paid LLM, read-only."""
from __future__ import annotations

import logging

logger = logging.getLogger("ai_research")


def init_app(app) -> None:
    from . import store
    from .site_checker_runner import start_daily_scheduler
    from .views import bp

    app.register_blueprint(bp)
    try:
        store.ensure_dirs()
    except Exception:
        logger.exception("ai_research: store setup failed")
    try:
        start_daily_scheduler()
    except Exception:
        logger.exception("ai_research: daily site checker scheduler failed to start")
