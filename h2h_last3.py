"""H2H Last 10 line on every team-sport card.

Projected total = Team A's average points over its 3 most recent finals plus
Team B's. Projected spread = home average minus away average, shown as the
favored team and the line. Combined record = the 6 games' final totals counted
Over / Under against the game's posted Vegas total, or the XSharp total when no
Vegas total is posted. The projected total is never the comparison line.
"""
from __future__ import annotations

import html as _html
import re
import sqlite3
import threading
import time
from pathlib import Path

_MEMO: dict = {}
_MEMO_TTL = 600.0
_CONN = threading.local()

_GID_RE = re.compile(r'data-game-id="([A-Za-z]+_[^"]+)"')
_SF_RE = re.compile(
    r'(class="sf-label">\s*H2H Last 10\s*</span>\s*<span class="sf-val">)([\s\S]*?)(</span>)',
    re.I,
)
_CHIP_RE = re.compile(
    r'(<div class="line-chip-label">\s*H2H Last 10\s*</div>\s*<div class="line-chip-val">)([^<]*)(</div>)',
    re.I,
)
_TOTAL_ROW_RE = re.compile(
    r'<td class="market-k">\s*Total\s*</td>\s*<td class="val-books">([\s\S]*?)</td>\s*'
    r'<td class="val-pl">[\s\S]*?</td>\s*<td class="val-xs">([\s\S]*?)</td>',
    re.I,
)
# Pick-v2 college cards put the Vegas total on this chip, not data-books-total
# (that attribute is premium-gated on the shared wrapper).
_BOOKS_TOTAL_CHIP = re.compile(
    r'line-chip-label">\s*Books total\s*</div>\s*<div class="line-chip-val">\s*(?:O/U\s*)?(\d+(?:\.\d+)?)',
    re.I,
)


def _db_path() -> Path:
    import sys

    for name in ("NHL77FINAL", "__main__"):
        mod = sys.modules.get(name)
        db = getattr(mod, "DATABASE", None) if mod is not None else None
        if db and Path(db).is_file():
            return Path(db)
    if Path("/data/sports_predictions_original.db").is_file():
        return Path("/data/sports_predictions_original.db")
    return Path(__file__).resolve().parent / "sports_predictions_original.db"


def _half(x: float) -> float:
    return round(x * 2) / 2


def _num(x: float) -> str:
    return f"{x:g}"


def _line(raw: str | None) -> float | None:
    text = re.sub(r"<[^>]*>[^<]*</[^>]+>|<[^>]*>", " ", raw or "")
    m = re.search(r"(\d+(?:\.\d+)?)", text)
    return float(m.group(1)) if m else None


def _last3(conn, sport: str, team: str, before: str) -> list[tuple[float, float]]:
    rows = conn.execute(
        "SELECT home_team_id, home_score, away_score FROM games "
        "WHERE sport = ? COLLATE NOCASE AND home_score IS NOT NULL AND away_score IS NOT NULL "
        "AND (home_team_id = ? COLLATE NOCASE OR away_team_id = ? COLLATE NOCASE) "
        "AND date(game_date) < date(?) "
        "ORDER BY date(game_date) DESC, game_date DESC LIMIT 3",
        (sport, team, team, before),
    ).fetchall()
    out = []
    for home, hs, as_ in rows:
        try:
            hs, as_ = float(hs), float(as_)
        except (TypeError, ValueError):
            continue
        out.append((hs, as_) if home == team else (as_, hs))
    return out


def _open_db():
    """One connection for a page fill. A lone lookup opens and closes its own."""
    held = getattr(_CONN, "conn", None)
    if held is not None:
        return held, False
    return sqlite3.connect(f"file:{_db_path()}?mode=ro", uri=True, timeout=2), True


