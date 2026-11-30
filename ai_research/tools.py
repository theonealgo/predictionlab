"""Approved read-only research tools. Never write predictions / models / odds."""
from __future__ import annotations

import logging
import re
import time
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from . import db

logger = logging.getLogger("ai_research.tools")

# Same public six-model map as dogs_tracker (display names for reports).
MODELS = (
    ("glicko2", "Grinder2", "glicko2_prob", "glicko_home_prob"),
    ("trueskill", "Takedown", "trueskill_prob", "trueskill_home_prob"),
    ("elo", "Edge", "elo_prob", "elo_home_prob"),
    ("xgboost", "XSharp", "xgb_prob", "xgboost_home_prob"),
    ("ensemble", "Sharp Consensus", "ensemble_prob", "win_probability"),
    ("efficiency", "Efficiency", "efficiency_prob", None),
)

TEAM_SPORTS = (
    "NFL", "NBA", "MLB", "NHL", "NCAAF", "NCAAB", "NCAAW", "WNBA", "CFL",
    "SOCCER", "TENNIS", "UFC",
)

# In-process request dedupe: key -> (expires_at, payload)
_CACHE: dict[str, tuple[float, Any]] = {}
_CACHE_TTL = 90.0

DENIED_TOOLS = frozenset({
    "place_bet", "write_prediction", "update_model_weights", "delete_data",
    "deploy", "overwrite_odds", "modify_production_config",
})


