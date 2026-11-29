"""Parse Kalshi game event / market tickers (NBA and other KX*GAME series)."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

from .teams import TEAMS, label

# KXNBAGAME-26NOV28PHIHOU  or  KXNFLGAME-… or market …-PHI
_EVENT_RE = re.compile(
    r"^KX[A-Z0-9]+-"
    r"(?P<yy>\d{2})(?P<mon>[A-Z]{3})(?P<dd>\d{2})(?P<a>[A-Z]{2,3})(?P<b>[A-Z]{2,3})$"
)
_MARKET_RE = re.compile(
    r"^KX[A-Z0-9]+-"
    r"(?P<yy>\d{2})(?P<mon>[A-Z]{3})(?P<dd>\d{2})"
    r"(?P<a>[A-Z]{2,3})(?P<b>[A-Z]{2,3})-(?P<code>[A-Z]{2,3})$"
)
_PREFIX_RE = re.compile(r"^(KX[A-Z0-9]+)-")

_MON = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}


def _split_pair(blob: str) -> Optional[tuple[str, str]]:
    """Prefer known 3-letter codes, then 2+3 / 3+2."""
    blob = blob.upper()
    for n in (3, 2):
        a, rest = blob[:n], blob[n:]
        if a in TEAMS and rest in TEAMS:
            return a, rest
    for i in range(2, len(blob) - 1):
        a, b = blob[:i], blob[i:]
        if a in TEAMS and b in TEAMS:
            return a, b
    # Unknown codes (NFL etc.): accept 2+2 / 3+3 / 2+3 / 3+2 splits.
    for i in (2, 3):
        if len(blob) >= i + 2:
            a, b = blob[:i], blob[i:]
            if 2 <= len(b) <= 3 and a.isalpha() and b.isalpha():
                return a, b
    return None


def parse_event_ticker(event_ticker: str) -> Optional[dict]:
    raw = (event_ticker or "").upper()
    m = _EVENT_RE.match(raw)
    if not m:
        pref = _PREFIX_RE.match(raw)
        if not pref:
            return None
        body = raw[len(pref.group(0)):]
        if len(body) < 9:
            return None
        yy, mon, dd, pair = body[:2], body[2:5], body[5:7], body[7:]
        teams = _split_pair(pair)
        if not teams or mon not in _MON:
            return None
        away, home = teams
    else:
        yy, mon, dd = m.group("yy"), m.group("mon"), m.group("dd")
        away, home = m.group("a"), m.group("b")
        if away not in TEAMS or home not in TEAMS:
            teams = _split_pair(away + home)
            if teams:
                away, home = teams
        if mon not in _MON:
            return None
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


def parse_market_ticker(ticker: str) -> Optional[dict]:
    m = _MARKET_RE.match((ticker or "").upper())
    if not m:
        return None
    pref = _PREFIX_RE.match((ticker or "").upper())
    series = pref.group(1) if pref else "KXNBAGAME"
    event = f"{series}-{m.group('yy')}{m.group('mon')}{m.group('dd')}{m.group('a')}{m.group('b')}"
    base = parse_event_ticker(event)
    if not base:
        return None
    code = m.group("code")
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
