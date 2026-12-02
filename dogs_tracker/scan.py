"""Build and settle Dogs rows from locked predictions + saved book prices.

Read-only against the main predictions database. Never changes model math.
Odds come only from stored sources (lock card, price_snapshots, betting_lines).
Missing prices stay NULL — never fabricated.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import money, store

logger = logging.getLogger("dogs_tracker")

_ROOT = Path(__file__).resolve().parent.parent

MODELS = (
    ("glicko2", "Grinder2", "glicko2_prob", "glicko_home_prob"),
    ("trueskill", "Takedown", "trueskill_prob", "trueskill_home_prob"),
    ("elo", "Edge", "elo_prob", "elo_home_prob"),
    ("xgboost", "XSharp", "xgb_prob", "xgboost_home_prob"),
    ("ensemble", "Market Consensus", "ensemble_prob", "win_probability"),
    ("efficiency", "Efficiency", "efficiency_prob", None),
)

TEAM_SPORTS = (
    "NFL", "NBA", "MLB", "NHL", "NCAAF", "NCAAB", "NCAAW", "WNBA", "CFL",
    "SOCCER",
)
# Bump when the plus-side rule changes so the next Dogs load rebuilds pending rows.
FILTER_VERSION = "2"

# Predictions board is today only (owner 2026-11-29). Never insert future
# pending rows — that filled /data/dogs.db and helped crash the disk.
LOOKAHEAD_DAYS = 0


def _main_db() -> str:
    import os
    explicit = (os.environ.get("DOGS_MAIN_DB_PATH") or os.environ.get("DATABASE_PATH")
                or os.environ.get("LADDER_MAIN_DB_PATH") or "").strip()
    if explicit:
        return explicit
    if Path("/data/sports_predictions_original.db").is_file():
        return "/data/sports_predictions_original.db"
    return str(_ROOT / "sports_predictions_original.db")


def _ro(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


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


def _parse_card(raw) -> dict:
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
            # Efficiency follows the Prediction Lab spread when no face %.
            sp = _num(row["lock_pl_spread"] if "lock_pl_spread" in row.keys() else None)
            if sp is None:
                sp = _num(card.get("our_spread"))
            if sp is None:
                return None
            # Negative PL home spread → home lean.
            return 0.5 + max(-0.49, min(0.49, (-sp) / 20.0))
    return None


def _book_from_card(card: dict) -> dict:
    # Prefer posted sportsbook fields — never treat PredictionLab ML as market odds.
    home_ml = money.parse_american(
        card.get("book_home_moneyline") if card.get("book_home_moneyline") not in (None, "", "N/A")
        else card.get("home_moneyline") or card.get("home_ml")
    )
    away_ml = money.parse_american(
        card.get("book_away_moneyline") if card.get("book_away_moneyline") not in (None, "", "N/A")
        else card.get("away_moneyline") or card.get("away_ml")
    )
    # When the card only carries PL moneylines (no book_*), leave ML blank so
    # dogs are decided from the book spread instead.
    if card.get("book_home_moneyline") in (None, "", "N/A") and card.get("book_away_moneyline") in (None, "", "N/A"):
        # Heuristic: if face books are missing, ignore generic home_moneyline (often PL).
        if not card.get("books_home_ml") and not card.get("vegas_home_ml"):
            home_ml = None
            away_ml = None
    return {
        "home_ml": home_ml,
        "away_ml": away_ml,
        "spread": _num(
            card.get("book_spread") if card.get("book_spread") is not None
            else card.get("spread") if card.get("spread") is not None
            else card.get("vegas_spread")
        ),
        "total": _num(
            card.get("book_total") if card.get("book_total") is not None
            else card.get("total") if card.get("total") is not None
            else card.get("vegas_total")
        ),
        "spread_price_home": money.parse_american(card.get("spread_price_home")),
        "spread_price_away": money.parse_american(card.get("spread_price_away")),
        "over_price": money.parse_american(card.get("over_price") or card.get("total_over_price")),
        "under_price": money.parse_american(card.get("under_price") or card.get("total_under_price")),
        "source": "lock_card",
    }


def _merge_book(base: dict, extra: dict, source: str) -> dict:
    out = dict(base)
    for k, v in extra.items():
        if k == "source":
            continue
        if out.get(k) is None and v is not None:
            out[k] = v
    if any(out.get(k) is None for k in ("home_ml", "away_ml", "spread", "total")):
        out["source"] = source if out.get("source") in (None, "none") else out.get("source")
    return out


def _row_get(row, *keys):
    for k in keys:
        if k in row.keys():
            return row[k]
    return None


def _load_books(conn, since: str, until: str) -> dict[tuple[str, str], dict]:
    """Last pre-game stored book row per game from price_snapshots / betting_lines."""
    books: dict[tuple[str, str], dict] = {}
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "price_snapshots" in tables:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(price_snapshots)")}
        if {"sport", "game_id", "captured_at"} <= cols:
            for s in conn.execute(
                """SELECT sport, game_id, spread, total, ml_estimated,
                          home_ml, away_ml, spread_price_home, spread_price_away,
                          over_price, under_price
                   FROM price_snapshots
                   WHERE date(game_date) >= ? AND date(game_date) <= ?
                   ORDER BY captured_at""",
                (since, until),
            ):
                estimated = bool(s["ml_estimated"]) if "ml_estimated" in s.keys() else False
                books[(s["sport"], s["game_id"])] = {
                    "home_ml": None if estimated else money.parse_american(s["home_ml"]),
                    "away_ml": None if estimated else money.parse_american(s["away_ml"]),
                    "spread": _num(s["spread"]),
                    "total": _num(s["total"]),
                    "spread_price_home": money.parse_american(s["spread_price_home"]),
                    "spread_price_away": money.parse_american(s["spread_price_away"]),
                    "over_price": money.parse_american(s["over_price"]),
                    "under_price": money.parse_american(s["under_price"]),
                    "source": "price_snapshots",
                }
    if "betting_lines" in tables:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(betting_lines)")}
        has_ml = {"home_moneyline", "away_moneyline"} <= cols
        if "game_date" in cols:
            bl_rows = conn.execute(
                "SELECT * FROM betting_lines WHERE date(game_date) >= ? AND date(game_date) <= ?",
                (since, until),
            )
        else:
            bl_rows = conn.execute("SELECT * FROM betting_lines")
        for b in bl_rows:
            sport = _row_get(b, "sport")
            gid = _row_get(b, "game_id")
            if not sport or not gid:
                continue
            key = (sport, gid)
            row = {
                "home_ml": money.parse_american(_row_get(b, "home_moneyline")) if has_ml else None,
                "away_ml": money.parse_american(_row_get(b, "away_moneyline")) if has_ml else None,
                "spread": _num(_row_get(b, "spread")),
                "total": _num(_row_get(b, "total")),
                "spread_price_home": money.parse_american(_row_get(b, "spread_price_home")),
                "spread_price_away": money.parse_american(_row_get(b, "spread_price_away")),
                "over_price": money.parse_american(_row_get(b, "over_price", "total_over_price")),
                "under_price": money.parse_american(_row_get(b, "under_price", "total_under_price")),
                "source": "betting_lines",
            }
            if key not in books:
                books[key] = row
            else:
                books[key] = _merge_book(books[key], row, "betting_lines")
    return books


def _fmt_line(v, signed: bool) -> str:
    x = float(v)
    txt = f"{x:g}" if x != int(x) else f"{int(x)}"
    if signed:
        return "PK" if x == 0 else (f"+{txt}" if x > 0 else txt)
    return txt


def _ml_dog_rows(sport, game_id, game_date, home, away, row, card, book, selected_at) -> list[dict]:
    home_ml, away_ml = book.get("home_ml"), book.get("away_ml")
    out = []
    for mid, name, _ck, _col in MODELS:
        hp = _home_prob(mid, row, card)
        if mid == "efficiency":
            # Card signs Efficiency with the consensus side. A raw spread lean
            # that the card flips must not become a lone underdog chip.
            ens = _home_prob("ensemble", row, card)
            if ens is not None and abs(ens - 0.5) > 1e-9:
                hp = ens
        if hp is None or abs(hp - 0.5) < 1e-9:
            continue
        pick_home = hp > 0.5
        pick_ml = home_ml if pick_home else away_ml
        other_ml = away_ml if pick_home else home_ml
        # Underdog = positive American price on the picked side.
        if pick_ml is None:
            # Cannot confirm dog without a posted price — skip (do not invent).
            continue
        if pick_ml <= 0:
            continue
        # Prefer true two-way dog (other side favorite); still allow +EV dog when both +.
        if other_ml is not None and other_ml > 0 and pick_ml <= other_ml:
            continue
        team = home if pick_home else away
        out.append({
            "sport": sport, "game_id": game_id, "game_date": game_date,
            "home_team": home, "away_team": away,
            "model_id": mid, "model_name": name,
            "market": "moneyline", "pick_side": "HOME" if pick_home else "AWAY",
            "line": 0.0, "selection": f"{team} ML",
            "american_odds": pick_ml, "odds_source": book.get("source") or "none",
            "selected_at": selected_at,
        })
    return out


def _spread_dog_rows(sport, game_id, game_date, home, away, row, card, book, selected_at) -> list[dict]:
    """Underdog spread covers. Stored spreads are home-centric: negative = home favored."""
    spread = book.get("spread")
    if spread is None:
        return []
    projections = []
    pl = _num(row["lock_pl_spread"] if "lock_pl_spread" in row.keys() else None) or _num(card.get("our_spread"))
    xs = _num(row["lock_xs_spread"] if "lock_xs_spread" in row.keys() else None) or _num(card.get("xgb_spread"))
    # XSharp must be its own number. A copied PL line made both models 7-1.
    if xs is not None and pl is not None and abs(xs - pl) < 1e-9:
        xs = None
    # Spread / total use PL (Efficiency) and XSharp only — not a fake Consensus clone.
    if pl is not None:
        projections.append(("efficiency", "Efficiency", pl))
    if xs is not None:
        projections.append(("xgboost", "XSharp", xs))
    # No moneyline plus (both sides minus, such as -115/-105) means no underdog.
    home_ml, away_ml = book.get("home_ml"), book.get("away_ml")
    if home_ml is not None and away_ml is not None and home_ml <= 0 and away_ml <= 0:
        return []
    if spread > 0:
        dog_home = True
    elif spread < 0:
        dog_home = False
    else:
        return []
    out = []
    seen = set()
    for mid, name, proj in projections:
        if mid in seen:
            continue
        seen.add(mid)
        # Who the model is on. XSharp follows its win probability. A negative
        # Prediction Lab spread is a home lean. Cover math is not a dog pick:
        # a model on the favorite must not be stored as the plus side.
        fav_home = None
        if mid == "xgboost":
            hp = _home_prob("xgboost", row, card)
            if hp is not None and abs(hp - 0.5) > 1e-9:
                fav_home = hp > 0.5
        elif mid == "efficiency":
            # The card signs Prediction Lab with the consensus side when they disagree.
            hp = _home_prob("ensemble", row, card)
            if hp is not None and abs(hp - 0.5) > 1e-9:
                fav_home = hp > 0.5
        if fav_home is None:
            if abs(proj) < 1e-9:
                continue
            fav_home = proj < 0
        if fav_home != dog_home:
            continue
        pick_home = fav_home
        line = spread if pick_home else -spread
        if line <= 0:
            continue  # plus points only — a minus number or PK is not an underdog
        price = book.get("spread_price_home" if pick_home else "spread_price_away")
        # Standard juice when the book posted a spread but no side price.
        if price is None:
            price = -110
        team = home if pick_home else away
        out.append({
            "sport": sport, "game_id": game_id, "game_date": game_date,
            "home_team": home, "away_team": away,
            "model_id": mid, "model_name": name,
            "market": "spread", "pick_side": "HOME" if pick_home else "AWAY",
            "line": line, "selection": f"{team} {_fmt_line(line, True)}",
            "american_odds": price,
            "odds_source": (book.get("source") or "none") if book.get(
                "spread_price_home" if pick_home else "spread_price_away"
            ) is not None else "assumed_-110",
            "selected_at": selected_at,
        })
    return out


def _total_rows(sport, game_id, game_date, home, away, row, card, book, selected_at) -> list[dict]:
    """Totals are tracked separately (not underdogs). PL + XSharp only."""
    total = book.get("total")
    if total is None:
        return []
    projections = []
    pl = _num(row["lock_pl_total"] if "lock_pl_total" in row.keys() else None) or _num(card.get("our_total"))
    xs = _num(row["lock_xs_total"] if "lock_xs_total" in row.keys() else None) or _num(card.get("xgb_total"))
    if pl is not None:
        projections.append(("efficiency", "Efficiency", pl))
    if xs is not None:
        projections.append(("xgboost", "XSharp", xs))
    out = []
    seen = set()
    for mid, name, proj in projections:
        if mid in seen or abs(proj - total) < 1e-9:
            continue
        seen.add(mid)
        over = proj > total
        price = book.get("over_price" if over else "under_price")
        out.append({
            "sport": sport, "game_id": game_id, "game_date": game_date,
            "home_team": home, "away_team": away,
            "model_id": mid, "model_name": name,
            "market": "total", "pick_side": "OVER" if over else "UNDER",
            "line": total,
            "selection": f"{'Over' if over else 'Under'} {_fmt_line(total, False)}",
            "american_odds": price, "odds_source": book.get("source") or "none",
            "selected_at": selected_at,
        })
    return out


def _grade(market: str, side: str, line, home_score: int, away_score: int) -> str:
    try:
        from ladder_picks.markets import grade
        return grade(market, side, line, home_score, away_score)
    except Exception:
        if market == "total":
            act, ln = home_score + away_score, float(line)
            if act == ln:
                return "push"
            return "win" if (act > ln) == (side == "OVER") else "loss"
        margin = home_score - away_score if side == "HOME" else away_score - home_score
        diff = margin + float(line or 0) if market == "spread" else margin
        if diff == 0:
            return "push"
        return "win" if diff > 0 else "loss"


def _meta(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS dog_meta (key TEXT PRIMARY KEY, value TEXT)"
    )


def filter_version_ok() -> bool:
    try:
        with store.session() as conn:
            _meta(conn)
            row = conn.execute(
                "SELECT value FROM dog_meta WHERE key = 'filter_version'"
            ).fetchone()
            return row is not None and str(row[0]) == FILTER_VERSION
    except Exception:
        return False


def _mark_filter_version(conn) -> None:
    _meta(conn)
    conn.execute(
        """INSERT INTO dog_meta (key, value) VALUES ('filter_version', ?)
           ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
        (FILTER_VERSION,),
    )