class ToolDenied(PermissionError):
    """Raised when a write / bet / model-mutation tool is requested."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _today_et() -> date:
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/New_York")).date()
    except Exception:
        return date.today()


def _pct(raw) -> float | None:
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    if val != val:
        return None
    if val > 1.0:
        val /= 100.0
    if not 0.0 < val < 1.0:
        return None
    return val


def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if x != x else x


def _parse_american(raw) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        text = str(raw).strip().replace("\u2212", "-").replace(",", "")
        if not text:
            return None
        if text.upper() in {"EVEN", "EV"}:
            return 100
        val = float(text)
    except (TypeError, ValueError):
        return None
    if val != val or abs(val) < 100:
        return None
    return int(val)


def american_to_implied(american: int | None) -> float | None:
    """Sportsbook implied probability from American odds (includes vig)."""
    if american is None:
        return None
    a = int(american)
    if a > 0:
        return 100.0 / (a + 100.0)
    return (-a) / ((-a) + 100.0)


def _cache_get(key: str):
    slot = _CACHE.get(key)
    if not slot:
        return None
    exp, payload = slot
    if time.time() > exp:
        _CACHE.pop(key, None)
        return None
    return payload


def _cache_set(key: str, payload: Any, ttl: float = _CACHE_TTL) -> Any:
    _CACHE[key] = (time.time() + ttl, payload)
    return payload


def _row_get(row, *keys):
    keys_set = set(row.keys()) if hasattr(row, "keys") else set()
    for k in keys:
        if k in keys_set:
            return row[k]
    return None


def _parse_card(raw) -> dict:
    import json
    try:
        card = json.loads(raw or "{}") or {}
    except (TypeError, ValueError):
        return {}
    return card if isinstance(card, dict) else {}


def _home_prob(model_id: str, row, card: dict) -> float | None:
    for mid, _name, card_key, col in MODELS:
        if mid != model_id:
            continue
        p = _pct(card.get(card_key))
        if p is not None:
            return p
        if col and col in row.keys():
            p = _pct(row[col])
            if p is not None:
                return p
        if mid == "efficiency":
            # Prefer a stored face % when present (never invent a 99%/1% clamp).
            for key in ("efficiency_prob", "efficiency_home_prob"):
                p = _pct(card.get(key))
                if p is not None:
                    return p
            sp = _num(_row_get(row, "lock_pl_spread"))
            if sp is None:
                sp = _num(card.get("our_spread"))
            if sp is None:
                return None
            # PL spread is betting-style (negative = home favorite). Site Efficiency
            # uses margin-style via erf — invert the betting spread to match.
            try:
                from sports.team_efficiency_attach import spread_to_home_prob_pct
                sport = str(_row_get(row, "sport") or card.get("sport") or "NBA")
                pct_pts = spread_to_home_prob_pct(-float(sp), sport)
                return _pct(pct_pts)
            except Exception:
                # Soft logistic fallback (no hard 1%/99% walls).
                import math
                return 1.0 / (1.0 + math.exp(float(sp) / 6.0))
    return None


def _wrap(tool_name: str, source: str, data: Any, **extra) -> dict:
    out = {
        "tool": tool_name,
        "source": source,
        "fetched_at": _now_iso(),
        "data": data,
        "ok": True,
    }
    out.update(extra)
    return out


def _fail(tool_name: str, source: str, error: str) -> dict:
    return {
        "tool": tool_name,
        "source": source,
        "fetched_at": _now_iso(),
        "data": None,
        "ok": False,
        "error": error,
    }


# ─── Individual tools ─────────────────────────────────────────────────────────


def list_upcoming_games(sport: str | None = None, day: str | None = None, days_ahead: int = 2) -> dict:
    """List upcoming / today games with saved predictions."""
    sport_u = (sport or "").upper().strip() or None
    if sport_u == "GOLF":
        return _wrap(
            "list_upcoming_games",
            "predictions",
            [],
            note="Golf has no six-model panel; skip for model research.",
        )
    today = _today_et()
    start = (day or today.isoformat())[:10]
    try:
        start_d = date.fromisoformat(start)
    except ValueError:
        start_d = today
        start = today.isoformat()
    end_d = start_d + timedelta(days=max(0, min(int(days_ahead or 2), 7)))
    end = end_d.isoformat()
    ck = f"upcoming:{sport_u}:{start}:{end}"
    hit = _cache_get(ck)
    if hit is not None:
        return hit

    sports = (sport_u,) if sport_u else TEAM_SPORTS
    marks = ",".join("?" for _ in sports)
    try:
        with closing(db.connect_ro()) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "predictions" not in tables:
                return _fail("list_upcoming_games", "predictions", "predictions table missing")
            have = {r[1] for r in conn.execute("PRAGMA table_info(predictions)")}
            lock_cols = ", ".join(
                c if c in have else f"NULL AS {c}"
                for c in ("lock_pl_spread", "lock_xs_spread", "lock_card_json")
            )
            sql = f"""
                SELECT p.sport, p.game_id, p.game_date, p.home_team_id, p.away_team_id,
                       p.win_probability, p.elo_home_prob, p.xgboost_home_prob,
                       p.glicko_home_prob, p.trueskill_home_prob, {lock_cols},
                       g.home_score, g.away_score, g.status
                FROM predictions p
                LEFT JOIN games g ON g.sport = p.sport AND g.game_id = p.game_id
                WHERE p.sport IN ({marks})
                  AND date(p.game_date) >= ? AND date(p.game_date) <= ?
                ORDER BY p.game_date, p.sport
                LIMIT 400
            """
            rows = conn.execute(sql, (*sports, start, end)).fetchall()
    except Exception as exc:
        logger.warning("list_upcoming_games failed: %s", exc)
        return _fail("list_upcoming_games", "predictions", str(exc))

    games = []
    for row in rows:
        status = str(_row_get(row, "status") or "").lower()
        if status in {"final", "closed", "post", "completed", "complete"}:
            continue
        if _row_get(row, "home_score") is not None and _row_get(row, "away_score") is not None:
            if status in {"final", "closed", "post", "completed", "complete", "f"}:
                continue
        home = row["home_team_id"]
        away = row["away_team_id"]
        card = _parse_card(_row_get(row, "lock_card_json"))
        ens = _home_prob("ensemble", row, card)
        games.append({
            "sport": row["sport"],
            "game_id": row["game_id"],
            "game_date": str(row["game_date"])[:10],
            "home_team": home,
            "away_team": away,
            "matchup": f"{away} @ {home}",
            "sharp_consensus_home": round(ens * 100, 1) if ens is not None else None,
            "status": status or "scheduled",
        })
    return _cache_set(ck, _wrap(
        "list_upcoming_games",
        f"predictions:{db.main_db_path()}",
        games,
        count=len(games),
        window={"from": start, "to": end},
    ))


def get_model_projections(game_id: str, sport: str | None = None) -> dict:
    """Saved six-model home-win probabilities for one game (no re-run)."""
    gid = str(game_id or "").strip()
    if not gid:
        return _fail("get_model_projections", "predictions", "game_id required")
    sport_u = (sport or "").upper().strip() or None
    ck = f"models:{sport_u}:{gid}"
    hit = _cache_get(ck)
    if hit is not None:
        return hit
    try:
        with closing(db.connect_ro()) as conn:
            have = {r[1] for r in conn.execute("PRAGMA table_info(predictions)")}
            lock_cols = ", ".join(
                c if c in have else f"NULL AS {c}"
                for c in ("lock_pl_spread", "lock_xs_spread", "lock_pl_total", "lock_xs_total", "lock_card_json")
            )
            if sport_u:
                row = conn.execute(
                    f"""SELECT sport, game_id, game_date, home_team_id, away_team_id,
                               win_probability, elo_home_prob, xgboost_home_prob,
                               glicko_home_prob, trueskill_home_prob, {lock_cols}
                        FROM predictions WHERE sport=? AND game_id=? LIMIT 1""",
                    (sport_u, gid),
                ).fetchone()
            else:
                row = conn.execute(
                    f"""SELECT sport, game_id, game_date, home_team_id, away_team_id,
                               win_probability, elo_home_prob, xgboost_home_prob,
                               glicko_home_prob, trueskill_home_prob, {lock_cols}
                        FROM predictions WHERE game_id=? ORDER BY created_at DESC LIMIT 1""",
                    (gid,),
                ).fetchone()
    except Exception as exc:
        return _fail("get_model_projections", "predictions", str(exc))
    if not row:
        return _fail("get_model_projections", "predictions", f"no saved prediction for {gid}")

    card = _parse_card(_row_get(row, "lock_card_json"))
    models = []
    for mid, name, _ck, _col in MODELS:
        hp = _home_prob(mid, row, card)
        models.append({
            "id": mid,
            "name": name,
            "home_win_prob": round(hp, 4) if hp is not None else None,
            "home_win_pct": round(hp * 100, 1) if hp is not None else None,
            "away_win_pct": round((1 - hp) * 100, 1) if hp is not None else None,
            "pick": (
                row["home_team_id"] if hp is not None and hp > 0.5
                else (row["away_team_id"] if hp is not None and hp < 0.5 else None)
            ),
        })
    data = {
        "sport": row["sport"],
        "game_id": row["game_id"],
        "game_date": str(row["game_date"])[:10],
        "home_team": row["home_team_id"],
        "away_team": row["away_team_id"],
        "matchup": f"{row['away_team_id']} @ {row['home_team_id']}",
        "models": models,
        "pl_spread": _num(_row_get(row, "lock_pl_spread")) or _num(card.get("our_spread")),
        "xs_spread": _num(_row_get(row, "lock_xs_spread")) or _num(card.get("xgb_spread")),
    }
    return _cache_set(ck, _wrap("get_model_projections", "predictions (saved)", data))


def get_book_odds(game_id: str, sport: str | None = None) -> dict:
    """Sportsbook lines from stored lock card / price_snapshots / betting_lines."""
    gid = str(game_id or "").strip()
    if not gid:
        return _fail("get_book_odds", "books", "game_id required")
    sport_u = (sport or "").upper().strip() or None
    ck = f"books:{sport_u}:{gid}"
    hit = _cache_get(ck)
    if hit is not None:
        return hit

    book: dict[str, Any] = {
        "home_ml": None, "away_ml": None, "spread": None, "total": None,
        "home_implied": None, "away_implied": None, "source": "none",
    }
    sources_tried = []
    try:
        with closing(db.connect_ro()) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            # Predictions lock card
            if "predictions" in tables:
                if sport_u:
                    row = conn.execute(
                        "SELECT sport, game_id, lock_card_json FROM predictions WHERE sport=? AND game_id=? LIMIT 1",
                        (sport_u, gid),
                    ).fetchone()
                else:
                    row = conn.execute(
                        "SELECT sport, game_id, lock_card_json FROM predictions WHERE game_id=? LIMIT 1",
                        (gid,),
                    ).fetchone()
                if row:
                    sport_u = sport_u or row["sport"]
                    card = _parse_card(_row_get(row, "lock_card_json"))
                    sources_tried.append("lock_card")
                    book["home_ml"] = _parse_american(card.get("home_moneyline") or card.get("home_ml"))
                    book["away_ml"] = _parse_american(card.get("away_moneyline") or card.get("away_ml"))
                    book["spread"] = _num(card.get("spread") if card.get("spread") is not None else card.get("vegas_spread"))
                    book["total"] = _num(card.get("total") if card.get("total") is not None else card.get("vegas_total"))
                    if any(book.get(k) is not None for k in ("home_ml", "away_ml", "spread", "total")):
                        book["source"] = "lock_card"

            if "price_snapshots" in tables and sport_u:
                sources_tried.append("price_snapshots")
                snap = conn.execute(
                    """SELECT home_ml, away_ml, spread, total, ml_estimated, captured_at
                       FROM price_snapshots
                       WHERE sport=? AND game_id=?
                       ORDER BY captured_at DESC LIMIT 1""",
                    (sport_u, gid),
                ).fetchone()
                if snap:
                    estimated = bool(_row_get(snap, "ml_estimated"))
                    if book["home_ml"] is None and not estimated:
                        book["home_ml"] = _parse_american(snap["home_ml"])
                    if book["away_ml"] is None and not estimated:
                        book["away_ml"] = _parse_american(snap["away_ml"])
                    if book["spread"] is None:
                        book["spread"] = _num(snap["spread"])
                    if book["total"] is None:
                        book["total"] = _num(snap["total"])
                    book["snapshot_at"] = snap["captured_at"]
                    if book["source"] == "none":
                        book["source"] = "price_snapshots"

            if "betting_lines" in tables and sport_u:
                sources_tried.append("betting_lines")
                bl = conn.execute(
                    "SELECT * FROM betting_lines WHERE sport=? AND game_id=? LIMIT 1",
                    (sport_u, gid),
                ).fetchone()
                if bl:
                    if book["home_ml"] is None:
                        book["home_ml"] = _parse_american(_row_get(bl, "home_moneyline"))
                    if book["away_ml"] is None:
                        book["away_ml"] = _parse_american(_row_get(bl, "away_moneyline"))
                    if book["spread"] is None:
                        book["spread"] = _num(_row_get(bl, "spread"))
                    if book["total"] is None:
                        book["total"] = _num(_row_get(bl, "total"))
                    if book["source"] == "none":
                        book["source"] = "betting_lines"
    except Exception as exc:
        return _fail("get_book_odds", "books", str(exc))

    book["home_implied"] = american_to_implied(book["home_ml"])
    book["away_implied"] = american_to_implied(book["away_ml"])
    if book["home_implied"] is not None:
        book["home_implied_pct"] = round(book["home_implied"] * 100, 1)
    if book["away_implied"] is not None:
        book["away_implied_pct"] = round(book["away_implied"] * 100, 1)
    book["sport"] = sport_u
    book["game_id"] = gid
    book["label"] = "sportsbook_implied"  # never confuse with Kalshi
    return _cache_set(ck, _wrap(
        "get_book_odds",
        book["source"],
        book,
        sources_tried=sources_tried,
    ))


def get_price_history(game_id: str, sport: str | None = None, limit: int = 20) -> dict:
    """Opening → recent sportsbook price snapshots (movement)."""
    gid = str(game_id or "").strip()
    sport_u = (sport or "").upper().strip()
    if not gid or not sport_u:
        return _fail("get_price_history", "price_snapshots", "sport and game_id required")
    lim = max(1, min(int(limit or 20), 50))
    try:
        with closing(db.connect_ro()) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "price_snapshots" not in tables:
                return _fail("get_price_history", "price_snapshots", "table missing")
            rows = conn.execute(
                """SELECT home_ml, away_ml, spread, total, ml_estimated, captured_at
                   FROM price_snapshots
                   WHERE sport=? AND game_id=?
                   ORDER BY captured_at ASC""",
                (sport_u, gid),
            ).fetchall()
    except Exception as exc:
        return _fail("get_price_history", "price_snapshots", str(exc))

    points = []
    for r in rows:
        estimated = bool(_row_get(r, "ml_estimated"))
        home_ml = None if estimated else _parse_american(r["home_ml"])
        away_ml = None if estimated else _parse_american(r["away_ml"])
        points.append({
            "captured_at": r["captured_at"],
            "home_ml": home_ml,
            "away_ml": away_ml,
            "home_implied_pct": round(american_to_implied(home_ml) * 100, 1) if home_ml else None,
            "away_implied_pct": round(american_to_implied(away_ml) * 100, 1) if away_ml else None,
            "spread": _num(r["spread"]),
            "total": _num(r["total"]),
            "ml_estimated": estimated,
        })
    opening = points[0] if points else None
    latest = points[-1] if points else None
    move = None
    if (
        opening
        and latest
        and opening.get("home_implied_pct") is not None
        and latest.get("home_implied_pct") is not None
    ):
        move = round(latest["home_implied_pct"] - opening["home_implied_pct"], 1)
    return _wrap(
        "get_price_history",
        "price_snapshots",
        {
            "sport": sport_u,
            "game_id": gid,
            "points": points[-lim:],
            "opening": opening,
            "latest": latest,
            "home_implied_move_pp": move,
            "note": "Movement is sportsbook implied probability change, not Kalshi.",
        },
        count=len(points),
    )


def get_kalshi_market(
    sport: str,
    away_team: str,
    home_team: str,
    game_date: str = "",
) -> dict:
    """Kalshi mid-probability / volume / OI — labeled separately from sportsbooks."""
    sport_u = (sport or "").upper().strip()
    if not sport_u:
        return _fail("get_kalshi_market", "kalshi", "sport required")
    ck = f"kalshi:{sport_u}:{away_team}:{home_team}:{game_date[:10]}"
    hit = _cache_get(ck)
    if hit is not None:
        return hit
    try:
        from kalshi_nba.board import get_board, match_game
        board = get_board(sport=sport_u)
        matched = match_game(
            str(away_team or ""),
            str(home_team or ""),
            (game_date or "")[:10],
            board=board,
            sport=sport_u,
        )
    except Exception as exc:
        return _fail("get_kalshi_market", "kalshi_nba", str(exc))

    if not matched:
        return _cache_set(ck, _wrap(
            "get_kalshi_market",
            "kalshi_nba",
            None,
            note="No matching Kalshi market for this matchup.",
            disclaimer=(
                "Kalshi volume and open interest are not directional buying pressure."
            ),
        ))

    data = {
        **matched,
        "label": "kalshi_implied",
        "home_implied_pct": (matched.get("home") or {}).get("prob"),
        "away_implied_pct": (matched.get("away") or {}).get("prob"),
        "volume": matched.get("volume"),
        "open_interest": matched.get("open_interest"),
        "disclaimer": (
            "Volume and open interest describe market activity, not directional "
            "buying pressure. Do not treat volume alone as a lean."
        ),
    }
    return _cache_set(ck, _wrap("get_kalshi_market", "kalshi_nba (public API)", data))


def get_injuries(sport: str, team: str | None = None) -> dict:
    """Injury rows from local DB when present."""
    sport_u = (sport or "").upper().strip()
    team_s = (team or "").strip()
    try:
        with closing(db.connect_ro()) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "injuries" not in tables:
                return _wrap("get_injuries", "injuries", [], note="injuries table not present")
            if team_s:
                rows = conn.execute(
                    """SELECT sport, team_name, player_name, position, status, injury_type,
                              return_date, last_updated
                       FROM injuries WHERE UPPER(sport)=? AND team_name LIKE ?
                       ORDER BY last_updated DESC LIMIT 40""",
                    (sport_u, f"%{team_s}%"),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT sport, team_name, player_name, position, status, injury_type,
                              return_date, last_updated
                       FROM injuries WHERE UPPER(sport)=?
                       ORDER BY last_updated DESC LIMIT 80""",
                    (sport_u,),
                ).fetchall()
    except Exception as exc:
        return _fail("get_injuries", "injuries", str(exc))

    data = [
        {
            "sport": r["sport"],
            "team": r["team_name"],
            "player": r["player_name"],
            "position": r["position"],
            "status": r["status"],
            "injury_type": r["injury_type"],
            "return_date": r["return_date"],
            "last_updated": r["last_updated"],
        }
        for r in rows
    ]
    return _wrap("get_injuries", "injuries (SQLite)", data, count=len(data))


