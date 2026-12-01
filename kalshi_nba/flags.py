"""Kalshi live switch — parked until the home server (owner 2026-11-29).

Default OFF. Re-enable later with Render/env:

    PL_KALSHI=1

Card chips, API enrich, and Betting Volume fetches all honor this flag.
Code stays in kalshi_nba/; see PARKED.md.
"""
from __future__ import annotations

import os

KALSHI_LIVE = os.environ.get("PL_KALSHI", "0").strip().lower() in ("1", "true", "yes", "on")