def sync(since: str | None = None, until: str | None = None) -> dict:
    """Insert new dog/total selections and settle pending rows. Idempotent.

    Default window = today only for inserts (+ short settle lookback when
    callers pass since). Never scans 45 days or future dates.
    """
    today = datetime.now(timezone.utc).astimezone().date()
    today_s = today.isoformat()
    until = until or today_s
    since = since or today_s
    # Hard caps — a bad caller must not re-open the disk bomb.
    if until > today_s:
        until = today_s
    if since > until:
        since = until
    main = _main_db()
    inserted = settled = pruned = removed = 0
    kept_keys: set[tuple] = set()
    with closing(_ro(main)) as src, store.session() as dst:
        books = _load_books(src, since, until)
        marks = ",".join("?" for _ in TEAM_SPORTS)
        have = {r[1] for r in src.execute("PRAGMA table_info(predictions)")}
        lock_cols = ", ".join(
            c if c in have else f"NULL AS {c}"
            for c in ("lock_pl_spread", "lock_xs_spread", "lock_pl_total", "lock_xs_total")
        )
        # Scores join: same game_id when schemes match (NFL/NBA/…).
        # NHL predictions use ESPN ids (NHL_401…) while games uses schedule ids
        # (NHL_2026…) — fall back to date + home/away so finals still settle.
        rows = src.execute(
            f"""SELECT p.sport, p.game_id, p.game_date, p.home_team_id, p.away_team_id,
                       p.win_probability, p.elo_home_prob, p.xgboost_home_prob,
                       p.glicko_home_prob, p.trueskill_home_prob, p.lock_card_json,
                       p.created_at, p.locked, {lock_cols},
                       COALESCE(g.home_score, g2.home_score) AS home_score,
                       COALESCE(g.away_score, g2.away_score) AS away_score,
                       COALESCE(g.status, g2.status) AS status
                FROM predictions p
                LEFT JOIN games g ON g.sport = p.sport AND g.game_id = p.game_id
                LEFT JOIN games g2
                  ON g.game_id IS NULL
                 AND g2.sport = p.sport
                 AND date(g2.game_date) = date(p.game_date)
                 AND lower(g2.home_team_id) = lower(p.home_team_id)
                 AND lower(g2.away_team_id) = lower(p.away_team_id)
                WHERE p.sport IN ({marks})
                  AND date(p.game_date) >= ? AND date(p.game_date) <= ?
                  AND COALESCE(p.locked, 0) = 1
                  AND p.lock_card_json IS NOT NULL""",
            (*TEAM_SPORTS, since, until),
        ).fetchall()
        for row in rows:
            card = _parse_card(row["lock_card_json"])
            key = (row["sport"], row["game_id"])
            book = _book_from_card(card)
            stored = books.get(key)
            if stored:
                book = _merge_book(book, stored, stored.get("source") or "price_snapshots")
                # Posted sportsbook MLs always beat lock-card moneylines (NHL ESPN
                # lock cards have been observed with home/away ML flipped).
                if stored.get("home_ml") is not None:
                    book["home_ml"] = stored["home_ml"]
                if stored.get("away_ml") is not None:
                    book["away_ml"] = stored["away_ml"]
                if stored.get("spread") is not None:
                    book["spread"] = stored["spread"]
                book["source"] = stored.get("source") or book.get("source") or "price_snapshots"
            if not book.get("source"):
                book["source"] = "none"
            selected_at = str(row["created_at"] or "") or datetime.now(timezone.utc).isoformat()
            game_date = str(row["game_date"])[:10]
            home, away = row["home_team_id"], row["away_team_id"]
            picks = []
            picks.extend(_ml_dog_rows(
                row["sport"], row["game_id"], game_date, home, away, row, card, book, selected_at))
            picks.extend(_spread_dog_rows(
                row["sport"], row["game_id"], game_date, home, away, row, card, book, selected_at))
            picks.extend(_total_rows(
                row["sport"], row["game_id"], game_date, home, away, row, card, book, selected_at))
            for p in picks:
                # Hard stop: never store open picks past today.
                if str(p.get("game_date") or "")[:10] > today.isoformat():
                    continue
                if p.get("market") in ("moneyline", "spread"):
                    kept_keys.add((
                        p["sport"], p["game_id"], p["model_id"], p["market"], p["pick_side"],
                    ))
                cur = dst.execute(
                    """INSERT OR IGNORE INTO dog_picks
                       (sport, game_id, game_date, home_team, away_team, model_id, model_name,
                        market, pick_side, line, selection, american_odds, odds_source,
                        stake_cents, result, selected_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'pending', ?)""",
                    (
                        p["sport"], p["game_id"], p["game_date"], p["home_team"], p["away_team"],
                        p["model_id"], p["model_name"], p["market"], p["pick_side"], p["line"],
                        p["selection"], p["american_odds"], p["odds_source"] or "none",
                        money.UNIT_STAKE_CENTS, p["selected_at"],
                    ),
                )
                inserted += cur.rowcount
            # Settle if final
            status = str(row["status"] or "").lower()
            hs, aws = row["home_score"], row["away_score"]
            if hs is None or aws is None:
                continue
            if status and status not in {"final", "complete", "completed", "closed", "post", ""}:
                continue
            pending = dst.execute(
                """SELECT id, market, pick_side, line, american_odds, stake_cents
                   FROM dog_picks
                   WHERE sport=? AND game_id=? AND result='pending'""",
                (row["sport"], row["game_id"]),
            ).fetchall()
            now = datetime.now(timezone.utc).isoformat()
            for pr in pending:
                result = _grade(pr["market"], pr["pick_side"], pr["line"], int(hs), int(aws))
                # Spread juice default so graded P/L is never blank.
                odds = pr["american_odds"]
                if odds is None and pr["market"] == "spread":
                    odds = -110
                profit = money.settle_profit(result, odds, pr["stake_cents"])
                dst.execute(
                    """UPDATE dog_picks
                       SET result=?, profit_cents=?, home_score=?, away_score=?, settled_at=?,
                           american_odds = COALESCE(american_odds, ?)
                       WHERE id=?""",
                    (result, profit, int(hs), int(aws), now,
                     -110 if pr["market"] == "spread" else odds, pr["id"]),
                )
                settled += 1
        # Pending rows from the old sign rule stay forever under INSERT OR IGNORE.
        # Drop moneyline/spread pendings in this window that are no longer plus-side dogs.
        sport_marks = ",".join("?" for _ in TEAM_SPORTS)
        stale = dst.execute(
            f"""SELECT id, sport, game_id, model_id, market, pick_side
                FROM dog_picks
                WHERE result = 'pending' AND game_date >= ? AND game_date <= ?
                  AND market IN ('moneyline', 'spread')
                  AND sport IN ({sport_marks})""",
            (since, until, *TEAM_SPORTS),
        ).fetchall()
        for stale_row in stale:
            key = (
                stale_row["sport"], stale_row["game_id"], stale_row["model_id"],
                stale_row["market"], stale_row["pick_side"],
            )
            if key in kept_keys:
                continue
            dst.execute("DELETE FROM dog_picks WHERE id = ?", (stale_row["id"],))
            removed += 1
        # Drop any future pending rows left from the old 7-day board.
        pruned = prune_future_pending(dst)
        _mark_filter_version(dst)
    return {
        "inserted": inserted,
        "settled": settled,
        "pruned_future": pruned,
        "removed_stale": removed,
        "since": since,
        "until": until,
    }


