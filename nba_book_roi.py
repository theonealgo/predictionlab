"""Results ROI from stored market prices, starting 2026-11-23.

Moneyline uses the price of the side the model picked. Spread and total use
their own stored prices. A pick'em (50%) and a game with no stored price are
left out of the ROI sample. The win-loss record is unchanged. A soccer or
NFL tie loses the moneyline. There is no stored draw price, so a draw is
not given its own number.
"""
from __future__ import annotations

import contextvars
import json
import os
import sqlite3
import time

# Monday of the week before 2026-12-02. Later finals stay in the sample.
NBA_BOOK_ROI_START = "2026-11-23"

_MODELS = (
    ("glicko2", "glicko2_prob"),
    ("trueskill", "trueskill_prob"),
    ("elo", "elo_prob"),
    ("xgboost", "xgb_prob"),
    ("ensemble", "ens_prob"),
    ("efficiency", "efficiency_prob"),
)

_LOG = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    ".cursor",
    "debug-84f621.log",
)


def _log(message, data, hypothesis_id):
    # #region agent log
    try:
        payload = {
            "sessionId": "84f621",
            "runId": "nba-roi",
            "hypothesisId": hypothesis_id,
            "location": "nba_book_roi.py",
            "message": message,
            "data": data,
            "timestamp": int(time.time() * 1000),
        }
        with open(_LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload) + "\n")
    except Exception:
        pass
    # #endregion


# Spread and total prices are -110 when the book did not store a different number.
_STANDARD_JUICE = -110


def _ncaaf_cover(game):
    """Same home-cover rule the NCAAF results board uses for its spread record."""
    line = _as_float(game.get("disp_pl_spread"))
    if line is None:
        line = _as_float(game.get("our_spread"))
    try:
        margin = float(game.get("home_score")) - float(game.get("away_score"))
    except (TypeError, ValueError):
        return None
    if line is None or abs(line) < 0.05 or abs(margin - line) < 0.05:
        return None
    return (margin > line) if line > 0 else (margin < line)


def _ncaaf_total(game):
    """Same over/under rule the NCAAF results board uses."""
    model = _as_float(game.get("disp_pl_total"))
    if model is None:
        model = _as_float(game.get("our_total"))
    book = _as_float(game.get("disp_book_total"))
    if book is None:
        book = _as_float(game.get("book_total"))
    if book is None:
        book = _as_float(game.get("market_total"))
    try:
        actual = float(game.get("home_score")) + float(game.get("away_score"))
    except (TypeError, ValueError):
        return None
    if model is None or book is None or abs(actual - book) < 0.05 or abs(model - book) < 0.05:
        return None
    return (model > book) == (actual > book)


def _as_float(value):
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def american_unit_profit(price, won):
    """Profit on 1 unit. Plus price pays price/100. Minus price pays 100/|price|."""
    try:
        price = int(round(float(price)))
    except (TypeError, ValueError):
        return None
    if price == 0 or won is None:
        return None
    if won:
        if price > 0:
            return price / 100.0
        return 100.0 / abs(price)
    return -1.0


def _home_side(prob):
    """'home', 'away', 'pickem', or None. Accepts 0-1 or 0-100."""
    if prob is None:
        return None
    try:
        p = float(prob)
    except (TypeError, ValueError):
        return None
    if p <= 1.0:
        p *= 100.0
    if abs(p - 50.0) < 0.05:
        return "pickem"
    return "home" if p > 50.0 else "away"


def _fmt(units, n):
    if n <= 0:
        return None
    pct = units / n * 100.0
    sign = "+" if pct > 0 else ""
    return f"ROI {sign}{pct:.1f}%"


def _add(bucket, profit):
    if profit is None:
        return
    bucket[0] += profit
    bucket[1] += 1


