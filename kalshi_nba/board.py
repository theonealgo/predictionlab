"""Fetch / cache Kalshi NBA game board and match cards."""
from __future__ import annotations

import json
import logging
import re
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .client import SERIES_BY_SPORT, exchange_status, fetch_sport_markets, series_list_for
from .parse import mid_prob, parse_event_ticker
from .teams import TEAMS, label
from . import nhl_teams

logger = logging.getLogger("kalshi_nba")

# Sports that get Kalshi chips stamped onto React / web_cards feeds.
# Golf is volume-board only (tournament series, not pick cards). CFL has no open series yet.
KALSHI_CARD_SPORTS = frozenset({
    "NBA", "NHL", "NCAAB", "NCAAW", "NFL", "NCAAF",
    "SOCCER", "TENNIS", "UFC", "WNBA", "MLB",
})

# Team-sport picks that use the shared pl-pick-v2 card face (NBA/NHL keep their own CSS).
# Soccer uses the same pl-pick-v2 UI; draw % sits after Prediction Confidence only.
PICK_V2_SPORTS = frozenset({
    "NBA", "NHL", "NCAAB", "NCAAW", "NFL", "NCAAF", "CFL", "WNBA", "MLB", "SOCCER",
})

_ROOT = Path(__file__).resolve().parents[1]
_CACHE_DIR = _ROOT / ".cache"
_TTL_SEC = 120
_memory: dict[str, Any] = {}  # sport -> {at, payload}


def _f(x) -> float:
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def build_games(markets: list[dict]) -> list[dict]:
    by_event: dict[str, list[dict]] = defaultdict(list)
    for m in markets:
        et = m.get("event_ticker") or ""
        if et:
            by_event[et].append(m)

    games = []
    for et, rows in by_event.items():
        known = {
            (m.get("ticker") or "").rsplit("-", 1)[-1].upper()
            for m in rows
            if (m.get("ticker") or "").count("-") >= 1
        }
        # Tie / draw outcome is not a team code for pairing.
        known.discard("TIE")
        meta = parse_event_ticker(et, known_codes=known)
        if not meta:
            continue
        sides = []
        vol = oi = vol24 = 0.0
        for m in rows:
            code = (m.get("ticker") or "").rsplit("-", 1)[-1]
            p = mid_prob(m.get("yes_bid_dollars"), m.get("yes_ask_dollars"), m.get("last_price_dollars"))
            v = _f(m.get("volume_fp"))
            o = _f(m.get("open_interest_fp"))
            v24 = _f(m.get("volume_24h_fp"))
            vol += v
            oi += o
            vol24 += v24
            sides.append({
                "code": code,
                "name": m.get("yes_sub_title") or m.get("title") or label(code),
                "ticker": m.get("ticker"),
                "prob": round(p * 100, 1) if p is not None else None,
                "volume": round(v, 2),
                "open_interest": round(o, 2),
            })
        # Prefer named team sides for matchup labels when codes are opaque.
        team_sides = [s for s in sides if (s.get("code") or "").upper() != "TIE"]
        if len(team_sides) >= 2:
            meta["away_name"] = team_sides[0].get("name") or meta.get("away_name")
            meta["home_name"] = team_sides[1].get("name") or meta.get("home_name")
            meta["matchup"] = f"{meta['away_name']} @ {meta['home_name']}"
        sides.sort(key=lambda s: (-(s["prob"] or 0), s["code"]))
        favorite = next((s for s in sides if (s.get("code") or "").upper() != "TIE"), None)
        games.append({
            **meta,
            "volume": round(vol, 2),
            "volume_24h": round(vol24, 2),
            "open_interest": round(oi, 2),
            "sides": sides,
            "favorite": favorite["name"] if favorite else None,
            "favorite_prob": favorite["prob"] if favorite else None,
            "close_time": rows[0].get("close_time"),
        })
    games.sort(key=lambda g: (-g["volume"], -g["open_interest"], g["game_date"]))
    return games


def _cache_path(sport: str) -> Path:
    return _CACHE_DIR / f"betting_volume_{sport.lower()}.json"