def get_h2h_last3(sport: str, home_team: str, away_team: str, before: str | None = None) -> dict:
    """Recent form from stored finals (mirrors h2h_last3 data source)."""
    sport_u = (sport or "").upper().strip()
    before_s = (before or _today_et().isoformat())[:10]
    try:
        with closing(db.connect_ro()) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "games" not in tables:
                return _fail("get_h2h_last3", "games", "games table missing")

            def last3(team: str) -> list[dict]:
                rows = conn.execute(
                    """SELECT game_id, game_date, home_team_id, away_team_id,
                              home_score, away_score, status
                       FROM games
                       WHERE sport=? AND date(game_date) < ?
                         AND (home_team_id=? OR away_team_id=?)
                         AND home_score IS NOT NULL AND away_score IS NOT NULL
                       ORDER BY date(game_date) DESC LIMIT 3""",
                    (sport_u, before_s, team, team),
                ).fetchall()
                out = []
                for r in rows:
                    is_home = r["home_team_id"] == team
                    hs, aws = int(r["home_score"]), int(r["away_score"])
                    scored = hs if is_home else aws
                    allowed = aws if is_home else hs
                    won = scored > allowed
                    out.append({
                        "game_id": r["game_id"],
                        "game_date": str(r["game_date"])[:10],
                        "opponent": r["away_team_id"] if is_home else r["home_team_id"],
                        "scored": scored,
                        "allowed": allowed,
                        "result": "W" if won else "L",
                    })
                return out

            home_l3 = last3(home_team)
            away_l3 = last3(away_team)
    except Exception as exc:
        return _fail("get_h2h_last3", "games", str(exc))

    return _wrap(
        "get_h2h_last3",
        "games (stored finals)",
        {
            "sport": sport_u,
            "home_team": home_team,
            "away_team": away_team,
            "before": before_s,
            "home_last3": home_l3,
            "away_last3": away_l3,
        },
    )