def load_prices(db_path, sport="NBA"):
    """One price row per game. Latest stored row. Estimated moneylines are not used."""
    sport = str(sport or "NBA").upper()
    uri = f"file:{db_path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=8)
    conn.row_factory = sqlite3.Row
    by_id = {}
    by_teams = {}
    dup_ids = 0
    estimated = 0
    try:
        rows = conn.execute(
            """
            SELECT game_id, game_date, home_team, away_team,
                   home_moneyline, away_moneyline, spread, total, fetched_at
            FROM betting_lines
            WHERE sport = ?
            ORDER BY fetched_at ASC
            """,
            (sport,),
        ).fetchall()
        seen = set()
        for r in rows:
            gid = str(r["game_id"] or "")
            if gid and gid in seen:
                dup_ids += 1
            if gid:
                seen.add(gid)
            item = by_id.setdefault(gid, {}) if gid else {}
            if r["home_moneyline"] is not None:
                item["home_ml"] = r["home_moneyline"]
                item["away_ml"] = r["away_moneyline"]
            if r["spread"] is not None:
                item["spread"] = r["spread"]
            if r["total"] is not None:
                item["total"] = r["total"]
            if gid:
                by_id[gid] = item
            key = (
                str(r["game_date"] or "")[:10],
                str(r["home_team"] or "").strip().lower(),
                str(r["away_team"] or "").strip().lower(),
            )
            if key[0] and key[1] and key[2]:
                by_teams[key] = item
        snaps = conn.execute(
            """
            SELECT game_id, game_date, home_team, away_team, home_ml, away_ml,
                   ml_estimated, spread, spread_price_home, spread_price_away,
                   over_price, under_price
            FROM price_snapshots
            WHERE sport = ?
            ORDER BY captured_at ASC
            """,
            (sport,),
        ).fetchall()
        for r in snaps:
            gid = str(r["game_id"] or "")
            if not gid:
                continue
            item = by_id.setdefault(gid, {})
            if r["ml_estimated"]:
                estimated += 1
            elif r["home_ml"] is not None and item.get("home_ml") is None:
                item["home_ml"] = r["home_ml"]
                item["away_ml"] = r["away_ml"]
            key = (
                str(r["game_date"] or "")[:10],
                str(r["home_team"] or "").strip().lower(),
                str(r["away_team"] or "").strip().lower(),
            )
            # NHL stores the score id and the odds id separately. Juice lives on
            # the odds id, so copy it onto the team-name row the results page uses.
            target = by_teams.get(key) if key[0] and key[1] and key[2] else None
            targets = [item]
            if target is not None and target is not item:
                targets.append(target)
            if r["spread"] is not None:
                for dest in targets:
                    if dest.get("spread") is None:
                        dest["spread"] = r["spread"]
            if r["spread_price_home"] is not None:
                for dest in targets:
                    dest["spread_price_home"] = r["spread_price_home"]
                    dest["spread_price_away"] = r["spread_price_away"]
            if r["over_price"] is not None:
                for dest in targets:
                    dest["over_price"] = r["over_price"]
                    dest["under_price"] = r["under_price"]
            if key[0] and key[1] and key[2] and target is None:
                by_teams[key] = item
            by_id[gid] = item
    finally:
        conn.close()
    _log(
        "nba price load",
        {
            "sport": sport,
            "games_with_price": len(by_id),
            "duplicate_line_rows": dup_ids,
            "estimated_snapshot_rows": estimated,
        },
        "C",
    )
    return by_id, by_teams


def _price_for(game, by_id, by_teams):
    gid = str(game.get("game_id") or "")
    hit = by_id.get(gid)
    if hit and hit.get("home_ml") is not None:
        return hit
    key = (
        str(game.get("date") or "")[:10],
        str(game.get("home") or "").strip().lower(),
        str(game.get("away") or "").strip().lower(),
    )
    alt = by_teams.get(key)
    if alt and alt.get("home_ml") is not None:
        return alt
    return hit or alt


def running_roi(daily_results, by_id, by_teams, date_from=None, date_to=None, sport=None):
    buckets = {name: [0.0, 0] for name, _ in _MODELS}
    buckets["spread"] = [0.0, 0]
    buckets["total_ou"] = [0.0, 0]
    stats = {
        "games_since_start": 0,
        "priced": 0,
        "no_price": 0,
        "pickem": 0,
        "prob_as_percent": 0,
        "prob_as_fraction": 0,
        "spread_no_juice": 0,
        "total_no_juice": 0,
    }
    sport_u = str(sport or "").upper()
    tie_is_loss = sport_u in ("SOCCER", "NFL")
    for day in (daily_results or {}).values():
        for g in day.get("games") or []:
            if not isinstance(g, dict) or g.get("skip_grading"):
                continue
            day = str(g.get("date") or "")[:10]
            if day < NBA_BOOK_ROI_START:
                continue
            if date_from and day < date_from:
                continue
            if date_to and day > date_to:
                continue
            stats["games_since_start"] += 1
            px = _price_for(g, by_id, by_teams)
            if not px or px.get("home_ml") is None:
                stats["no_price"] += 1
                px = px or {}
            else:
                stats["priced"] += 1
            home_won = None
            tied = False
            if g.get("home_score") is not None and g.get("away_score") is not None:
                if g["home_score"] == g["away_score"]:
                    if tie_is_loss:
                        tied = True
                    else:
                        home_won = None
                else:
                    home_won = g["home_score"] > g["away_score"]
            for name, prob_key in _MODELS:
                raw = g.get(prob_key)
                if raw is not None:
                    try:
                        if float(raw) <= 1.0:
                            stats["prob_as_fraction"] += 1
                        else:
                            stats["prob_as_percent"] += 1
                    except (TypeError, ValueError):
                        pass
                side = _home_side(raw)
                if side == "pickem":
                    stats["pickem"] += 1
                    continue
                if side is None or (home_won is None and not tied) or px.get("home_ml") is None:
                    continue
                price = px["home_ml"] if side == "home" else px.get("away_ml")
                if tied:
                    won = False
                else:
                    won = home_won if side == "home" else (not home_won)
                _add(buckets[name], american_unit_profit(price, won))
            graded_spread = g.get("pl_spread_correct")
            if graded_spread is None:
                graded_spread = g.get("spread_correct")
            if graded_spread is None and sport_u == "NCAAF":
                graded_spread = _ncaaf_cover(g)
            if graded_spread is not None:
                our = _as_float(g.get("our_spread"))
                if our is None:
                    our = _as_float(g.get("disp_pl_spread"))
                market = _as_float(px.get("spread"))
                if market is None:
                    market = _as_float(g.get("market_spread"))
                side = None
                if our is not None and market is not None and abs(our + market) >= 1e-9:
                    side = "home" if (our + market) > 0 else "away"
                else:
                    pick_side = str(g.get("spread_pick") or "").strip().lower()
                    if pick_side in ("home", "away"):
                        side = pick_side
                juice = None
                if side:
                    juice = px.get("spread_price_home" if side == "home" else "spread_price_away")
                if juice is None:
                    stats["spread_no_juice"] += 1
                    juice = _STANDARD_JUICE
                _add(buckets["spread"], american_unit_profit(juice, bool(graded_spread)))
            pick = str(g.get("total_pick") or "").upper()
            ou_grade = g.get("total_correct") if pick in ("OVER", "UNDER") else None
            if ou_grade is None and sport_u == "NCAAF":
                ou_grade = _ncaaf_total(g)
                if ou_grade is not None:
                    pick = "OVER"
            if pick in ("OVER", "UNDER") and ou_grade is not None:
                juice = px.get("over_price" if pick == "OVER" else "under_price")
                if juice is None:
                    stats["total_no_juice"] += 1
                    juice = _STANDARD_JUICE
                _add(
                    buckets["total_ou"],
                    american_unit_profit(juice, bool(ou_grade)),
                )
    labels = {name: _fmt(units, n) for name, (units, n) in buckets.items()}
    _log(
        "nba roi sample",
        {"sport": sport_u, "stats": stats, "labels": labels, "start": NBA_BOOK_ROI_START},
        "A",
    )
    return labels


