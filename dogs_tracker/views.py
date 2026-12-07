"""Dogs page: Predictions (open underdog picks) + Results (graded tracker)."""
from __future__ import annotations

import threading
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from flask import Blueprint, jsonify, render_template, request

from . import money, scan, store

bp = Blueprint("dogs_tracker", __name__)

def _today_et() -> date:
    """Dogs slate dates follow America/New_York (UTC midnight must not flip the board early)."""
    return datetime.now(ZoneInfo('America/New_York')).date()



_MARKETS = {
    "": "All markets",
    "moneyline": "Straight up (underdog ML)",
    "spread": "Underdog spread (PL or XSharp)",
    # totals are not underdogs — never offered on Dogs
}

_PAGE_SIZE = 10  # selections load on click; keep each fetch tiny

# Same 13 sports as live predictions / site chrome.
SPORT_TRACK = (
    "NBA", "NFL", "NHL", "MLB", "NCAAB", "NCAAF", "NCAAW",
    "WNBA", "CFL", "SOCCER", "TENNIS", "UFC", "GOLF",
)
_SPORT_ICON = {
    "NBA": "🏀", "NFL": "🏈", "NHL": "🏒", "MLB": "⚾",
    "NCAAB": "🏀", "NCAAF": "🏈", "NCAAW": "🏀",
    "WNBA": "🏀", "CFL": "🏈", "SOCCER": "⚽",
    "TENNIS": "🎾", "UFC": "🥊", "GOLF": "⛳",
}

_SYNC_LOCK = threading.Lock()
_LAST_SYNC = 0.0
_LAST_SYNC_WINDOW = ("", "")
_SYNC_EVERY_SEC = 900  # never scan the main DB on every visitor hit


def _maybe_sync(*, since: str, until: str, force: bool = False) -> dict:
    """At most one Dogs scan per 15 minutes for the same dates.

    A different From/To is not skipped. The old 2-day scan was leaving a
    chosen week empty (NCAAF Nov 26–28 never got written).
    """
    global _LAST_SYNC, _LAST_SYNC_WINDOW
    now = time.time()
    same = _LAST_SYNC_WINDOW == (since, until)
    if not force and same and now - _LAST_SYNC < _SYNC_EVERY_SEC:
        return {"inserted": 0, "settled": 0, "skipped": True, "since": since, "until": until}
    with _SYNC_LOCK:
        if not force and _LAST_SYNC_WINDOW == (since, until) and time.time() - _LAST_SYNC < _SYNC_EVERY_SEC:
            return {"inserted": 0, "settled": 0, "skipped": True, "since": since, "until": until}
        try:
            info = scan.sync(since=since, until=until)
        except Exception as exc:
            info = {"error": str(exc), "inserted": 0, "settled": 0, "since": since, "until": until}
        _LAST_SYNC = time.time()
        _LAST_SYNC_WINDOW = (since, until)
        return info


def _display_model_name(model_id: str, model_name: str) -> str:
    if model_id == "ensemble" or (model_name or "").strip() in ("Sharp Consensus", "Market Consensus"):
        return "Market Consensus"
    return model_name or model_id


def _filters():
    today = _today_et()
    sport = (request.args.get("sport") or "").strip().upper()
    model = (request.args.get("model") or "").strip()
    market = (request.args.get("market") or "").strip().lower()
    # Results default = last 7 days. Cap at 45 so Apply Filters can widen the board.
    start = (request.args.get("start") or "").strip() or (today - timedelta(days=7)).isoformat()
    end = (request.args.get("end") or "").strip() or today.isoformat()
    try:
        start_d = date.fromisoformat(start[:10])
        end_d = date.fromisoformat(end[:10])
        if end_d < start_d:
            start_d, end_d = end_d, start_d
        if (end_d - start_d).days > 45:
            start_d = end_d - timedelta(days=45)
        start, end = start_d.isoformat(), end_d.isoformat()
    except ValueError:
        start = (today - timedelta(days=7)).isoformat()
        end = today.isoformat()
    tab = (request.args.get("tab") or "predictions").strip().lower()
    if tab not in ("predictions", "results"):
        tab = "predictions"
    try:
        offset = max(0, int(request.args.get("offset") or 0))
    except (TypeError, ValueError):
        offset = 0
    try:
        limit = int(request.args.get("limit") or _PAGE_SIZE)
    except (TypeError, ValueError):
        limit = _PAGE_SIZE
    limit = max(1, min(limit, 10))
    try:
        days = int(request.args.get("days") or 0)
    except (TypeError, ValueError):
        days = 0
    days = 0 if days < 0 else min(days, 2)
    embed = (request.args.get("embed") or "").strip().lower() in ("1", "true", "yes")
    return sport, model, market, start, end, tab, offset, limit, days, embed