def compare_models(game_id: str, sport: str | None = None) -> dict:
    """Agreement / max gap among the six saved models."""
    proj = get_model_projections(game_id, sport)
    if not proj.get("ok") or not proj.get("data"):
        return proj if not proj.get("ok") else _fail("compare_models", "predictions", "no models")
    models = [m for m in proj["data"]["models"] if m.get("home_win_prob") is not None]
    if len(models) < 2:
        return _wrap(
            "compare_models",
            "predictions",
            {
                **{k: proj["data"][k] for k in ("sport", "game_id", "matchup", "home_team", "away_team", "game_date")},
                "models": proj["data"]["models"],
                "agreement": "insufficient_data",
                "max_gap_pp": None,
                "picks": {},
            },
        )
    # Core models for gap: exclude Efficiency (strategy, often an outlier vs probability models).
    core = [m for m in models if m.get("id") != "efficiency"]
    gap_set = core if len(core) >= 2 else models
    probs = [m["home_win_prob"] for m in gap_set]
    max_gap = (max(probs) - min(probs)) * 100
    all_probs = [m["home_win_prob"] for m in models]
    max_gap_all = (max(all_probs) - min(all_probs)) * 100
    home_votes = sum(1 for m in models if m["home_win_prob"] > 0.5)
    away_votes = sum(1 for m in models if m["home_win_prob"] < 0.5)
    n = len(models)
    if home_votes == n or away_votes == n:
        agreement = "unanimous"
    elif max(home_votes, away_votes) >= n - 1:
        agreement = "strong"
    elif home_votes == away_votes:
        agreement = "split"
    else:
        agreement = "lean"
    side = "HOME" if home_votes > away_votes else ("AWAY" if away_votes > home_votes else "SPLIT")
    eff = next((m for m in models if m.get("id") == "efficiency"), None)
    core_side_home = sum(1 for m in core if m["home_win_prob"] > 0.5)
    core_side_away = sum(1 for m in core if m["home_win_prob"] < 0.5)
    eff_outlier = False
    if eff and eff.get("home_win_prob") is not None and core:
        eff_home = eff["home_win_prob"] > 0.5
        if core_side_home != core_side_away:
            majority_home = core_side_home > core_side_away
            eff_outlier = eff_home != majority_home
    return _wrap(
        "compare_models",
        "predictions (saved)",
        {
            "sport": proj["data"]["sport"],
            "game_id": proj["data"]["game_id"],
            "matchup": proj["data"]["matchup"],
            "home_team": proj["data"]["home_team"],
            "away_team": proj["data"]["away_team"],
            "game_date": proj["data"]["game_date"],
            "models": proj["data"]["models"],
            "agreement": agreement,
            "majority_side": side,
            "home_votes": home_votes,
            "away_votes": away_votes,
            "max_gap_pp": round(max_gap, 1),
            "max_gap_pp_including_efficiency": round(max_gap_all, 1),
            "efficiency_outlier": eff_outlier,
            "agreement_note": (
                f"Majority lean is '{agreement}' ({home_votes}-{away_votes} home-away votes). "
                f"Core-model gap (excl. Efficiency) = {round(max_gap, 1)} pp; "
                f"including Efficiency = {round(max_gap_all, 1)} pp."
                + (" Efficiency disagrees with the core majority." if eff_outlier else "")
            ),
            "note": (
                "max_gap_pp excludes Efficiency (strategy). "
                "Agreement describes vote majority, not gap size."
            ),
        },
    )


