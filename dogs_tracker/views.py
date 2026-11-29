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
    "moneyline": "Dog moneyline (+ odds)",
    "spread": "Dog spread (PL / XSharp)",
    "total": "Total O/U (PL / XSharp)",
}

_PAGE_SIZE = 50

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


def _maybe_sync(*, since: str, until: str) -> dict:
    """At most one Dogs scan per 15 minutes — page views must stay cheap."""
    global _LAST_SYNC
    now = time.time()
    if now - _LAST_SYNC < _SYNC_EVERY_SEC:
        return {"inserted": 0, "settled": 0, "skipped": True, "since": since, "until": until}
    with _SYNC_LOCK:
        if time.time() - _LAST_SYNC < _SYNC_EVERY_SEC:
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
    today = date.today()
    sport = (request.args.get("sport") or "").strip().upper()
    model = (request.args.get("model") or "").strip()
    market = (request.args.get("market") or "").strip().lower()
    start = (request.args.get("start") or "").strip() or (today - timedelta(days=30)).isoformat()
    end = (request.args.get("end") or "").strip() or today.isoformat()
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
    limit = max(1, min(limit, 200))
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
        "record": f"{wins}-{losses}-{pushes}",
        "win_pct": f"{100 * wins / decided:.1f}%" if decided else "—",
        "profit": money.fmt_money(profit) if priced or pushes else "—",
        "profit_cents": profit,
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
    today = date.today().isoformat()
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
    today = date.today().isoformat()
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
    where = [
        "game_date >= ?",
        "game_date <= ?",
        "NOT (model_id = 'ensemble' AND market IN ('spread', 'total'))",
    ]
    params: list = [start, end]
    if sport:
        where.append("sport = ?")
        params.append(sport)
    if model:
        where.append("model_id = ?")
        params.append(model)
    if market in ("moneyline", "spread", "total"):
        where.append("market = ?")
        params.append(market)

    sql = f"SELECT * FROM dog_picks WHERE {' AND '.join(where)} ORDER BY game_date DESC, id DESC"
    with store.session() as conn:
        rows = [dict(r) for r in conn.execute(sql, params)]
        sports = [r[0] for r in conn.execute(
            "SELECT DISTINCT sport FROM dog_picks ORDER BY sport")]
        models = [dict(r) for r in conn.execute(
            "SELECT DISTINCT model_id, model_name FROM dog_picks "
            "WHERE NOT (model_id = 'ensemble' AND market IN ('spread', 'total')) "
            "ORDER BY model_name")]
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
    today = date.today()
    today_s = today.isoformat()
    sport_counts = _today_sport_counts()
    if tab == "predictions" and not sport:
        sport = _default_today_sport(sport_counts)

    # Cheap window: today for Predictions. Results settle uses a short lookback
    # and is throttled so a visitor never scans 45 days of the main DB.
    if tab == "predictions":
        sync_info = _maybe_sync(since=today_s, until=today_s)
    else:
        sync_info = _maybe_sync(
            since=(today - timedelta(days=3)).isoformat(),
            until=today_s,
        )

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
    next_offset = None
    by_model = []
    by_market = []
    overall = _summarize([])
    if tab == "results":
        rows, sports, models = _load_results_rows(sport, model, market, start, end)
        chronological = sorted(rows, key=lambda r: (r["game_date"], r["id"]))
        running = 0
        run_map = {}
        for r in chronological:
            if r["result"] in ("win", "loss", "push") and r["profit_cents"] is not None:
                running += int(r["profit_cents"])
                run_map[r["id"]] = running
        view_rows = [_view_row(r, run_map) for r in rows[offset: offset + limit]]
        rows_total = len(rows)
        next_offset = offset + len(view_rows) if offset + len(view_rows) < rows_total else None
        seen_ids = set()
        for mid, name in [(m["model_id"], m["model_name"]) for m in models] or [
            (m[0], m[1]) for m in scan.MODELS
        ]:
            if mid in seen_ids:
                continue
            seen_ids.add(mid)
            subset = [r for r in rows if r["model_id"] == mid]
            if not subset:
                continue
            if model and model != mid:
                continue
            summ = _summarize(subset)
            by_model.append({
                "model_id": mid,
                "model_name": _display_model_name(mid, name),
                **summ,
                "n": len(subset),
            })
        for key, label in (
            ("moneyline", "Dog moneyline (+ odds)"),
            ("spread", "Dog spread (PL / XSharp)"),
            ("total", "Total O/U (PL / XSharp)"),
        ):
            subset = [r for r in rows if r["market"] == key]
            by_market.append({"market": key, "label": label, **_summarize(subset), "n": len(subset)})
        overall = _summarize(rows)

    all_sports = list(SPORT_TRACK)
    display_models = []
    seen_m = set()
    for m in models or [{"model_id": x[0], "model_name": x[1]} for x in scan.MODELS]:
        mid = m["model_id"]
        if mid in seen_m:
            continue
        seen_m.add(mid)
        display_models.append({
            "model_id": mid,
            "model_name": _display_model_name(mid, m.get("model_name") or ""),
        })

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
        by_model=by_model,
        by_market=by_market,
        sports=all_sports,
        models=display_models,
        markets=_MARKETS,
        filters={"sport": sport, "model": model, "market": market, "start": start, "end": end, "tab": tab},
        sync=sync_info,
        unit=money.fmt_money(money.UNIT_STAKE_CENTS),
    )