def _summarize(rows) -> dict:
    wins = losses = pushes = pending = 0
    profit = 0
    staked = 0
    priced = 0
    for r in rows:
        res = r["result"]
        if res == "win":
            wins += 1
        elif res == "loss":
            losses += 1
        elif res == "push":
            pushes += 1
        else:
            pending += 1
        if res in ("win", "loss", "push") and r["american_odds"] is not None and r["profit_cents"] is not None:
            profit += int(r["profit_cents"])
            if res != "push":
                staked += int(r["stake_cents"] or money.UNIT_STAKE_CENTS)
                priced += 1
        elif res in ("win", "loss") and r["american_odds"] is None:
            pass  # graded without price — excluded from ROI
    decided = wins + losses
    return {
        "wins": wins,
        "losses": losses,
        "pushes": pushes,
        "pending": pending,
        "graded": wins + losses + pushes,
        "record": f"{wins}-{losses}-{pushes}",
        "win_pct": f"{100 * wins / decided:.1f}%" if decided else "—",
        "win_rate_num": (100.0 * wins / decided) if decided else 0.0,
        "profit": money.fmt_money(profit) if priced or pushes else "—",
        "profit_cents": profit,
        "units": profit / float(money.UNIT_STAKE_CENTS),
        "roi": f"{100 * profit / staked:.1f}%" if staked else "—",
        "priced": priced,
        "unpriced": sum(1 for r in rows if r["result"] in ("win", "loss") and r["american_odds"] is None),
    }


def _drop_fake_consensus_lines(conn) -> int:
    """Remove Market Consensus spread/total clones (they were PL copies)."""
    cur = conn.execute(
        "DELETE FROM dog_picks WHERE model_id = 'ensemble' AND market IN ('spread', 'total')"
    )
    return int(cur.rowcount or 0)


def _today_sport_counts() -> dict[str, int]:
    today = _today_et().isoformat()
    counts: dict[str, int] = {}
    try:
        with store.session() as conn:
            for sport, n in conn.execute(
                """SELECT sport, COUNT(DISTINCT game_id) FROM dog_picks
                   WHERE result='pending' AND game_date = ?
                     AND market IN ('moneyline','spread')
                     AND NOT (model_id = 'ensemble' AND market IN ('spread','total'))
                   GROUP BY sport""",
                (today,),
            ):
                counts[str(sport or "").upper()] = int(n or 0)
    except Exception:
        pass
    return counts


def _default_today_sport(counts: dict[str, int]) -> str:
    for key in SPORT_TRACK:
        if counts.get(key):
            return key
    return "NBA"


def _prediction_games(sport: str, model: str, market: str, *, days: int = 0) -> tuple[list[dict], list[str]]:
    """Underdog ML/spread picks for one sport (Predictions tab). days=2 includes next two ET days."""
    today = _today_et()
    end = (today + timedelta(days=max(0, int(days or 0)))).isoformat()
    today_s = today.isoformat()
    where = [
        "game_date >= ?" if end != today_s else "game_date = ?",
        "result = 'pending'",
        "market IN ('moneyline', 'spread')",  # underdogs only — totals stay on Results
        "NOT (model_id = 'ensemble' AND market IN ('spread', 'total'))",
    ]
    params: list = [today_s]
    if end != today_s:
        where.insert(1, "game_date <= ?")
        params.append(end)
    if sport:
        where.append("sport = ?")
        params.append(sport)
    if model:
        where.append("model_id = ?")
        params.append(model)
    if market in ("moneyline", "spread"):
        where.append("market = ?")
        params.append(market)

    sql = (
        f"SELECT * FROM dog_picks WHERE {' AND '.join(where)} "
        "ORDER BY sport ASC, id ASC"
    )
    with store.session() as conn:
        rows = [dict(r) for r in conn.execute(sql, params)]
        sports = [r[0] for r in conn.execute(
            "SELECT DISTINCT sport FROM dog_picks WHERE result='pending' "
            "AND market IN ('moneyline','spread') AND game_date >= ? AND game_date <= ? ORDER BY sport",
            (today_s, end),
        )]

    by_game: dict[tuple, list] = defaultdict(list)
    for r in rows:
        key = (r["game_date"], r["sport"], r["game_id"], r["away_team"], r["home_team"])
        by_game[key].append(r)

    games = []
    for (gdate, sp, gid, away, home), picks in sorted(by_game.items()):
        games.append({
            "date": gdate,
            "sport": sp,
            "game_id": gid,
            "away": away,
            "home": home,
            "event": f"{away} @ {home}",
            "href": f"/{sp.lower()}-predictions",
            "picks": [{
                "market_key": p["market"],
                "market": _MARKETS.get(p["market"], p["market"]),
                "model_id": p["model_id"],
                "model": _display_model_name(p["model_id"], p["model_name"]),
                "label": p["selection"],
                "team": (p.get("away_team") if p.get("pick_side") == "AWAY"
                         else p.get("home_team") if p.get("pick_side") == "HOME"
                         else ""),
                "odds": money.fmt_american(p["american_odds"]),
            } for p in picks],
        })
    return games, sports