def compare_pl_books_kalshi(game_id: str, sport: str | None = None) -> dict:
    """Side-by-side PL Sharp Consensus vs sportsbook vs Kalshi (labels kept distinct)."""
    proj = get_model_projections(game_id, sport)
    if not proj.get("ok") or not proj.get("data"):
        return _fail("compare_pl_books_kalshi", "mixed", proj.get("error") or "no projection")
    d = proj["data"]
    books = get_book_odds(game_id, d["sport"])
    kalshi = get_kalshi_market(d["sport"], d["away_team"], d["home_team"], d["game_date"])
    sc = next((m for m in d["models"] if m["id"] == "ensemble"), None)
    pl_home = sc.get("home_win_pct") if sc else None
    book_home = (books.get("data") or {}).get("home_implied_pct") if books.get("ok") else None
    kalshi_home = (kalshi.get("data") or {}).get("home_implied_pct") if kalshi.get("ok") and kalshi.get("data") else None

    gaps = {}
    if pl_home is not None and book_home is not None:
        gaps["pl_minus_book_pp"] = round(pl_home - book_home, 1)
    if pl_home is not None and kalshi_home is not None:
        gaps["pl_minus_kalshi_pp"] = round(pl_home - kalshi_home, 1)
    if book_home is not None and kalshi_home is not None:
        gaps["book_minus_kalshi_pp"] = round(book_home - kalshi_home, 1)

    return _wrap(
        "compare_pl_books_kalshi",
        "predictions + books + kalshi",
        {
            "sport": d["sport"],
            "game_id": d["game_id"],
            "matchup": d["matchup"],
            "game_date": d["game_date"],
            "prediction_lab_sharp_consensus_home_pct": pl_home,
            "sportsbook_implied_home_pct": book_home,
            "kalshi_implied_home_pct": kalshi_home,
            "gaps_pp": gaps,
            "books_source": (books.get("data") or {}).get("source"),
            "kalshi_volume": (kalshi.get("data") or {}).get("volume") if kalshi.get("data") else None,
            "kalshi_open_interest": (kalshi.get("data") or {}).get("open_interest") if kalshi.get("data") else None,
            "disclaimer": (
                "Sportsbook implied and Kalshi implied are separate markets. "
                "Kalshi volume is not directional buying pressure."
            ),
            "models": d["models"],
            "books": books.get("data"),
            "kalshi": kalshi.get("data"),
        },
    )


