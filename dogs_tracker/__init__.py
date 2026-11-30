"""Dogs: underdog moneyline/spread and separate totals P&L tracker."""
from __future__ import annotations

import logging
import threading
import time

logger = logging.getLogger("dogs_tracker")


def init_app(app) -> None:
    from . import store
    from .views import bp

    app.register_blueprint(bp)
    try:
        store.connect().close()
    except Exception:
        logger.exception("dogs: database setup failed")

    # After Render wipe/prune, rebuild today's Predictions once in the background
    # so the first visitor is not stuck on an empty board (and does not block boot).
    def _warm():
        time.sleep(45)
        try:
            from . import scan
            from .views import _maybe_sync, _pending_today_count, _today_et

            if _pending_today_count() > 0:
                return
            today_s = _today_et().isoformat()
            info = _maybe_sync(since=today_s, until=today_s, force=True)
            logger.info("dogs: warm sync after empty board: %s", info)
        except Exception:
            logger.exception("dogs: warm sync failed")

    threading.Thread(target=_warm, name="dogs-warm-sync", daemon=True).start()