def _view_row(r: dict, run_map: dict) -> dict:
    return {
        **r,
        "model_name": _display_model_name(r["model_id"], r.get("model_name") or ""),
        "matchup": f"{r['away_team']} @ {r['home_team']}",
        "market_label": _MARKETS.get(r["market"], r["market"]),
        "odds": money.fmt_american(r["american_odds"]),
        "result_label": (r["result"] or "pending").capitalize(),
        "profit": money.fmt_money(r["profit_cents"]) if r["profit_cents"] is not None else (
            "—" if r["result"] == "pending" else "Unavailable"),
        "running": money.fmt_money(run_map[r["id"]]) if r["id"] in run_map else "—",
        "score": (
            f"{r['away_team']} {r['away_score']} – {r['home_team']} {r['home_score']}"
            if r.get("home_score") is not None and r.get("away_score") is not None else ""
        ),
    }


def _load_results_rows(sport: str, model: str, market: str, start: str, end: str):
    """Load Results for one sport + ≤14-day window. Cap rows so RAM stays flat."""
    where = [
        "game_date >= ?",
        "game_date <= ?",
        "NOT (model_id = 'ensemble' AND market IN ('spread', 'total'))",
    ]
    params: list = [start, end]
    # Sport is required on Results — all-sports dumps are how the disk filled.
    if not sport:
        sport = "NBA"
    where.append("sport = ?")
    params.append(sport)
    if model:
        where.append("model_id = ?")
        params.append(model)
    if market in ("moneyline", "spread"):
        where.append("market = ?")
        params.append(market)
    else:
        # Dogs results never include game totals.
        where.append("market IN ('moneyline', 'spread')")

    clause = " AND ".join(where)
    # Hard cap: never pull more than 2k rows into the request (page still paginates).
    sql = (
        f"SELECT * FROM dog_picks WHERE {clause} "
        f"ORDER BY game_date DESC, id DESC LIMIT 2000"
    )
    with store.session() as conn:
        rows = [dict(r) for r in conn.execute(sql, params)]
        sports = list(SPORT_TRACK)
        models = [dict(r) for r in conn.execute(
            "SELECT DISTINCT model_id, model_name FROM dog_picks "
            "WHERE sport = ? AND NOT (model_id = 'ensemble' AND market IN ('spread', 'total')) "
            "ORDER BY model_name",
            (sport,),
        )]
    return rows, sports, models



