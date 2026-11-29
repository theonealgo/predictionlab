"""Parse Kalshi game event / market tickers (KX*GAME / MATCH / FIGHT series)."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

from .teams import TEAMS, label


# Date + team-pair blob (codes may be 2–5 letters for college / fighters).
_BODY_RE = re.compile(
    r"^KX[A-Z0-9]+-"
    r"(?P<yy>\d{2})(?P<mon>[A-Z]{3})(?P<dd>\d{2})(?P<pair>[A-Z0-9]+)$"
)
_PREFIX_RE = re.compile(r"^(KX[A-Z0-9]+)-")

_MON = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}


def _split_pair(blob: str, known_codes: set[str] | None = None) -> Optional[tuple[str, str]]:
    """Split concatenated away+home codes. Prefer known market suffixes when given."""
    blob = (blob or "").upper()
    if not blob or len(blob) < 4:
        return None
    known = {c.upper() for c in (known_codes or set()) if c and c.isalpha()}
    # Exact two known codes covering the blob (any order of lengths).
    if known:
        for a in sorted(known, key=len, reverse=True):
            if blob.startswith(a):
                b = blob[len(a):]
                if b in known and a != b:
                    return a, b
            if blob.endswith(a):
                b = blob[: -len(a)]
                if b in known and a != b:
                    return b, a
    # Prefer known TEAMS dictionary (NBA / NHL boards).
    for n in (3, 2, 4, 5):
        if len(blob) < n + 2:
            continue
        a, rest = blob[:n], blob[n:]
        if a in TEAMS and rest in TEAMS:
            return a, rest
    for i in range(2, len(blob) - 1):
        a, b = blob[:i], blob[i:]
        if a in TEAMS and b in TEAMS:
            return a, b
    # Unknown codes: accept 2–5 letter splits.
    for i in range(2, min(6, len(blob) - 1)):
        a, b = blob[:i], blob[i:]
        if 2 <= len(b) <= 5 and a.isalpha() and b.isalpha():
            return a, b
    return None


def parse_event_ticker(
    event_ticker: str,
    known_codes: set[str] | None = None,
) -> Optional[dict]:
    raw = (event_ticker or "").upper()
    m = _BODY_RE.match(raw)
    if not m:
        return None
    yy, mon, dd, pair = m.group("yy"), m.group("mon"), m.group("dd"), m.group("pair")
    if mon not in _MON:
        return None
    teams = _split_pair(pair, known_codes=known_codes)
    if not teams:
        return None
    away, home = teams
    try:
        game_date = datetime(2000 + int(yy), _MON[mon], int(dd)).date().isoformat()
    except ValueError:
        return None
    return {
        "event_ticker": event_ticker,
        "game_date": game_date,
        "away_code": away,
        "home_code": home,
        "away_name": label(away) if away in TEAMS else away,
        "home_name": label(home) if home in TEAMS else home,
        "matchup": f"{label(away) if away in TEAMS else away} @ {label(home) if home in TEAMS else home}",
    }


def parse_market_ticker(ticker: str, known_codes: set[str] | None = None) -> Optional[dict]:
    raw = (ticker or "").upper()
    if "-" not in raw:
        return None
    series_event, code = raw.rsplit("-", 1)
    if not code.isalpha() or len(code) < 2:
        return None
    base = parse_event_ticker(series_event, known_codes=known_codes or {code})
    if not base:
        return None
    base["market_ticker"] = ticker
    base["team_code"] = code
    base["team_name"] = label(code) if code in TEAMS else code
    return base


def mid_prob(bid: Optional[str], ask: Optional[str], last: Optional[str] = None) -> Optional[float]:
    """Implied yes probability 0–1 from dollar strings."""
    def f(x):
        try:
            return float(x) if x is not None and str(x) != "" else None
        except (TypeError, ValueError):
            return None
    b, a, l = f(bid), f(ask), f(last)
    if b is not None and a is not None and a > 0:
        return (b + a) / 2.0
    if b is not None and b > 0:
        return b
    if a is not None and a > 0:
        return a
    if l is not None and l > 0:
        return l
    return None
