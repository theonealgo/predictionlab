"""Betting Volume page (Models menu) + API. Old /kalshi URLs redirect here."""
from __future__ import annotations

from flask import Blueprint, jsonify, redirect, render_template, request

from .board import fmt_vol, get_board
from .client import SERIES_BY_SPORT

bp = Blueprint("kalshi_nba", __name__)

# Same sports list as the site left rail / header (display name, code).
_SPORTS = [
    ("MLB", "MLB"),
    ("NBA", "NBA"),
    ("NHL", "NHL"),
    ("NFL", "NFL"),
    ("Soccer", "SOCCER"),
    ("NCAAB", "NCAAB"),
    ("NCAAF", "NCAAF"),
    ("NCAAW", "NCAAW"),
    ("WNBA", "WNBA"),
    ("CFL", "CFL"),
    ("Tennis", "TENNIS"),
    ("UFC", "UFC"),
    ("Golf", "GOLF"),
]


def _sport_arg() -> str:
    raw = (request.args.get("sport") or "NBA").strip().upper()
    codes = {c for _, c in _SPORTS}
    return raw if raw in codes else "NBA"


def _board_view(sport: str, force: bool = False) -> dict:
    board = get_board(sport=sport, force=force)
    games = []
    for i, g in enumerate(board.get("games") or [], 1):
        sides = " · ".join(
            f"{s.get('name')} {s.get('prob')}% (vol {fmt_vol(s.get('volume'))})"
            for s in (g.get("sides") or [])
            if s.get("prob") is not None
        )
        vol = float(g.get("volume") or 0)
        games.append({
            **g,
            "rank": i,
            "volume_fmt": fmt_vol(g.get("volume")),
            "oi_fmt": fmt_vol(g.get("open_interest")),
            "sides_fmt": sides,
            "bar_pct": min(100, round(100 * vol / max(vol, 1))) if i == 1 else None,
            "hot": i <= 10 and vol >= 1000,
        })
    # Relative bar vs top game
    top = float(games[0]["volume"]) if games else 0.0
    for g in games:
        v = float(g.get("volume") or 0)
        g["bar_pct"] = int(round(100 * v / top)) if top > 0 else 0
    return {
        "board": board,
        "games": games,
        "error": board.get("error"),
        "stale": bool(board.get("stale")),
        "unsupported": bool(board.get("unsupported")) or sport not in SERIES_BY_SPORT
            or sport == "CFL",  # series reserved; no open CFL game markets yet
        "sport": sport,
    }


@bp.route("/betting-volume")
def betting_volume_page():
    sport = _sport_arg()
    force = (request.args.get("refresh") or "").strip() in ("1", "true", "yes")
    view = _board_view(sport, force=force)
    sports = []
    for label, code in _SPORTS:
        sports.append({
            "label": label,
            "code": code,
            "href": f"/betting-volume?sport={code}",
            "active": code == sport,
            "has_feed": code in SERIES_BY_SPORT,
        })
    return render_template(
        "betting_volume.html",
        sports=sports,
        active_sport=sport,
        games=view["games"],
        board=view["board"],
        error=view["error"],
        stale=view["stale"],
        unsupported=view["unsupported"],
    )


@bp.route("/kalshi")
@bp.route("/kalshi-nba")
def kalshi_legacy_redirect():
    """Old accidental header link — send people to Betting Volume."""
    return redirect("/betting-volume?sport=NBA", code=302)


@bp.route("/api/web/betting-volume")
@bp.route("/api/web/kalshi-nba")
def betting_volume_api():
    sport = _sport_arg()
    force = (request.args.get("refresh") or "").strip() in ("1", "true", "yes")
    board = get_board(sport=sport, force=force)
    resp = jsonify(board)
    resp.headers["Cache-Control"] = "private, max-age=60"
    return resp


def init_app(app) -> None:
    app.register_blueprint(bp)
