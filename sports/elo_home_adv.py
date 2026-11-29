"""Sport-scoped Elo home-advantage (rating points added to the home team).

Backtested chronologically on locked NHL finals (train/val/test by date):
production used H=0; NHL-only H=30 improved OOS test accuracy without
changing other sports (NFL/MLB HA rejected — OOS regressions).
"""
from __future__ import annotations

# Elo points added to the home rating for expected-score train + predict.
# Only NHL: validated OOS. All other sports keep 0 (leave strong Edges alone).
ELO_HOME_ADV = {
    "NHL": 30.0,
}


def elo_home_adv(sport: str) -> float:
    return float(ELO_HOME_ADV.get(str(sport or "").upper(), 0.0))