def _numbers(gid: str):
    """(home, away, home avg, away avg, game totals) or None when either team has no finals."""
    hit = _MEMO.get(gid)
    if hit and time.time() - hit[0] < _MEMO_TTL:
        return hit[1]
    out = None
    conn, own = _open_db()
    try:
        row = conn.execute(
            "SELECT sport, home_team_id, away_team_id, date(game_date) FROM games WHERE game_id = ?",
            (gid,),
        ).fetchone()
        # Upcoming picks live in predictions, not games. Without this fallback
        # every NCAAB/NCAAW pick card had no last-3 and showed First meeting.
        if not (row and row[1] and row[2] and row[3]):
            row = conn.execute(
                "SELECT sport, home_team_id, away_team_id, date(game_date) "
                "FROM predictions WHERE game_id = ? LIMIT 1",
                (gid,),
            ).fetchone()
        if row and row[1] and row[2] and row[3]:
            sport, home, away, day = row
            hg = _last3(conn, sport, home, day)
            ag = _last3(conn, sport, away, day)
            # Early season: use the finals a team has (up to 3).
            if hg and ag:
                out = (
                    home,
                    away,
                    sum(s for s, _ in hg) / len(hg),
                    sum(s for s, _ in ag) / len(ag),
                    [s + o for s, o in hg + ag],
                )
    except sqlite3.Error:
        return None
    finally:
        if own:
            conn.close()
    if len(_MEMO) > 20000:
        _MEMO.clear()
    _MEMO[gid] = (time.time(), out)
    return out


def _short(full: str, shown: list[str], idx: int) -> str:
    if idx < len(shown) and shown[idx].strip():
        return shown[idx].strip()
    parts = (full or "").split()
    return parts[-1] if parts else full


def _sql_ref_total(gid: str) -> float | None:
    """Vegas total, then the stored XSharp total, from the same DB last-3 uses."""
    conn, own = _open_db()
    try:
        for sql in (
            "SELECT total FROM betting_lines WHERE game_id = ? AND total IS NOT NULL AND total > 0 LIMIT 1",
            "SELECT lock_xs_total FROM predictions WHERE game_id = ? AND lock_xs_total IS NOT NULL LIMIT 1",
        ):
            try:
                row = conn.execute(sql, (gid,)).fetchone()
            except sqlite3.Error:
                continue
            if not row or row[0] is None:
                continue
            try:
                val = float(row[0])
            except (TypeError, ValueError):
                continue
            if val > 0:
                return val
    finally:
        if own:
            conn.close()
    return None


def h2h_text(gid: str, card: str) -> str | None:
    """The H2H Last 10 line for one card, or None when either team has no finals."""
    nums = _numbers(gid)
    if not nums:
        return None
    home, away, h_avg, a_avg, totals = nums
    names = [_html.unescape(n) for n in re.findall(r'class="team-name">\s*([^<]+?)\s*<', card)]
    away_s, home_s = _short(away, names, 0), _short(home, names, 1)
    total = _num(_half(h_avg + a_avg))
    diff = _half(abs(h_avg - a_avg))
    if diff == 0:
        spread = "PK"
    else:
        spread = f"{home_s if h_avg > a_avg else away_s} -{_num(diff)}"
    text = f"{total} · {spread}"
    vegas = xs = None
    row = _TOTAL_ROW_RE.search(card)
    if row:
        vegas, xs = _line(row.group(1)), _line(row.group(2))
    if vegas is None:
        m = re.search(r'data-books-total="([^"]*)"', card)
        vegas = _line(m.group(1)) if m else None
    if vegas is None:
        m = _BOOKS_TOTAL_CHIP.search(card)
        vegas = float(m.group(1)) if m else None
    if xs is None:
        m = re.search(r'data-xs-total="([^"]*)"', card)
        xs = _line(m.group(1)) if m else None
    ref = vegas if vegas is not None else xs
    if ref is None:
        ref = _sql_ref_total(gid)
    if ref is not None:
        over = sum(1 for t in totals if t > ref)
        under = sum(1 for t in totals if t < ref)
        text += f" · Combined record: {over}-{under} Over"
    return text


def _write_h2h(html: str, text: str) -> str:
    esc = _html.escape(text, quote=False)
    html = _SF_RE.sub(lambda m: m.group(1) + esc + m.group(3), html, count=1)
    html = _CHIP_RE.sub(lambda m: m.group(1) + esc + m.group(3), html, count=1)
    attr = _html.escape(text, quote=True)
    html = re.sub(r'\bdata-h2h="[^"]*"', f'data-h2h="{attr}"', html, count=1)
    html = re.sub(r'\bdata-h2h-l3="[^"]*"', f'data-h2h-l3="{attr}"', html, count=1)
    return html