def scan_model_disagreement(sport: str | None = None, min_gap_pp: float = 12.0, limit: int = 15) -> dict:
    """Rank upcoming games by max model disagreement."""
    upcoming = list_upcoming_games(sport=sport)
    if not upcoming.get("ok"):
        return upcoming
    games = upcoming.get("data") or []
    ranked = []
    for g in games[:80]:
        cmp_ = compare_models(g["game_id"], g["sport"])
        if not cmp_.get("ok") or not cmp_.get("data"):
            continue
        gap = cmp_["data"].get("max_gap_pp")
        if gap is None or gap < float(min_gap_pp):
            continue
        ranked.append(cmp_["data"])
    ranked.sort(key=lambda x: -(x.get("max_gap_pp") or 0))
    return _wrap(
        "scan_model_disagreement",
        "predictions",
        ranked[: max(1, min(int(limit or 15), 40))],
        min_gap_pp=min_gap_pp,
        scanned=len(games),
    )


def scan_value_gaps(sport: str | None = None, min_gap_pp: float = 5.0, limit: int = 15) -> dict:
    """Rank games where Sharp Consensus diverges from sportsbook implied."""
    upcoming = list_upcoming_games(sport=sport)
    if not upcoming.get("ok"):
        return upcoming
    games = upcoming.get("data") or []
    ranked = []
    for g in games[:80]:
        cmp_ = compare_pl_books_kalshi(g["game_id"], g["sport"])
        if not cmp_.get("ok") or not cmp_.get("data"):
            continue
        d = cmp_["data"]
        gap = (d.get("gaps_pp") or {}).get("pl_minus_book_pp")
        if gap is None or abs(gap) < float(min_gap_pp):
            continue
        ranked.append({
            **{k: d[k] for k in (
                "sport", "game_id", "matchup", "game_date",
                "prediction_lab_sharp_consensus_home_pct",
                "sportsbook_implied_home_pct",
                "kalshi_implied_home_pct",
                "gaps_pp",
            )},
            "abs_gap_pp": abs(gap),
            "lean": "HOME" if gap > 0 else "AWAY",
            "evidence": [
                "saved Sharp Consensus vs stored sportsbook implied",
                "Kalshi shown separately when available",
            ],
        })
    ranked.sort(key=lambda x: -x["abs_gap_pp"])
    return _wrap(
        "scan_value_gaps",
        "predictions + books",
        ranked[: max(1, min(int(limit or 15), 40))],
        note=(
            "Gaps are descriptive discrepancies, not betting recommendations. "
            "Uncertainty rises when books or Kalshi are missing."
        ),
    )