def build_golf_futures(markets: list[dict]) -> list[dict]:
    """Tournament winner markets (KXPGATOUR) — not game matchups."""
    out = []
    for m in markets:
        ticker = m.get("ticker") or ""
        name = m.get("yes_sub_title") or m.get("title") or ticker
        p = mid_prob(m.get("yes_bid_dollars"), m.get("yes_ask_dollars"), m.get("last_price_dollars"))
        v = _f(m.get("volume_fp"))
        o = _f(m.get("open_interest_fp"))
        out.append({
            "event_ticker": m.get("event_ticker") or ticker.rsplit("-", 1)[0],
            "game_date": "",
            "away_code": "",
            "home_code": (ticker.rsplit("-", 1)[-1] if "-" in ticker else ""),
            "away_name": "",
            "home_name": name,
            "matchup": name,
            "volume": round(v, 2),
            "volume_24h": round(_f(m.get("volume_24h_fp")), 2),
            "open_interest": round(o, 2),
            "sides": [{
                "code": ticker.rsplit("-", 1)[-1] if "-" in ticker else "",
                "name": name,
                "ticker": ticker,
                "prob": round(p * 100, 1) if p is not None else None,
                "volume": round(v, 2),
                "open_interest": round(o, 2),
            }],
            "favorite": name,
            "favorite_prob": round(p * 100, 1) if p is not None else None,
            "close_time": m.get("close_time"),
            "futures": True,
        })
    out.sort(key=lambda g: (-g["volume"], -g["open_interest"], g["matchup"]))
    return out


def fetch_fresh_board(sport: str = "NBA") -> dict[str, Any]:
    sport = (sport or "NBA").upper()
    series_list = series_list_for(sport)
    if not series_list:
        return {
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "sport": sport,
            "series": None,
            "exchange": {},
            "market_count": 0,
            "game_count": 0,
            "games": [],
            "unsupported": True,
        }
    status = exchange_status()
    markets = fetch_sport_markets(sport, status="open")
    games = build_games(markets)
    if sport == "GOLF" and not games and markets:
        games = build_golf_futures(markets)
    return {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "sport": sport,
        "series": series_list[0],
        "series_list": series_list,
        "exchange": {
            "exchange_active": status.get("exchange_active"),
            "trading_active": status.get("trading_active"),
        },
        "market_count": len(markets),
        "game_count": len(games),
        "games": games,
    }


def get_board(
    *,
    sport: str = "NBA",
    force: bool = False,
    max_age: float = _TTL_SEC,
    network: bool = True,
) -> dict[str, Any]:
    sport = (sport or "NBA").upper()
    now = time.time()
    slot = _memory.get(sport) or {"at": 0.0, "payload": None}
    if not force and slot.get("payload") and (now - float(slot.get("at") or 0)) < max_age:
        return slot["payload"]
    cache = _cache_path(sport)
    if not force and cache.is_file():
        try:
            age = now - cache.stat().st_mtime
            # Request path (network=False): accept stale disk up to 30 min so
            # homepage / sport pages never wait on Kalshi HTTP.
            disk_max = max_age if network else max(max_age, 1800.0)
            if age < disk_max:
                payload = json.loads(cache.read_text(encoding="utf-8"))
                _memory[sport] = {"payload": payload, "at": now}
                return payload
        except Exception:
            pass
    # Legacy NBA cache path from the first wiring.
    legacy = _CACHE_DIR / "kalshi_nba_board.json"
    if sport == "NBA" and not force and legacy.is_file() and not cache.is_file():
        try:
            age = now - legacy.stat().st_mtime
            disk_max = max_age if network else max(max_age, 1800.0)
            if age < disk_max:
                payload = json.loads(legacy.read_text(encoding="utf-8"))
                payload.setdefault("sport", "NBA")
                _memory[sport] = {"payload": payload, "at": now}
                return payload
        except Exception:
            pass
    if not network:
        return {
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "sport": sport,
            "series": SERIES_BY_SPORT.get(sport),
            "exchange": {},
            "market_count": 0,
            "game_count": 0,
            "games": [],
            "stale": True,
            "offline": True,
        }
    try:
        payload = fetch_fresh_board(sport)
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(payload), encoding="utf-8")
        _memory[sport] = {"payload": payload, "at": now}
        return payload
    except Exception as exc:
        logger.warning("Betting volume board fetch failed (%s): %s", sport, exc)
        for path in (cache, legacy if sport == "NBA" else None):
            if path is None or not path.is_file():
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                payload["stale"] = True
                payload["error"] = str(exc)
                payload.setdefault("sport", sport)
                _memory[sport] = {"payload": payload, "at": now}
                return payload
            except Exception:
                pass
        return {
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "sport": sport,
            "series": SERIES_BY_SPORT.get(sport),
            "exchange": {},
            "market_count": 0,
            "game_count": 0,
            "games": [],
            "error": str(exc),
        }


