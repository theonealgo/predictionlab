"""Dogs page: Predictions (open underdog picks) + Results (graded tracker)."""
from __future__ import annotations

import threading
import time
from collections import defaultdict
from datetime import date, timedelta

from flask import Blueprint, jsonify, render_template, request

from . import money, scan, store

bp = Blueprint("dogs_tracker", __name__)

_MARKETS = {
    "": "All markets",
    "moneyline": "Straight up (underdog ML)",
    "spread": "Underdog spread (PL or XSharp)",
    "total": "Total (PL or XSharp)",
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
_SYNC_EVERY_SEC = 900  # never scan the main DB on every visitor hit


def _today_et() -> date:
    try:
        return scan._today_et()
    except Exception:
        return date.today()


def _pending_today_count() -> int:
    """How many open underdog rows exist for today (ET)."""
    today = _today_et().isoformat()
    try:
        with store.session() as conn:
            row = conn.execute(
                """SELECT COUNT(*) FROM dog_picks
                   WHERE result='pending' AND game_date = ?
                     AND market IN ('moneyline','spread')
                     AND NOT (model_id = 'ensemble' AND market IN ('spread','total'))""",
                (today,),
            ).fetchone()
            return int((row[0] if row else 0) or 0)
    except Exception:
        return 0


def _maybe_sync(*, since: str, until: str, force: bool = False) -> dict:
    """At most one Dogs scan per 15 minutes — page views must stay cheap.

    force=True bypasses the throttle (empty board after deploy / ?refresh=1).
    """
    global _LAST_SYNC
    now = time.time()
    if not force and now - _LAST_SYNC < _SYNC_EVERY_SEC:
        return {"inserted": 0, "settled": 0, "skipped": True, "since": since, "until": until}
    with _SYNC_LOCK:
        if not force and time.time() - _LAST_SYNC < _SYNC_EVERY_SEC:
            return {"inserted": 0, "settled": 0, "skipped": True, "since": since, "until": until}
        try:
            info = scan.sync(since=since, until=until)
        except Exception as exc:
            info = {"error": str(exc), "inserted": 0, "settled": 0, "since": since, "until": until}
        _LAST_SYNC = time.time()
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
    # Results default = last 7 days only (never 30 — that loaded thousands of rows).
    start = (request.args.get("start") or "").strip() or (today - timedelta(days=7)).isoformat()
    end = (request.args.get("end") or "").strip() or today.isoformat()
    # Cap Results window at 14 days even if someone passes a huge range.
    try:
        start_d = date.fromisoformat(start[:10])
        end_d = date.fromisoformat(end[:10])
        if end_d < start_d:
            start_d, end_d = end_d, start_d
        if (end_d - start_d).days > 14:
            start_d = end_d - timedelta(days=14)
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
    return sport, model, market, start, end, tab, offset, limit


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


def _prediction_games(sport: str, model: str, market: str) -> tuple[list[dict], list[str]]:
    """Today's underdog ML/spread picks for one sport ( Predictions tab )."""
    today = _today_et().isoformat()
    where = [
        "game_date = ?",
        "result = 'pending'",
        "market IN ('moneyline', 'spread')",  # underdogs only — totals stay on Results
        "NOT (model_id = 'ensemble' AND market IN ('spread', 'total'))",
    ]
    params: list = [today]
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
            "AND market IN ('moneyline','spread') AND game_date = ? ORDER BY sport",
            (today,),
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
            "event": f"{away} @ {home}",
            "href": f"/{sp.lower()}-predictions",
            "picks": [{
                "market": _MARKETS.get(p["market"], p["market"]),
                "model": _display_model_name(p["model_id"], p["model_name"]),
                "label": p["selection"],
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
    if market in ("moneyline", "spread", "total"):
        where.append("market = ?")
        params.append(market)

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


@bp.route("/dogs/api/selections")
def dogs_selections_api():
    """JSON page of Results selections (Load more). Aggregates stay on the HTML page."""
    sport, model, market, start, end, _tab, offset, limit = _filters()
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
    sport, model, market, start, end, tab, offset, limit = _filters()
    today = _today_et()
    today_s = today.isoformat()
    # Always drop future pending rows left by the old 7-day Dogs board.
    try:
        pruned_future = scan.prune_future_pending()
    except Exception:
        pruned_future = 0

    # Predictions tab: never scan the main DB on the visitor thread — that
    # wedged gunicorn after empty dogs.db. Empty board → queue a background warm
    # sync; ?refresh=1 still forces a throttled sync.
    force_refresh = (request.args.get("refresh") or "").strip() in ("1", "true", "yes")
    empty_today = _pending_today_count() == 0
    if tab == "predictions" and not force_refresh:
        sync_info = {"inserted": 0, "settled": 0, "skipped": True, "read_only": True}
        if empty_today:
            def _bg():
                try:
                    _maybe_sync(since=today_s, until=today_s, force=True)
                except Exception:
                    pass
            threading.Thread(target=_bg, name="dogs-empty-warm", daemon=True).start()
            sync_info["queued_warm"] = True
    elif tab == "predictions":
        sync_info = _maybe_sync(since=today_s, until=today_s, force=True)
    else:
        # Results: throttle; ?refresh=1 may force.
        sync_info = _maybe_sync(
            since=(today - timedelta(days=2)).isoformat(),
            until=today_s,
            force=force_refresh,
        )

    sport_counts = _today_sport_counts()
    if not sport:
        sport = _default_today_sport(sport_counts) or "NBA"
    if pruned_future:
        sync_info = dict(sync_info or {})
        sync_info["pruned_future"] = pruned_future

    dropped = 0
    try:
        with store.session() as conn:
            dropped = _drop_fake_consensus_lines(conn)
    except Exception:
        dropped = 0
    if dropped:
        sync_info = dict(sync_info or {})
        sync_info["dropped_fake_consensus"] = dropped
    pred_games, pred_sports = _prediction_games(sport, model, market if market != "total" else "")
    pred_days: dict[str, list] = defaultdict(list)
    for g in pred_games:
        pred_days[g["date"]].append(g)
    prediction_days = sorted(pred_days.items())

    sport_track = [
        {
            "key": key,
            "icon": _SPORT_ICON.get(key, ""),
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
        "moneyline": _summarize([]),
        "spread": _summarize([]),
        "total": _summarize([]),
    }
    overall = _summarize([])
    if tab == "results":
        rows, sports, models = _load_results_rows(sport, model, market, start, end)
        rows_total = len(rows)
        next_offset = 0 if rows_total else None
        overall = _summarize(rows)
        ml_all = [r for r in rows if r["market"] == "moneyline"]
        sp_all = [r for r in rows if r["market"] == "spread"]
        tot_all = [r for r in rows if r["market"] == "total"]
        by_category = {
            "moneyline": {**_summarize(ml_all), "n": len(ml_all), "label": "Underdog Moneyline"},
            "spread": {**_summarize(sp_all), "n": len(sp_all), "label": "Underdog Spreads"},
            "total": {**_summarize(tot_all), "n": len(tot_all), "label": "Game Totals (O/U)"},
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

        # PL + XSharp line underdogs (spread + total combined per model).
        # Stored model_id: efficiency = Prediction Lab line, xgboost = XSharp.
        for mid, label in (("efficiency", "Prediction Lab"), ("xgboost", "XSharp")):
            if model and model != mid:
                continue
            subset = [
                r for r in rows
                if r["model_id"] == mid and r["market"] in ("spread", "total")
            ]
            if not subset:
                continue
            summ = _summarize(subset)
            by_line_model.append({
                "model_id": mid,
                "model_name": label,
                **summ,
                "n": len(subset),
            })

        # By market: PL and XSharp kept separate for spread and for total.
        for mkt, mid, label, short in (
            ("spread", "efficiency", "Underdog spread — Prediction Lab", "Prediction Lab"),
            ("spread", "xgboost", "Underdog spread — XSharp", "XSharp"),
            ("total", "efficiency", "Total — Prediction Lab", "Prediction Lab"),
            ("total", "xgboost", "Total — XSharp", "XSharp"),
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
            if mkt == "spread":
                by_spread_model.append(entry)
            else:
                by_total_model.append(entry)

    all_sports = list(SPORT_TRACK)
    # Always offer all six site models in the filter (not only ones already graded).
    display_models = [
        {
            "model_id": mid,
            "model_name": _display_model_name(mid, name),
        }
        for mid, name, _ck, _col in scan.MODELS
    ]

    return render_template(
        "dogs.html",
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
        markets=_MARKETS,
        filters={"sport": sport, "model": model, "market": market, "start": start, "end": end, "tab": tab},
        sync=sync_info,
        unit=money.fmt_money(money.UNIT_STAKE_CENTS),
    )