def model_performance_summary(
    sport: str,
    market: str = "moneyline",
    window_days: int = 30,
) -> dict:
    """Graded moneyline tallies from stored finals + saved preds (out-of-sample only)."""
    sport_u = (sport or "").upper().strip()
    if not sport_u:
        return _fail("model_performance_summary", "games", "sport required")
    days = max(7, min(int(window_days or 30), 120))
    end = _today_et()
    start = end - timedelta(days=days)
    try:
        with closing(db.connect_ro()) as conn:
            have = {r[1] for r in conn.execute("PRAGMA table_info(predictions)")}
            lock_cols = ", ".join(
                c if c in have else f"NULL AS {c}"
                for c in ("lock_pl_spread", "lock_card_json")
            )
            rows = conn.execute(
                f"""SELECT p.game_id, p.game_date, p.home_team_id, p.away_team_id,
                           p.win_probability, p.elo_home_prob, p.xgboost_home_prob,
                           p.glicko_home_prob, p.trueskill_home_prob, {lock_cols},
                           g.home_score, g.away_score, g.status
                    FROM predictions p
                    JOIN games g ON g.sport = p.sport AND g.game_id = p.game_id
                    WHERE p.sport=?
                      AND date(p.game_date) >= ? AND date(p.game_date) <= ?
                      AND g.home_score IS NOT NULL AND g.away_score IS NOT NULL
                    ORDER BY date(p.game_date) DESC
                    LIMIT 500""",
                (sport_u, start.isoformat(), end.isoformat()),
            ).fetchall()
    except Exception as exc:
        return _fail("model_performance_summary", "predictions+games", str(exc))

    tallies = {name: {"wins": 0, "losses": 0, "pushes": 0, "n": 0} for _i, name, _a, _b in MODELS}
    for row in rows:
        hs, aws = int(row["home_score"]), int(row["away_score"])
        if hs == aws:
            home_won = None  # push / draw — skip ML grade for two-way
        else:
            home_won = hs > aws
        card = _parse_card(_row_get(row, "lock_card_json"))
        for mid, name, _ck, _col in MODELS:
            hp = _home_prob(mid, row, card)
            if hp is None or abs(hp - 0.5) < 1e-9:
                continue
            pick_home = hp > 0.5
            t = tallies[name]
            t["n"] += 1
            if home_won is None:
                t["pushes"] += 1
                continue
            if pick_home == home_won:
                t["wins"] += 1
            else:
                t["losses"] += 1

    summary = []
    for _mid, name, _a, _b in MODELS:
        t = tallies[name]
        decided = t["wins"] + t["losses"]
        pct = round(100.0 * t["wins"] / decided, 1) if decided else None
        summary.append({
            "model": name,
            "wins": t["wins"],
            "losses": t["losses"],
            "pushes": t["pushes"],
            "graded": decided,
            "hit_rate_pct": pct,
            "sample_note": "thin sample" if decided < 20 else ("moderate sample" if decided < 50 else "solid sample"),
        })

    under = [s for s in summary if s["hit_rate_pct"] is not None and s["graded"] >= 20 and s["hit_rate_pct"] < 50]
    return _wrap(
        "model_performance_summary",
        "predictions + games (graded finals)",
        {
            "sport": sport_u,
            "market": market,
            "window_days": days,
            "from": start.isoformat(),
            "to": end.isoformat(),
            "models": summary,
            "underperforming": [u["model"] for u in under],
            "caveat": (
                "These are graded historical hit rates on saved pre-game projections. "
                "Do not claim a model has improved without a fresh out-of-sample window "
                "that beats its prior baseline."
            ),
            "games_scored": len(rows),
        },
    )


def get_research_history(limit: int = 30) -> dict:
    from . import store
    rows = store.list_history(limit=limit)
    return _wrap("get_research_history", "ai_research.store", rows, count=len(rows))


def get_report(run_id: str) -> dict:
    from . import store
    payload = store.get_report(run_id)
    if not payload:
        return _fail("get_report", "ai_research.store", f"unknown report {run_id}")
    return _wrap("get_report", "ai_research.store", payload)


def run_site_checker(mode: str = "quick", base_url: str | None = None) -> dict:
    """Run the real qa/site_checker.py audit (default --quick for daily use)."""
    from . import site_checker_runner

    mode_s = (mode or "quick").strip().lower()
    out = site_checker_runner.run_site_checker(mode=mode_s, base_url=base_url, save=True)
    if out.get("ok"):
        return _wrap(
            "run_site_checker",
            out.get("source") or "qa/site_checker.py",
            out.get("data"),
        )
    return _fail(
        "run_site_checker",
        "qa/site_checker.py",
        out.get("error") or "site checker failed",
    )


def get_latest_site_checker_report() -> dict:
    from . import site_checker_runner

    payload = site_checker_runner.load_latest()
    if not payload:
        return _wrap(
            "get_latest_site_checker_report",
            "ai_research cache",
            None,
            note="No saved site_checker run yet.",
        )
    return _wrap(
        "get_latest_site_checker_report",
        "ai_research/.cache/site_checker/latest.json",
        payload.get("data") or payload,
    )


