"""Dogs page: Predictions (open underdog picks) + Results (graded tracker)."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from flask import Blueprint, render_template, request

from . import money, scan, store

bp = Blueprint("dogs_tracker", __name__)

_MARKETS = {
    "": "All markets",
    "moneyline": "Underdog moneyline",
    "spread": "Underdog spread",
    "total": "Totals (separate)",
}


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
    return sport, model, market, start, end, tab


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


def _prediction_games(sport: str, model: str, market: str) -> tuple[list[dict], list[str]]:
    """Open underdog ML/spread picks grouped like All Sports Predictions cards."""
    today = date.today().isoformat()
    until = (date.today() + timedelta(days=scan.LOOKAHEAD_DAYS)).isoformat()
    where = [
        "game_date >= ?",
        "game_date <= ?",
        "result = 'pending'",
        "market IN ('moneyline', 'spread')",  # underdogs only — totals stay on Results
    ]
    params: list = [today, until]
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
        "ORDER BY game_date ASC, sport ASC, id ASC"
    )
    with store.session() as conn:
        rows = [dict(r) for r in conn.execute(sql, params)]
        sports = [r[0] for r in conn.execute(
            "SELECT DISTINCT sport FROM dog_picks WHERE result='pending' "
            "AND market IN ('moneyline','spread') AND game_date >= ? ORDER BY sport",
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
                "model": p["model_name"],
                "label": p["selection"],
                "odds": money.fmt_american(p["american_odds"]),
            } for p in picks],
        })
    return games, sports


@bp.route("/dogs")
@bp.route("/dogs-picks")
def dogs_page():
    sport, model, market, start, end, tab = _filters()
    today = date.today()
    sync_until = max(end, (today + timedelta(days=scan.LOOKAHEAD_DAYS)).isoformat())
    try:
        sync_info = scan.sync(since=min(start, (today - timedelta(days=45)).isoformat()),
                              until=sync_until)
    except Exception as exc:
        sync_info = {"error": str(exc), "inserted": 0, "settled": 0}

    pred_games, pred_sports = _prediction_games(sport, model, market if market != "total" else "")
    pred_days: dict[str, list] = defaultdict(list)
    for g in pred_games:
        pred_days[g["date"]].append(g)
    prediction_days = sorted(pred_days.items())

    where = ["game_date >= ?", "game_date <= ?"]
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
            "SELECT DISTINCT model_id, model_name FROM dog_picks ORDER BY model_name")]

    chronological = sorted(rows, key=lambda r: (r["game_date"], r["id"]))
    running = 0
    run_map = {}
    for r in chronological:
        if r["result"] in ("win", "loss", "push") and r["profit_cents"] is not None:
            running += int(r["profit_cents"])
            run_map[r["id"]] = running

    view_rows = []
    for r in rows:
        view_rows.append({
            **r,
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
        })

    by_model = []
    for mid, name in [(m["model_id"], m["model_name"]) for m in models] or [
        (m[0], m[1]) for m in scan.MODELS
    ]:
        subset = [r for r in rows if r["model_id"] == mid]
        if not subset and model and model != mid:
            continue
        summ = _summarize(subset)
        by_model.append({"model_id": mid, "model_name": name, **summ, "n": len(subset)})

    by_market = []
    for key, label in (("moneyline", "Underdog moneyline"),
                       ("spread", "Underdog spread"),
                       ("total", "Totals")):
        subset = [r for r in rows if r["market"] == key]
        by_market.append({"market": key, "label": label, **_summarize(subset), "n": len(subset)})

    overall = _summarize(rows)
    all_sports = sorted(set(sports or list(scan.TEAM_SPORTS)) | set(pred_sports))
    return render_template(
        "dogs.html",
        tab=tab,
        prediction_days=prediction_days,
        prediction_count=sum(len(g["picks"]) for g in pred_games),
        prediction_games=len(pred_games),
        rows=view_rows,
        overall=overall,
        by_model=by_model,
        by_market=by_market,
        sports=all_sports,
        models=models or [{"model_id": m[0], "model_name": m[1]} for m in scan.MODELS],
        markets=_MARKETS,
        filters={"sport": sport, "model": model, "market": market, "start": start, "end": end, "tab": tab},
        sync=sync_info,
        unit=money.fmt_money(money.UNIT_STAKE_CENTS),
    )