def _live_books_map(sport: str) -> dict[str, dict]:
    """Latest posted books ML/spread per game_id (betting_lines, then price_snapshots).

    Used by the Dogs board so face Market Odds / underdog side follow the book,
    not a stale lock-card moneyline (NHL Philly/Toronto case).
    """
    import sqlite3
    from contextlib import closing

    out: dict[str, dict] = {}
    if not sport:
        return out
    try:
        path = scan._main_db()
        with closing(scan._ro(path)) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "betting_lines" in tables:
                for r in conn.execute(
                    """SELECT game_id, home_moneyline, away_moneyline, spread, fetched_at, source
                       FROM betting_lines WHERE sport = ?""",
                    (sport,),
                ):
                    gid = str(r["game_id"] or "")
                    if not gid:
                        continue
                    out[gid] = {
                        "game_id": gid,
                        "home_ml": money.parse_american(r["home_moneyline"]),
                        "away_ml": money.parse_american(r["away_moneyline"]),
                        "spread": float(r["spread"]) if r["spread"] is not None else None,
                        "captured_at": str(r["fetched_at"] or ""),
                        "source": str(r["source"] or "betting_lines"),
                    }
            if "price_snapshots" in tables:
                for r in conn.execute(
                    """SELECT game_id, home_ml, away_ml, spread, captured_at, provider
                       FROM price_snapshots
                       WHERE sport = ?
                       ORDER BY captured_at""",
                    (sport,),
                ):
                    gid = str(r["game_id"] or "")
                    if not gid:
                        continue
                    # Later snapshot wins when present.
                    prev = out.get(gid) or {"game_id": gid}
                    home = money.parse_american(r["home_ml"])
                    away = money.parse_american(r["away_ml"])
                    if home is not None:
                        prev["home_ml"] = home
                    if away is not None:
                        prev["away_ml"] = away
                    if r["spread"] is not None:
                        try:
                            prev["spread"] = float(r["spread"])
                        except (TypeError, ValueError):
                            pass
                    prev["captured_at"] = str(r["captured_at"] or prev.get("captured_at") or "")
                    prev["source"] = str(r["provider"] or "price_snapshots")
                    out[gid] = prev
    except Exception:
        return out
    return out


def _dog_side_from_mls(away_ml, home_ml) -> str:
    """Return 'away' / 'home' only when that side has a plus price.

    Both prices minus (for example -115 and -105) is not an underdog.
    """
    if away_ml is None or home_ml is None:
        return ""
    try:
        a, h = int(away_ml), int(home_ml)
    except (TypeError, ValueError):
        return ""
    a_plus, h_plus = a > 0, h > 0
    if a_plus and not h_plus:
        return "away"
    if h_plus and not a_plus:
        return "home"
    if a_plus and h_plus and a != h:
        return "away" if a > h else "home"
    return ""


def _ensure_current_filter() -> dict:
    """Rebuild today's plus-side dogs from stored lines. Does not fetch odds."""
    today = _today_et().isoformat()
    info = _maybe_sync(
        since=today, until=today, force=not scan.filter_version_ok(),
    )
    return info or {}


@bp.route("/dogs/api/sport-counts")
def dogs_sport_counts_api():
    """Today's pending underdog game counts by sport (ET) for the React left rail."""
    _ensure_current_filter()
    counts = _today_sport_counts()
    seasons = {}
    try:
        from season_status import espn_in_season
        for key in SPORT_TRACK:
            flag = espn_in_season(key)
            seasons[key] = True if flag is None else bool(flag)
    except Exception:
        seasons = {key: True for key in SPORT_TRACK}
    return jsonify({
        "today": _today_et().isoformat(),
        "counts": {key: int(counts.get(key) or 0) for key in SPORT_TRACK},
        "in_season": seasons,
    })


@bp.route("/dogs/api/live-books")
def dogs_live_books_api():
    """Latest sportsbook ML/spread for one sport — Dogs board corrects face Market Odds."""
    sport, _model, _market, _start, _end, _tab, _offset, _limit, _days, _embed = _filters()
    if not sport:
        sport = _default_today_sport(_today_sport_counts()) or "NBA"
    books = _live_books_map(sport)
    # Attach dog_side for the React filter.
    for row in books.values():
        row["dog_side"] = _dog_side_from_mls(row.get("away_ml"), row.get("home_ml"))
    return jsonify({
        "sport": sport,
        "today": _today_et().isoformat(),
        "books": books,
        "count": len(books),
    })


@bp.route("/dogs/api/prediction-games")
def dogs_prediction_games_api():
    """Pending underdog games for one sport — React DogsPage filters sport cards by game_id."""
    sport, model, market, _start, _end, _tab, _offset, _limit, days, _embed = _filters()
    if not sport:
        sport = _default_today_sport(_today_sport_counts()) or "NBA"
    # Middle column: a model took the plus-money side or the plus-spread side.
    _ensure_current_filter()
    games, _sports = _prediction_games(sport, model, market if market in ("moneyline", "spread") else "", days=days)
    return jsonify({
        "sport": sport,
        "days": int(days or 0),
        "today": _today_et().isoformat(),
        "games": games,
        "game_ids": [g["game_id"] for g in games],
        "empty": len(games) == 0,
    })