def run_site_checks(sport: str | None = None, base_url: str | None = None) -> dict:
    """Fetch local site pages and run existing QA contract checks (read-only).

    Does not start/stop servers. Defaults to http://127.0.0.1:5122.
    """
    import os
    import requests

    base = (
        (base_url or "").strip()
        or os.environ.get("AI_RESEARCH_BASE_URL", "").strip()
        or "http://127.0.0.1:5122"
    ).rstrip("/")
    sport_u = (sport or "").upper().strip()

    paths: list[str] = [
        "/",
        "/ai-research",
        "/daily-report",
        "/all-sports-picks",
        "/betting-volume",
    ]
    if sport_u:
        slug = sport_u.lower()
        paths.extend([
            f"/{slug}-picks",
            f"/{slug}-results",
            f"/{slug}-results?view=chart",
        ])
    else:
        for s in ("nba", "nhl", "nfl", "ncaab", "soccer"):
            paths.append(f"/{s}-picks")

    # De-dupe, keep order
    seen: set[str] = set()
    uniq = []
    for p in paths:
        if p not in seen:
            seen.add(p)
            uniq.append(p)

    try:
        from qa.contract_auditors import (
            global_leakage_issues,
            html_weight_issues,
            picks_functional_issues,
            seo_page_issues,
        )
    except Exception as exc:
        return _fail("run_site_checks", "qa.contract_auditors", str(exc))

    results = []
    errors = []
    ck = f"sitecheck:{base}:{sport_u}:{','.join(uniq)}"
    hit = _cache_get(ck)
    if hit is not None:
        return hit

    session = requests.Session()
    session.headers.update({"User-Agent": "PredictionLab-AIResearch/1.0"})
    for path in uniq:
        url = base + path
        page = {
            "path": path,
            "url": url,
            "ok": False,
            "status": None,
            "bytes": 0,
            "issues": [],
            "error": None,
        }
        try:
            r = session.get(url, timeout=12, allow_redirects=True)
            page["status"] = r.status_code
            html = r.text or ""
            page["bytes"] = len(html)
            page["ok"] = 200 <= r.status_code < 400
            issues: list[str] = []
            if r.status_code >= 500:
                issues.append(f"HTTP {r.status_code}")
            if r.status_code == 404:
                issues.append("HTTP 404")
            issues.extend(global_leakage_issues(html, base_url=base))
            issues.extend(html_weight_issues(html, path=path))
            issues.extend(seo_page_issues(html, path=path))
            if "picks" in path:
                sport_guess = sport_u or path.strip("/").split("-")[0].upper()
                issues.extend(picks_functional_issues(html, sport=sport_guess))
            # Daily-report style raw-error markers (same spirit as site_links_check)
            low = html.lower()
            for needle, label in (
                ("traceback (most recent call last)", "traceback"),
                ("internal server error", "500 body"),
                ("{% extends", "raw jinja extends"),
                (">>>", "stray >>> marker"),
            ):
                if needle in low or (needle == ">>>" and ">>>" in html):
                    if label not in " ".join(issues):
                        issues.append(label)
            page["issues"] = issues
            if issues:
                errors.append({"path": path, "status": r.status_code, "issues": issues})
        except requests.RequestException as exc:
            page["error"] = str(exc)
            page["issues"] = [f"request failed: {exc}"]
            errors.append({"path": path, "issues": page["issues"]})
        results.append(page)

    summary = {
        "base_url": base,
        "pages_checked": len(results),
        "pages_with_issues": len(errors),
        "errors": errors,
        "pages": results,
        "note": (
            "Read-only checks against the running local site. "
            "Does not restart servers or modify pages."
        ),
    }
    return _cache_set(
        ck,
        _wrap("run_site_checks", f"local HTTP + qa.contract_auditors ({base})", summary),
        ttl=60.0,
    )


# ─── Registry ─────────────────────────────────────────────────────────────────

TOOL_REGISTRY: dict[str, Callable[..., dict]] = {
    "list_upcoming_games": list_upcoming_games,
    "get_model_projections": get_model_projections,
    "get_book_odds": get_book_odds,
    "get_price_history": get_price_history,
    "get_kalshi_market": get_kalshi_market,
    "get_injuries": get_injuries,
    "get_h2h_last3": get_h2h_last3,
    "compare_models": compare_models,
    "compare_pl_books_kalshi": compare_pl_books_kalshi,
    "scan_model_disagreement": scan_model_disagreement,
    "scan_value_gaps": scan_value_gaps,
    "model_performance_summary": model_performance_summary,
    "run_site_checks": run_site_checks,
    "run_site_checker": run_site_checker,
    "get_latest_site_checker_report": get_latest_site_checker_report,
    "get_research_history": get_research_history,
    "get_report": get_report,
}


def run_tool(name: str, **kwargs) -> dict:
    """Execute one approved tool or deny write/bet/mutation names."""
    key = (name or "").strip()
    if key in DENIED_TOOLS or key.startswith("write_") or key.startswith("delete_"):
        raise ToolDenied(f"tool denied: {key}")
    fn = TOOL_REGISTRY.get(key)
    if not fn:
        return _fail(key or "unknown", "registry", f"unknown tool: {key}")
    try:
        return fn(**kwargs)
    except ToolDenied:
        raise
    except TypeError as exc:
        return _fail(key, "registry", f"bad args: {exc}")
    except Exception as exc:
        logger.exception("tool %s failed", key)
        return _fail(key, "registry", str(exc))


def clear_cache() -> None:
    _CACHE.clear()