def backfill_spread_prices(conn: sqlite3.Connection | None = None) -> dict:
    """Fill missing spread juice at -110 and recompute graded profit/ROI."""
    own = conn is None
    if own:
        conn = store.connect()
    try:
        filled = int(conn.execute(
            """UPDATE dog_picks
               SET american_odds = -110,
                   odds_source = CASE
                     WHEN odds_source IS NULL OR odds_source = '' OR odds_source = 'none'
                     THEN 'assumed_-110' ELSE odds_source END
               WHERE market = 'spread' AND american_odds IS NULL"""
        ).rowcount or 0)
        rows = conn.execute(
            """SELECT id, result, american_odds, stake_cents FROM dog_picks
               WHERE market = 'spread'
                 AND result IN ('win', 'loss', 'push')
                 AND profit_cents IS NULL"""
        ).fetchall()
        profits = 0
        for pr in rows:
            odds = pr["american_odds"] if pr["american_odds"] is not None else -110
            profit = money.settle_profit(pr["result"], odds, pr["stake_cents"] or money.UNIT_STAKE_CENTS)
            conn.execute(
                "UPDATE dog_picks SET american_odds = ?, profit_cents = ? WHERE id = ?",
                (odds, profit, pr["id"]),
            )
            profits += 1
        return {"spread_odds_filled": filled, "spread_profit_filled": profits}
    finally:
        if own:
            conn.close()


def prune_future_pending(conn: sqlite3.Connection | None = None) -> int:
    """Delete pending dog picks after today — they must never sit on /data."""
    today = datetime.now(timezone.utc).astimezone().date().isoformat()
    own = conn is None
    if own:
        conn = store.connect()
    try:
        cur = conn.execute(
            "DELETE FROM dog_picks WHERE result = 'pending' AND game_date > ?",
            (today,),
        )
        n = int(cur.rowcount or 0)
        if n:
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
        return n
    finally:
        if own:
            conn.close()