def stamp_card_list(cards: list) -> None:
    """Fill Combined record on the cards this response is about to send. One page only."""
    if not cards:
        return
    conn, own = _open_db()
    held = getattr(_CONN, "conn", None)
    if held is None:
        _CONN.conn = conn
    try:
        for card in cards:
            html = (card or {}).get("html") or ""
            if "H2H Last 10" not in html or "Combined record:" in html:
                continue
            m = _GID_RE.search(html)
            if not m:
                continue
            text = h2h_text(m.group(1), html)
            if not text:
                continue
            card["html"] = _write_h2h(html, text)
    finally:
        if held is None:
            _CONN.conn = None
        if own:
            conn.close()


def fill_served_college_h2h(key: str, html: str) -> str:
    """Last-3 H2H on a saved NCAAB / NCAAW cards page. Chart views stay as saved."""
    parts = (key or "").split("|")
    sport = (parts[0] if parts else "").upper()
    view = (parts[1] if len(parts) > 1 else "").strip().lower()
    if sport not in ("NCAAB", "NCAAW") or view:
        return html
    return apply_h2h_last3(html or "")


def apply_h2h_last3(page: str) -> str:
    """Rewrite every H2H Last 10 value (card face, chart chip, data-h2h) on a page."""
    if not page or "H2H Last 10" not in page or "data-game-id" not in page:
        return page
    # A page that already carries the last-3 line does not need another
    # sqlite pass. Same skip as the backup that loaded.
    filled = len(re.findall(
        r'H2H Last 10</span>\s*<span class="sf-val">[^<]*·', page, flags=re.I,
    ))
    empty = len(re.findall(
        r'H2H Last 10</span>\s*<span class="sf-val">\s*(?:—|–|-|&mdash;|First meeting)\s*</span>',
        page,
        flags=re.I,
    ))
    if filled >= 20 and filled >= empty:
        return page
    starts = [(m.start(), m.group(1)) for m in _GID_RE.finditer(page)]
    if not starts:
        return page
    shared = sqlite3.connect(f"file:{_db_path()}?mode=ro", uri=True, timeout=5)
    _CONN.conn = shared
    try:
        return _apply_h2h_last3_body(page, starts)
    finally:
        _CONN.conn = None
        shared.close()


def _apply_h2h_last3_body(page: str, starts) -> str:
    cards: dict[str, str] = {}
    for i, (pos, gid) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else len(page)
        cards[gid] = cards.get(gid, "") + page[pos:end]
    texts: dict[str, str | None] = {}

    def _for(pos: int) -> str | None:
        gid = None
        for p, g in starts:
            if p > pos:
                break
            gid = g
        if gid is None:
            return None
        if gid not in texts:
            texts[gid] = h2h_text(gid, cards.get(gid, ""))
        return texts[gid]

    def _sub(regex: re.Pattern, s: str) -> str:
        out, last = [], 0
        for m in regex.finditer(s):
            val = _for(m.start())
            if val is None:
                continue
            out.append(s[last:m.start()])
            out.append(m.group(1) + _html.escape(val, quote=False) + m.group(3))
            last = m.end()
        if not out:
            return s
        out.append(s[last:])
        return "".join(out)

    page = _sub(_SF_RE, page)
    page = _sub(_CHIP_RE, page)

    def _attr(m: re.Match) -> str:
        tag = m.group(0)
        g = _GID_RE.search(tag)
        if not g:
            return tag
        if g.group(1) not in texts:
            texts[g.group(1)] = h2h_text(g.group(1), cards.get(g.group(1), ""))
        val = texts[g.group(1)]
        if val is None:
            return tag
        esc = _html.escape(val, quote=True)
        tag = re.sub(r'\bdata-h2h="[^"]*"', f'data-h2h="{esc}"', tag, count=1)
        tag = re.sub(r'\bdata-h2h-l3="[^"]*"', f'data-h2h-l3="{esc}"', tag, count=1)
        return tag

    return re.sub(r'<div\b[^>]*\bdata-h2h="[^"]*"[^>]*>', _attr, page)
