"""Dogs: underdog moneyline/spread and separate totals P&L tracker."""
from __future__ import annotations

import logging

logger = logging.getLogger("dogs_tracker")


def init_app(app) -> None:
    from . import store
    from .views import bp

    app.register_blueprint(bp)
    try:
        store.connect().close()
    except Exception:
        logger.exception("dogs: database setup failed")