def _norm_token(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


def _aliases(code: str, sport: str = "NBA") -> set[str]:
    sport = (sport or "NBA").upper()
    if sport == "NHL":
        return nhl_teams.aliases(code)
    row = TEAMS.get(code.upper()) or {}
    out = {_norm_token(code), _norm_token(row.get("abbr") or ""), _norm_token(row.get("name") or "")}
    # Common PL / ESPN forms (NBA + NFL city short names).
    extras = {
        "GSW": {"GS", "GOLDENSTATE", "WARRIORS"},
        "NOP": {"NO", "NEWORLEANS", "PELICANS"},
        "NYK": {"NY", "NEWYORK", "KNICKS"},
        "SAS": {"SA", "SANANTONIO", "SPURS"},
        "UTA": {"UTAH", "JAZZ"},
        "WAS": {"WSH", "WASHINGTON", "WIZARDS"},
        "LAC": {"CLIPPERS", "LACCLIPPERS"},
        "LAL": {"LAKERS", "LALAKERS"},
        "PHI": {"PHILADELPHIA", "76ERS", "SIXERS", "EAGLES"},
        "BKN": {"BROOKLYN", "NETS"},
        "CHA": {"CHARLOTTE", "HORNETS"},
        "DAL": {"DALLAS", "COWBOYS", "MAVERICKS"},
        "SEA": {"SEATTLE", "SEAHAWKS", "KRAKEN"},
        "PIT": {"PITTSBURGH", "STEELERS", "PENGUINS"},
        "HOU": {"HOUSTON", "TEXANS", "ROCKETS"},
        "KC": {"KANSASCITY", "CHIEFS"},
        "SF": {"SANFRANCISCO", "49ERS", "NINERS"},
        "TB": {"TAMPA", "TAMPABAY", "BUCCANEERS", "BUCS"},
        "GB": {"GREENBAY", "PACKERS"},
        "NE": {"NEENGLAND", "NEWENGLAND", "PATRIOTS"},
        "NO": {"NEWORLEANS", "SAINTS"},
        "LV": {"LASVEGAS", "RAIDERS"},
        "LAR": {"LOSANGELES", "RAMS", "LA"},
        "WSH": {"WASHINGTON", "COMMANDERS"},
        "JAX": {"JACKSONVILLE", "JAGUARS"},
    }.get(code.upper(), set())
    out |= {_norm_token(x) for x in extras}
    return {x for x in out if x}


def _side_for(game: dict, team_token: str, sport: str = "NBA") -> Optional[dict]:
    token = _norm_token(team_token)
    if not token:
        return None
    # College / long names: also try dropping the last word (mascot) and first word.
    raw_words = [w for w in re.findall(r"[A-Za-z0-9]+", str(team_token or "")) if w]
    alt_tokens = {token}
    if len(raw_words) >= 2:
        alt_tokens.add(_norm_token(" ".join(raw_words[:-1])))  # drop mascot
        alt_tokens.add(_norm_token(raw_words[0]))
        if len(raw_words) >= 3:
            alt_tokens.add(_norm_token(" ".join(raw_words[:2])))
    alt_tokens = {t for t in alt_tokens if t and len(t) >= 3}
    for side in game.get("sides") or []:
        code = side.get("code") or ""
        if (code or "").upper() == "TIE":
            continue
        aliases = _aliases(code, sport)
        side_name = _norm_token(side.get("name") or "")
        if side_name:
            aliases = set(aliases) | {side_name}
        for cand in alt_tokens:
            if cand in aliases or side_name == cand:
                return side
            for alias in aliases:
                if alias and len(alias) >= 3 and (alias in cand or cand in alias):
                    return side
    return None


def match_game(
    away: str,
    home: str,
    game_date: str = "",
    board: Optional[dict] = None,
    *,
    sport: str = "NBA",
) -> Optional[dict]:
    sport = (sport or "NBA").upper()
    payload = board or get_board(sport=sport)
    day = (game_date or "")[:10]
    candidates = [
        g for g in (payload.get("games") or [])
        if (not day or g.get("game_date") == day)
    ] or list(payload.get("games") or [])
    away_n, home_n = _norm_token(away), _norm_token(home)
    for g in candidates:
        a = _side_for(g, away, sport) or _side_for(g, away_n, sport)
        h = _side_for(g, home, sport) or _side_for(g, home_n, sport)
        if a and h and a.get("code") != h.get("code"):
            return {
                "event_ticker": g.get("event_ticker"),
                "game_date": g.get("game_date"),
                "matchup": g.get("matchup"),
                "volume": g.get("volume"),
                "open_interest": g.get("open_interest"),
                "away": {
                    "code": a.get("code"),
                    "name": a.get("name"),
                    "prob": a.get("prob"),
                    "volume": a.get("volume"),
                },
                "home": {
                    "code": h.get("code"),
                    "name": h.get("name"),
                    "prob": h.get("prob"),
                    "volume": h.get("volume"),
                },
            }
    return None


def attach_kalshi_to_nba_card(card: dict) -> dict:
    """Mutate an NBA prediction card with a kalshi block when a market matches."""
    return attach_kalshi_to_card(card, sport="NBA")


def attach_kalshi_to_card(card: dict, *, sport: str = "NBA") -> dict:
    """Mutate a prediction card with a kalshi block when a market matches."""
    if not isinstance(card, dict):
        return card
    away = card.get("away_team_id") or card.get("away") or ""
    home = card.get("home_team_id") or card.get("home") or ""
    day = (card.get("game_date") or card.get("date") or "")[:10]
    matched = match_game(str(away), str(home), day, sport=sport)
    if matched:
        card["kalshi"] = matched
    return card

def fmt_vol(n) -> str:
    """Compact volume for tight UI (K/M). Prefer fmt_vol_commas for the mock card chip."""
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "—"
    if n >= 1e6:
        return f"{n / 1e6:.2f}M"
    if n >= 1e3:
        return f"{n / 1e3:.1f}K"
    return f"{int(round(n)):,}"


def fmt_vol_commas(n) -> str:
    """Full contract counts with commas — matches the redesign sample."""
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "—"
    return f"{int(round(n)):,}"


def _chip_html(matched: dict) -> str:
    away, home = matched.get("away") or {}, matched.get("home") or {}

    def pct(side):
        p = side.get("prob")
        return f"{p:.1f}%" if isinstance(p, (int, float)) else "—"

    def side_name(side, fallback):
        return _escape_html(str(side.get("name") or fallback))

    return (
        '<div class="kalshi-chip" data-kalshi="1">'
        '<div class="kalshi-chip-head">'
        '<div class="kalshi-chip-title">Kalshi Prediction Market</div>'
        '<span class="kalshi-live">Live Market</span>'
        "</div>"
        '<div class="kalshi-chip-label">Contracts traded</div>'
        '<div class="kalshi-chip-grid">'
        f'<div class="kalshi-side">'
        f'<div class="kalshi-side-name">{side_name(away, "Away")}</div>'
        f'<div class="kalshi-side-pct kalshi-pct-a">{pct(away)}</div>'
        f'<div class="kalshi-side-vol">Vol: {fmt_vol_commas(away.get("volume"))}</div>'
        "</div>"
        f'<div class="kalshi-side">'
        f'<div class="kalshi-side-name">{side_name(home, "Home")}</div>'
        f'<div class="kalshi-side-pct kalshi-pct-b">{pct(home)}</div>'
        f'<div class="kalshi-side-vol">Vol: {fmt_vol_commas(home.get("volume"))}</div>'
        "</div>"
        '<div class="kalshi-stat">'
        '<div class="kalshi-stat-label">Total Volume</div>'
        f'<div class="kalshi-stat-val">{fmt_vol_commas(matched.get("volume"))}</div>'
        '<div class="kalshi-stat-unit">contracts</div>'
        "</div>"
        '<div class="kalshi-stat">'
        '<div class="kalshi-stat-label">Open Interest</div>'
        f'<div class="kalshi-stat-val">{fmt_vol_commas(matched.get("open_interest"))}</div>'
        '<div class="kalshi-stat-unit">contracts</div>'
        "</div>"
        "</div>"
        "</div>"
    )


def _escape_html(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


# Shared rules (also mirrored into paywall PUBLIC_CARD_CSS for free React cards).
# Must include display:grid — React card CSS may only ship nba-v2 overrides otherwise.
KALSHI_CHIP_CSS_RULES = """
.kalshi-chip{margin:12px 12px 14px;padding:0;overflow:hidden;border-radius:14px;background:rgba(236,253,245,.35);border:1px solid #a7f3d0;font-size:13px}
.kalshi-chip-head{display:flex;align-items:center;justify-content:space-between;gap:10px;margin:0;padding:10px 14px;background:rgba(209,250,229,.85);border-bottom:1px solid #a7f3d0}
.kalshi-chip-title{font-size:13px;font-weight:800;color:#14532d}
.kalshi-live{display:inline-flex;align-items:center;gap:6px;flex:0 0 auto;font-size:10px;font-weight:800;letter-spacing:.04em;text-transform:uppercase;color:#fff;background:#16a34a;border:none;border-radius:999px;padding:3px 10px}
.kalshi-live::before{content:"";width:6px;height:6px;border-radius:50%;background:#fff;flex:0 0 auto}
.kalshi-chip-label{display:none}
.kalshi-chip-grid{display:grid!important;grid-template-columns:repeat(4,minmax(0,1fr));gap:0;align-items:stretch;background:#fff}
.kalshi-side,.kalshi-stat{padding:14px 10px;text-align:center;border-right:1px solid rgba(167,243,208,.7)}
.kalshi-stat:last-child{border-right:none}
.kalshi-side-name,.kalshi-stat-label{font-size:11px;font-weight:700;color:#475569;margin-bottom:2px}
.kalshi-side-pct{font-size:1.35em;font-weight:800;font-variant-numeric:tabular-nums;line-height:1.15;margin-top:2px}
.kalshi-pct-a{color:#059669}.kalshi-pct-b{color:#2563eb}
.kalshi-side-vol,.kalshi-stat-unit{font-size:11px;color:#64748b;margin-top:3px;font-variant-numeric:tabular-nums;font-weight:500}
.kalshi-stat-val{font-size:1.05em;font-weight:800;color:#0f172a;font-variant-numeric:tabular-nums;margin-top:4px}
@media (max-width:640px){.kalshi-chip-grid{display:grid!important;grid-template-columns:repeat(2,minmax(0,1fr))}.kalshi-side:nth-child(1),.kalshi-side:nth-child(2){border-bottom:1px solid rgba(167,243,208,.7)}.kalshi-side:nth-child(2),.kalshi-stat:nth-child(3){border-right:none}}
""".strip()


_CHIP_CSS = f'<style id="pl-kalshi-chip-css">\n{KALSHI_CHIP_CSS_RULES}\n</style>\n'

def _place_chip(stack: str, chip: str) -> str:
    """Insert the volume chip on a card face (before lines-strip when present)."""
    if 'class="lines-strip"' in stack:
        return stack.replace('<div class="lines-strip">', chip + '<div class="lines-strip">', 1)
    if 'class="card-footer"' in stack:
        return stack.replace('<footer class="card-footer"', chip + '<footer class="card-footer"', 1)
    return stack + chip


def _remove_kalshi_chip(html: str) -> str:
    """Drop any existing Kalshi chip block so it can be re-stamped fresh."""
    if not html or ("kalshi-chip" not in html and 'data-kalshi="1"' not in html):
        return html
    # Nested divs: walk from each chip opener and cut the balanced block.
    out = html
    lower = out.lower()
    while True:
        start = lower.find('data-kalshi="1"')
        if start < 0:
            start = lower.find("kalshi-chip")
            if start < 0:
                break
        # Back up to the opening <div
        div_start = out.rfind("<div", 0, start)
        if div_start < 0:
            break
        depth = 0
        i = div_start
        end = -1
        while i < len(out):
            if out.startswith("<div", i) or out.startswith("<DIV", i):
                depth += 1
                i = out.find(">", i) + 1
                if i <= 0:
                    break
                continue
            if out.startswith("</div>", i) or out.startswith("</DIV>", i):
                depth -= 1
                i += 6
                if depth == 0:
                    end = i
                    break
                continue
            i += 1
        if end < 0:
            break
        out = out[:div_start] + out[end:]
        lower = out.lower()
    return out.replace("Exchange volume", "Contracts traded")


def inject_kalshi_chip_into_card_html(
    html: str,
    *,
    away: str = "",
    home: str = "",
    date: str = "",
    board: Optional[dict] = None,
    refresh: bool = True,
    sport: str = "NBA",
) -> str:
    """Add or refresh the Kalshi chip on one React/web_cards card fragment."""
    if not html:
        return html
    sport = (sport or "NBA").upper()
    payload = board or get_board(sport=sport)
    if not (payload.get("games") or []):
        # Still rename any stale label baked into saved HTML.
        return html.replace("Exchange volume", "Contracts traded") if "Exchange volume" in html else html
    a = (away or "").strip()
    h = (home or "").strip()
    day = (date or "")[:10]
    if not a or not h:
        away_m = re.search(r'data-away="([^"]*)"', html, flags=re.I)
        home_m = re.search(r'data-home="([^"]*)"', html, flags=re.I)
        names = re.findall(r'<div class="team-name">\s*([^<]+)', html)
        a = a or (away_m.group(1) if away_m else (names[0] if names else "")).strip()
        h = h or (home_m.group(1) if home_m else (names[1] if len(names) > 1 else "")).strip()
    if not day:
        day_m = re.search(r'data-date="([^"]+)"', html, flags=re.I)
        day = (day_m.group(1) if day_m else "")[:10]
    matched = match_game(a, h, day, board=payload, sport=sport)
    if not matched:
        # No market match — keep card UI, only fix stale label if a chip was left over.
        return html.replace("Exchange volume", "Contracts traded") if "Exchange volume" in html else html
    base = _remove_kalshi_chip(html) if (refresh or 'data-kalshi="1"' in html) else html
    if 'data-kalshi="1"' in base and not refresh:
        return base
    return _place_chip(base, _chip_html(matched))


def enrich_nba_cards_payload(payload: dict) -> dict:
    """Stamp / refresh Kalshi chips on every matching NBA card."""
    return enrich_sport_cards_payload(payload, sport="NBA")


def enrich_nhl_cards_payload(payload: dict) -> dict:
    """Stamp / refresh Kalshi chips on every matching NHL card."""
    return enrich_sport_cards_payload(payload, sport="NHL")


def enrich_sport_cards_payload(
    payload: dict,
    *,
    sport: str = "NBA",
    network: bool = False,
) -> dict:
    """Stamp / refresh Kalshi chips on every matching card for a sport.

    network=False (default): memory/disk board only — never block a visitor
    request on the Kalshi HTTP API.
    """
    if not isinstance(payload, dict):
        return payload
    sport = (sport or "NBA").upper()
    cards = payload.get("cards")
    if not isinstance(cards, list) or not cards:
        return payload
    board = get_board(sport=sport, network=network)
    if not (board.get("games") or []):
        # Board empty: still rename stale labels so the rename cannot stick forever.
        if not any("Exchange volume" in ((c.get("html") or "") if isinstance(c, dict) else "") for c in cards):
            return payload
        out = []
        for card in cards:
            if not isinstance(card, dict):
                out.append(card)
                continue
            block = card.get("html") or ""
            fixed = block.replace("Exchange volume", "Contracts traded")
            out.append(card if fixed == block else dict(card, html=fixed))
        return dict(payload, cards=out)
    out = []
    changed = False
    for card in cards:
        if not isinstance(card, dict):
            out.append(card)
            continue
        block = card.get("html") or ""
        # Always refresh so label/layout updates are not stuck on old saved chips.
        fixed = inject_kalshi_chip_into_card_html(
            block,
            away=card.get("away") or "",
            home=card.get("home") or "",
            date=card.get("date") or "",
            board=board,
            refresh=True,
            sport=sport,
        )
        if fixed != block:
            changed = True
            out.append(dict(card, html=fixed))
        else:
            out.append(card)
    if not changed:
        return payload
    css = payload.get("css") or ""
    if "kalshi-chip" not in css:
        css = (css or "") + _CHIP_CSS
    return dict(payload, cards=out, css=css)


def inject_kalshi_chips_into_nba_html(html: str) -> str:
    """Post-process served NBA picks HTML: add volume chip under each matching card."""
    return inject_kalshi_chips_into_sport_html(html, sport="NBA")


def inject_kalshi_chips_into_sport_html(html: str, *, sport: str = "NBA") -> str:
    """Post-process served picks HTML: add volume chip under each matching card."""
    if not html or "game-card-stack" not in html:
        return html
    sport = (sport or "NBA").upper()
    # Never block HTML serve on Kalshi HTTP.
    board = get_board(sport=sport, network=False)
    if not (board.get("games") or []):
        return html

    def _inject_stack(match: re.Match) -> str:
        from html import unescape as _unescape
        stack = match.group(0)
        away = re.search(r'data-away="([^"]*)"', stack, flags=re.I)
        home = re.search(r'data-home="([^"]*)"', stack, flags=re.I)
        # Soccer often also stamps full names on data-away-full / data-home-full.
        away_full = re.search(r'data-away-full="([^"]*)"', stack, flags=re.I)
        home_full = re.search(r'data-home-full="([^"]*)"', stack, flags=re.I)
        names = re.findall(r'<div class="team-name">\s*([^<]+)', stack)
        a = _unescape(
            (away_full.group(1) if away_full else "")
            or (away.group(1) if away else (names[0] if names else ""))
        ).strip()
        h = _unescape(
            (home_full.group(1) if home_full else "")
            or (home.group(1) if home else (names[1] if len(names) > 1 else ""))
        ).strip()
        day_m = re.search(r'data-date="([^"]+)"', stack, flags=re.I)
        day = (day_m.group(1) if day_m else "")[:10]
        return inject_kalshi_chip_into_card_html(
            stack, away=a, home=h, date=day, board=board, refresh=True, sport=sport,
        )

    # Standalone React card fragments end at EOF — allow \Z as well as next stack / section.
    out = re.sub(
        r'<div\b[^>]*\bclass="[^"]*\bgame-card-stack\b[^"]*"[^>]*>[\s\S]*?(?=(?:<div\b[^>]*\bclass="[^"]*\bgame-card-stack\b)|</(?:section|main|body)>|\Z)',
        _inject_stack,
        html,
        flags=re.I,
    )
    if 'data-kalshi="1"' in out and 'pl-kalshi-chip-css' not in out:
        if re.search(r"</head>", out, flags=re.I):
            out = re.sub(r"</head>", _CHIP_CSS + "</head>", out, count=1, flags=re.I)
        else:
            out = _CHIP_CSS + out
    return out