@bp.route("/dogs/api/selections")
def dogs_selections_api():
    """JSON page of Results selections (Load more). Aggregates stay on the HTML page."""
    sport, model, market, start, end, _tab, offset, limit, _days, _embed = _filters()
    rows, _sports, _models = _load_results_rows(sport, model, market, start, end)
    chronological = sorted(rows, key=lambda r: (r["game_date"], r["id"]))
    running = 0
    run_map = {}
    for r in chronological:
        if r["result"] in ("win", "loss", "push") and r["profit_cents"] is not None:
            running += int(r["profit_cents"])
            run_map[r["id"]] = running
    page = [_view_row(r, run_map) for r in rows[offset: offset + limit]]
    return jsonify({
        "rows": [{
            "game_date": r["game_date"],
            "model_name": r["model_name"],
            "sport": r["sport"],
            "matchup": r["matchup"],
            "score": r["score"],
            "market_label": r["market_label"],
            "selection": r["selection"],
            "odds": r["odds"],
            "result": r["result"],
            "result_label": r["result_label"],
            "profit": r["profit"],
            "profit_cents": r.get("profit_cents"),
            "running": r["running"],
        } for r in page],
        "offset": offset,
        "limit": limit,
        "total": len(rows),
        "next_offset": offset + len(page) if offset + len(page) < len(rows) else None,
    })


