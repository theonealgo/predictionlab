"""Public Kalshi REST client (no API key)."""
from __future__ import annotations

import json
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

BASE = "https://external-api.kalshi.com/trade-api/v2"

# Primary series ticker per sport (game / match markets when Kalshi lists them).
SERIES_BY_SPORT = {
    "NBA": "KXNBAGAME",
    "NFL": "KXNFLGAME",
    "NHL": "KXNHLGAME",
    "MLB": "KXMLBGAME",
    "NCAAF": "KXNCAAFGAME",
    "NCAAB": "KXNCAAMBGAME",
    "NCAAW": "KXNCAAWBGAME",
    "WNBA": "KXWNBAGAME",
    "CFL": "KXCFLGAME",
    "SOCCER": "KXEPLGAME",
    "TENNIS": "KXATPMATCH",
    "UFC": "KXUFCFIGHT",
    "GOLF": "KXPGATOUR",  # tournament board only — not pick cards
}

# Extra series merged into the same sport board (open markets only).
SERIES_EXTRA_BY_SPORT = {
    "SOCCER": ("KXMLSGAME", "KXLALIGA", "KXBUNDESLIGA", "KXSERIEA", "KXLIGUE1"),
    # Challenger series stay open when main tour match markets are dark.
    "TENNIS": (
        "KXWTAMATCH",
        "KXATPCHALLENGERMATCH",
        "KXWTACHALLENGERMATCH",
        "KXCHALLENGERMATCH",
    ),
}

# Back-compat alias used by older NBA-only callers.
SERIES = SERIES_BY_SPORT["NBA"]


def series_list_for(sport: str) -> list[str]:
    sport = (sport or "").upper()
    primary = SERIES_BY_SPORT.get(sport)
    if not primary:
        return []
    extra = SERIES_EXTRA_BY_SPORT.get(sport) or ()
    out = [primary]
    for s in extra:
        if s and s not in out:
            out.append(s)
    return out


def get_json(path: str, params: dict | None = None, timeout: float = 8.0) -> dict[str, Any]:
    q = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})
    url = f"{BASE}{path}" + (f"?{q}" if q else "")
    try:
        ctx = ssl.create_default_context()
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "PredictionLab-BettingVolume/1.0",
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        # macOS system Python often lacks certs; curl uses the system store.
        out = subprocess.check_output(
            ["curl", "-sS", "-m", str(int(timeout)), url],
            stderr=subprocess.STDOUT,
        )
        return json.loads(out.decode("utf-8"))


def fetch_game_markets(
    series_ticker: str,
    status: str = "open",
    page_limit: int = 200,
    max_pages: int = 5,
) -> list[dict]:
    """All markets for a series (paginated)."""
    out: list[dict] = []
    cursor = None
    for _ in range(max_pages):
        params = {"series_ticker": series_ticker, "limit": page_limit}
        if status:
            params["status"] = status
        if cursor:
            params["cursor"] = cursor
        try:
            data = get_json("/markets", params)
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"Kalshi HTTP {e.code}: {e.read()[:300]!r}") from e
        batch = data.get("markets") or []
        out.extend(batch)
        cursor = data.get("cursor") or ""
        if not cursor or not batch:
            break
    return out


def fetch_sport_markets(sport: str, status: str = "open") -> list[dict]:
    """Open markets for a sport (primary + extra series)."""
    sport = (sport or "").upper()
    pages = 8 if sport in {"NCAAB", "NCAAW", "SOCCER"} else 5
    out: list[dict] = []
    seen = set()
    for series in series_list_for(sport):
        try:
            batch = fetch_game_markets(series, status=status, max_pages=pages)
        except Exception:
            continue
        for m in batch:
            tid = m.get("ticker")
            if tid and tid in seen:
                continue
            if tid:
                seen.add(tid)
            out.append(m)
    return out


def fetch_nba_game_markets(status: str = "open", page_limit: int = 200, max_pages: int = 20) -> list[dict]:
    return fetch_game_markets(SERIES, status=status, page_limit=page_limit, max_pages=max_pages)


def exchange_status() -> dict:
    return get_json("/exchange/status")