_PRICE_CACHE = {}


def cached_prices(db_path=None, sport="NBA"):
    sport = str(sport or "NBA").upper()
    path = db_path or os.environ.get("DATABASE") or ""
    if not path:
        data = "/data/sports_predictions_original.db"
        local = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sports_predictions_original.db")
        path = data if os.path.isfile(data) else local
    key = (path, sport)
    hit = _PRICE_CACHE.get(key)
    if hit is None:
        hit = load_prices(path, sport)
        _PRICE_CACHE[key] = hit
    return hit


def label_for_bets(rows, db_path=None):
    """rows are (game_id, 'home'|'away', won) or with date, home, away after that."""
    by_id, by_teams = cached_prices(db_path)
    units = 0.0
    n = 0
    missed = 0
    for row in rows:
        gid, side, won = row[0], row[1], row[2]
        game = {"game_id": gid}
        if len(row) > 5:
            game["date"] = row[3]
            game["home"] = row[4]
            game["away"] = row[5]
        px = _price_for(game, by_id, by_teams) or {}
        price = px.get("home_ml") if side == "home" else px.get("away_ml")
        profit = american_unit_profit(price, won)
        if profit is None:
            missed += 1
            continue
        units += profit
        n += 1
    return _fmt(units, n), n, missed


_WEEK_BOOK = contextvars.ContextVar("book_roi_week", default=None)

ODDS_SPORTS = frozenset({
    "NBA", "NHL", "NFL", "MLB", "NCAAF", "NCAAB", "NCAAW", "WNBA", "SOCCER",
})


def begin_results_roi():
    """Drop a previous request's week labels before this results build."""
    _WEEK_BOOK.set(None)


def take_week_book():
    labels = _WEEK_BOOK.get()
    _WEEK_BOOK.set(None)
    return labels


def stamp_windows(daily_tally, weekly_tally, roi_cards, daily_results, db_path, night, week_start, week_end, sport="NBA"):
    """Book ROI for Last Night and the Last 7 window only. Season stays win-loss."""
    sport_u = str(sport or "NBA").upper()
    by_id, by_teams = cached_prices(db_path, sport_u)
    night_s = str(night or "")[:10]
    start_s = str(week_start or "")[:10]
    end_s = str(week_end or "")[:10]
    night_labels = running_roi(daily_results, by_id, by_teams, night_s, night_s, sport=sport_u)
    week_labels = running_roi(daily_results, by_id, by_teams, start_s, end_s, sport=sport_u)
    _WEEK_BOOK.set(week_labels)
    _apply(daily_tally, night_labels)
    _apply(weekly_tally, week_labels)
    if isinstance(roi_cards, dict):
        weekly = {
            "moneyline": week_labels.get("ensemble"),
            "spread": week_labels.get("spread"),
            "total": week_labels.get("total_ou"),
        }
        for market, text in weekly.items():
            block = (roi_cards.get(market) or {}).get("weekly")
            if isinstance(block, dict) and text:
                block["book_roi"] = text
    _log(
        "nba window roi",
        {"sport": sport_u, "night": night_s, "week": [start_s, end_s], "night_labels": night_labels, "week_labels": week_labels},
        "A",
    )
    return night_labels, week_labels


def _apply(board, labels):
    if not isinstance(board, dict):
        return
    for key, text in labels.items():
        bucket = board.get(key)
        if isinstance(bucket, dict) and text:
            bucket["book_roi"] = text