@bp.route("/dogs")
@bp.route("/dogs-picks")
def dogs_page():
    sport, model, market, start, end, tab, offset, limit, days, embed = _filters()
    today = _today_et()
    today_s = today.isoformat()
    # Always drop future pending rows left by the old 7-day Dogs board.
    try:
        pruned_future = scan.prune_future_pending()
    except Exception:
        pruned_future = 0

    sport_counts = _today_sport_counts()
    if not sport:
        sport = _default_today_sport(sport_counts) or "NBA"

    # Predictions tab: read-only by default (no main-DB scan on every visitor).
    # Results tab: tiny throttled settle window only. ?refresh=1 forces a sync.
    force_refresh = (request.args.get("refresh") or "").strip() in ("1", "true", "yes")
    if tab == "predictions" and not force_refresh:
        # Read-only unless today's board is empty — then one throttled sync so
        # the sport rail is not stuck at 0 after a quiet deploy.
        if any(sport_counts.values()):
            sync_info = {"inserted": 0, "settled": 0, "skipped": True, "read_only": True}
        else:
            sync_info = _maybe_sync(since=today_s, until=today_s)
            sport_counts = _today_sport_counts()
    elif tab == "predictions":
        sync_info = _maybe_sync(since=today_s, until=today_s)
        sport_counts = _today_sport_counts()
    else:
        # The dates on the form are the dates that get written and graded.
        sync_info = _maybe_sync(since=start, until=end)
    if pruned_future:
        sync_info = dict(sync_info or {})
        sync_info["pruned_future"] = pruned_future

    dropped = 0
    spread_fix = {}
    try:
        with store.session() as conn:
            dropped = _drop_fake_consensus_lines(conn)
            spread_fix = scan.backfill_spread_prices(conn)
    except Exception:
        dropped = 0
        spread_fix = {}
    if dropped:
        sync_info = dict(sync_info or {})
        sync_info["dropped_fake_consensus"] = dropped
    if spread_fix and (spread_fix.get("spread_odds_filled") or spread_fix.get("spread_profit_filled")):
        sync_info = dict(sync_info or {})
        sync_info.update(spread_fix)
    pred_games, pred_sports = _prediction_games(sport, model, market if market != "total" else "", days=days)
    pred_days: dict[str, list] = defaultdict(list)
    for g in pred_games:
        pred_days[g["date"]].append(g)
    prediction_days = sorted(pred_days.items())

    sport_track = [
        {
            "key": key,
            "icon": "",  # no emoji — left rail matches SportsList text links
            "count": int(sport_counts.get(key) or 0),
            "active": sport == key,
            "href": f"/dogs?tab=predictions&sport={key}",
        }
        for key in SPORT_TRACK
    ]

    rows, sports, models = [], [], []
    view_rows = []
    rows_total = 0
    # Selections start empty — customer presses Load (offset 0). Never SSR 50 rows.
    next_offset = None
    by_su_model = []
    by_line_model = []
    by_market = []
    by_spread_model = []
    by_total_model = []
    by_category = {
        "moneyline": {**_summarize([]), "n": 0, "label": "Underdog Moneyline"},
        "spread": {**_summarize([]), "n": 0, "label": "Underdog Spreads"},
        "total": {**_summarize([]), "n": 0, "label": "Game Totals (O/U)"},
    }
    overall = _summarize([])
    earliest_logged = ""
    if tab == "results":
        # Totals are not underdogs — keep them out of Dogs results entirely.
        if market == "total":
            market = ""
        rows, sports, models = _load_results_rows(sport, model, market, start, end)
        rows = [r for r in rows if r["market"] in ("moneyline", "spread")]
        rows_total = len(rows)
        try:
            with store.session() as conn:
                earliest_logged = str(conn.execute(
                    "SELECT MIN(game_date) FROM dog_picks WHERE sport = ? "
                    "AND market IN ('moneyline','spread')",
                    (sport,),
                ).fetchone()[0] or "")
        except Exception:
            earliest_logged = ""
        next_offset = 0 if rows_total else None
        overall = _summarize(rows)
        ml_all = [r for r in rows if r["market"] == "moneyline"]
        sp_all = [r for r in rows if r["market"] == "spread"]
        by_category = {
            "moneyline": {**_summarize(ml_all), "n": len(ml_all), "label": "Underdog Moneyline"},
            "spread": {**_summarize(sp_all), "n": len(sp_all), "label": "Underdog Spreads"},
        }

        # Straight Up by Model = all 6 models, moneyline underdogs only.
        # Empty models still appear (0 picks) so the board always shows six rows.
        ml_rows = [r for r in rows if r["market"] == "moneyline"]
        for mid, name, _ck, _col in scan.MODELS:
            if model and model != mid:
                continue
            subset = [r for r in ml_rows if r["model_id"] == mid]
            summ = _summarize(subset)
            by_su_model.append({
                "model_id": mid,
                "model_name": _display_model_name(mid, name),
                **summ,
                "n": len(subset),
            })

        # PL + XSharp underdog spreads only (no totals).
        for mid, label in (("efficiency", "Prediction Lab"), ("xgboost", "XSharp")):
            if model and model != mid:
                continue
            subset = [r for r in rows if r["model_id"] == mid and r["market"] == "spread"]
            if not subset:
                continue
            summ = _summarize(subset)
            by_line_model.append({
                "model_id": mid,
                "model_name": label,
                **summ,
                "n": len(subset),
            })

        for mkt, mid, label, short in (
            ("spread", "efficiency", "Underdog spread — Prediction Lab", "Prediction Lab"),
            ("spread", "xgboost", "Underdog spread — XSharp", "XSharp"),
        ):
            if model and model != mid:
                continue
            if market and market != mkt:
                continue
            subset = [r for r in rows if r["market"] == mkt and r["model_id"] == mid]
            entry = {
                "market": mkt,
                "model_id": mid,
                "label": label,
                "model_name": short,
                **_summarize(subset),
                "n": len(subset),
            }
            by_market.append(entry)
            by_spread_model.append(entry)

    all_sports = list(SPORT_TRACK)
    # Always offer all six site models in the filter (not only ones already graded).
    display_models = [
        {
            "model_id": mid,
            "model_name": _display_model_name(mid, name),
        }
        for mid, name, _ck, _col in scan.MODELS
    ]


    # Embed = React column only (no site chrome / live strip / Predictions tabs).
    template = "dogs_embed.html" if embed else "dogs.html"
    markets = {k: v for k, v in _MARKETS.items() if k != "total"}
    return render_template(
        template,
        embed=bool(embed),
        tab=tab,
        prediction_days=prediction_days,
        prediction_count=sum(len(g["picks"]) for g in pred_games),
        prediction_games=len(pred_games),
        prediction_date=today_s,
        sport_track=sport_track,
        active_sport=sport,
        rows=view_rows,
        rows_total=rows_total,
        rows_offset=offset,
        rows_limit=limit,
        rows_next_offset=next_offset,
        overall=overall,
        by_su_model=by_su_model,
        by_line_model=by_line_model,
        by_market=by_market,
        by_spread_model=by_spread_model,
        by_total_model=by_total_model,
        by_category=by_category,
        sports=all_sports,
        models=display_models,
        markets=markets,
        filters={"sport": sport, "model": model, "market": market, "start": start, "end": end, "tab": tab},
        earliest_logged=earliest_logged,
        sync=sync_info,
        unit=money.fmt_money(money.UNIT_STAKE_CENTS),
    )
