"""Free-visitor paywall for pick cards (all sports).

Free: primary moneyline predictions and completed results, without prices.
Premium: prices, lines, projections, additional model details and features.
Locked (label kept, value shown as a lock): projected scores,
Prediction Lab / XSharp odds and spread/total lines, spread and total picks,
and the pick confidence boxes. Locked values are removed from the HTML, not
just hidden.
"""
from __future__ import annotations

import re
import gzip
import hashlib
import json
import threading
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from html import escape, unescape
from urllib.parse import quote, urlsplit

from html_blocks import blocks

LOCK = "\U0001F512"

_RESULTS_PATH_RE = re.compile(r"(?:-|/)results(?:/|$)")

_LOCKED_DATA_ATTRS = (
    "m-grinder2", "m-takedown", "m-edge", "m-xsharp", "m-efficiency",
    "pl-spread", "xs-spread", "pl-proj", "xs-proj", "total-ev",
    "pl-total", "xs-total", "xs-ml", "pl-ml",
)
_DATA_ATTR_RE = re.compile(
    r'\b(data-(?:' + "|".join(re.escape(a) for a in _LOCKED_DATA_ATTRS) + r'))="[^"]*"'
)
_PC_VAL_RE = re.compile(r'(<div class="pc-val\b[^"]*"[^>]*>)(?:(?!</div>).)*(</div>)', re.S)
_PC_SIDE_RE = re.compile(r'<div class="pc-side\b[^"]*"[^>]*>(?:(?!</div>).)*</div>', re.S)
_ODDS_CELL_RE = re.compile(r'(<td class="val-(?:pl|xs)\b[^"]*"[^>]*>)(?:(?!</td>).)*(</td>)', re.S)
_PROJ_VAL_RE = re.compile(r'(<span class="proj-val\b[^"]*"[^>]*>)(?:(?!</span>).)*(</span>)', re.S)
_FACE_PL_ML_RE = re.compile(
    r'(<div class="ml-line face-pl-ml\b[^"]*"[^>]*>\s*<span class="ml-src pl">[^<]*</span>\s*'
    r'<span class="ml-num)[^"]*("[^>]*>)[^<]*(</span>)'
)
_PREMIUM_FLAG_RE = re.compile(r"const IS_PREMIUM = true\b")
_PREMIUM_JSON_RE = re.compile(r'"isPremium"\s*:\s*true\b')

_UPSELL = (
    '<div class="premium-upsell-strip" data-pl-paywall="1">Unlock spreads, totals, '
    'projected scores, and model confidence — <a href="/plans">Join Premium →</a></div>'
)


def is_results_path(path: str) -> bool:
    return bool(_RESULTS_PATH_RE.search(path or ""))


def has_locked_content(html: str) -> bool:
    return (
        'class="pick-conf-grid' in html
        or 'class="proj-score-box' in html
        or "face-pl-ml" in html
        or 'class="odds-pricing-table' in html
    )


def lock_free_picks_html(html: str) -> str:
    """Lock paid card content for a free visitor. Idempotent."""
    if not html or not has_locked_content(html):
        return html
    out = _PC_VAL_RE.sub(lambda m: m.group(1) + LOCK + m.group(2), html)
    out = _PC_SIDE_RE.sub("", out)
    out = _ODDS_CELL_RE.sub(lambda m: m.group(1) + LOCK + m.group(2), out)
    out = _PROJ_VAL_RE.sub(lambda m: m.group(1) + LOCK + m.group(2), out)
    out = _FACE_PL_ML_RE.sub(lambda m: m.group(1) + " locked" + m.group(2) + LOCK + m.group(3), out)
    out = _DATA_ATTR_RE.sub(lambda m: m.group(1) + '=""', out)
    out = _PREMIUM_FLAG_RE.sub("const IS_PREMIUM = false", out)
    out = _PREMIUM_JSON_RE.sub('"isPremium":false', out)
    if 'class="premium-upsell-strip' not in out:
        i = out.find('<div class="games-grid')
        if i < 0:
            i = out.find('class="game-card-stack')
            i = out.rfind("<", 0, i) if i > 0 else -1
        if i > 0:
            out = out[:i] + _UPSELL + out[i:]
    return out


def lock_card_data_attrs(html: str) -> str:
    """Clear the paid values kept in card data attributes. Used on pages with no lock panels."""
    if not html:
        return html
    return _DATA_ATTR_RE.sub(lambda m: m.group(1) + '=""', html)


def _drop_div(html: str, opener: str) -> str:
    """Remove every <div ...opener...> element, nested divs included."""
    while True:
        start = html.find(opener)
        if start < 0:
            return html
        depth, pos = 0, start
        for m in re.compile(r"<div\b|</div>").finditer(html, start):
            depth += 1 if m.group(0) != "</div>" else -1
            if depth == 0:
                pos = m.end()
                break
        else:
            return html
        html = html[:start] + html[pos:]


_ACCOUNT_MENU_OPENER = '<div class="tv-menu-auth">'
_DESKTOP_ACCOUNT_MENU_OPENER = '<div class="pl2-account-menu" id="pl2AccountMenu" hidden>'


def find_div(html: str, opener: str) -> str:
    """The first <div ...opener...> element with its nested divs, or ''."""
    start = html.find(opener) if html else -1
    if start < 0:
        return ""
    depth = 0
    for m in re.compile(r"<div\b|</div>").finditer(html, start):
        depth += 1 if m.group(0) != "</div>" else -1
        if depth == 0:
            return html[start:m.end()]
    return ""


def swap_account_menu(html: str, fresh_block: str, opener: str = _ACCOUNT_MENU_OPENER) -> str:
    """Replace every saved account menu with one rendered for this visitor."""
    if not html or opener not in html or not fresh_block:
        return html
    parts, pos = [], 0
    while True:
        start = html.find(opener, pos)
        if start < 0:
            break
        block = find_div(html[start:], opener)
        if not block:
            break
        parts.append(html[pos:start])
        parts.append(fresh_block)
        pos = start + len(block)
    parts.append(html[pos:])
    return "".join(parts)


# /api/picks fields a free visitor also sees on the card face. Everything else is paid.
_API_PICK_FREE_FIELDS = {"date", "matchup", "homeTeam", "awayTeam", "pick", "winPercent", "sport"}


def lock_api_picks(payload):
    """Return only free primary-forecast fields, including on legacy API paths."""
    if not isinstance(payload, dict) or not isinstance(payload.get("picks"), list):
        return {"picks": [], "locked": True}
    out = []
    for pick in payload["picks"]:
        if isinstance(pick, dict):
            out.append({k: v for k, v in pick.items() if k in _API_PICK_FREE_FIELDS})
    return {**{k: v for k, v in payload.items() if k in ("sport", "date", "count", "total")}, "picks": out}


_JOIN_TAB_RE = re.compile(r'<a href="/plans" class="tab"[^>]*>[^<]*Join Premium[^<]*</a>')


def strip_upsell_for_paid(html: str) -> str:
    """A paying visitor never sees Join Premium prompts."""
    if not html:
        return html
    out = _drop_div(html, '<div class="join-premium-bar"')
    out = _drop_div(out, '<div class="premium-upsell-strip"')
    return _JOIN_TAB_RE.sub("", out)


def leaked_values(html: str) -> list[str]:
    """Paid values still visible in a free visitor's picks page (empty when locked)."""
    found = []
    if _PREMIUM_FLAG_RE.search(html) or _PREMIUM_JSON_RE.search(html):
        found.append("page is flagged premium")
    n = len(re.findall(r'<div class="pc-val\b[^"]*"[^>]*>\s*[0-9]', html))
    if n:
        found.append(f"{n} pick confidence values")
    n = len(re.findall(r'<td class="val-(?:pl|xs)\b[^"]*"[^>]*>\s*[^<\s' + LOCK + r']', html))
    if n:
        found.append(f"{n} Prediction Lab / XSharp lines")
    n = len(re.findall(r'<span class="proj-val\b[^"]*"[^>]*>\s*[^<\s' + LOCK + r']', html))
    if n:
        found.append(f"{n} projected scores")
    n = len(re.findall(
        r'<div class="ml-line face-pl-ml\b[^"]*"[^>]*>\s*<span class="ml-src pl">[^<]*</span>\s*'
        r'<span class="ml-num[^"]*"[^>]*>\s*[+-]?\d', html))
    if n:
        found.append(f"{n} Prediction Lab moneylines")
    n = len(re.findall(
        r'\bdata-(?:m-(?:grinder2|takedown|edge|xsharp|efficiency)|pl-spread|xs-spread|pl-proj|xs-proj)="[^"]+"',
        html))
    if n:
        found.append(f"{n} hidden paid values in the page source")
    return found


def locked_for_paid(html: str) -> list[str]:
    """Paywall pieces a paying visitor must never see."""
    found = []
    if re.search(r"const IS_PREMIUM = false\b", html):
        found.append("page is flagged free")
    if 'id="joinPremiumBar"' in html or 'class="premium-upsell-strip' in html:
        found.append("Join Premium bar shown")
    n = len(re.findall(r'<div class="pc-val\b[^"]*"[^>]*>\s*' + LOCK, html))
    if n:
        found.append(f"{n} locked pick confidence boxes")
    n = len(re.findall(r'<span class="proj-val\b[^"]*"[^>]*>\s*' + LOCK, html))
    if n:
        found.append(f"{n} locked projected scores")
    if "Lines &amp; projections locked" in html or "Lines & projections locked" in html:
        found.append("lines and projections locked")
    return found


_RAW_PAGE_SOURCE = ContextVar("pl_raw_page_source", default=False)


@contextmanager
def page_source():
    """Internal parsing only: never grants membership or trusts a request header."""
    token = _RAW_PAGE_SOURCE.set(True)
    try:
        yield
    finally:
        _RAW_PAGE_SOURCE.reset(token)


_SPORTS = "nhl nba mlb nfl ncaab ncaaf ncaaw wnba cfl soccer tennis ufc golf"
_SPORT_RE = "(?:" + "|".join(_SPORTS.split()) + ")"
_PREDICTION_PATH = re.compile(
    rf"^/({_SPORT_RE})-(?:picks|predictions|prediction|projections)"
    r"(?:-[a-z]+-\d{1,2}-\d{4})?/?$", re.I,
)
_CARD_API_PATH = re.compile(rf"^/api/web/sports/({_SPORT_RE})-(?:picks|projections)/cards/?$", re.I)
_RESULT_PATH = re.compile(rf"^/{_SPORT_RE}-results/?$", re.I)
_SPORT_ALIAS = re.compile(rf"^/(?:sport/)?{_SPORT_RE}(?:/(?:predictions|picks))?/?$", re.I)
_RESULT_ALIAS = re.compile(rf"^/(?:sport/)?{_SPORT_RE}/results(?:/[^/]+)?/?$", re.I)
_PUBLIC_API = frozenset({
    "/api/web/me", "/api/web/chrome", "/api/web/sports", "/api/web/season",
    "/api/web/live", "/api/web/search", "/api/web/soccer-leagues",
    "/api/web/tennis-events", "/api/web/golf", "/api/web/all-sports", "/api/sports",
    "/api/web/results-summary",
    "/api/web/props-navigation",
    "/api/web/blog",
    # Dogs is a results/research surface (not a paid picks unlock). Read APIs
    # must stay public so /classic/dogs?embed=1 and the SPA results pane work logged-out.
    "/dogs/api/sport-counts",
    "/dogs/api/live-books",
    "/dogs/api/prediction-games",
    "/dogs/api/selections",
})
_PUBLIC_PAGES = frozenset({
    "/", "/healthz", "/favicon.ico", "/robots.txt", "/sitemap.xml", "/llms.txt", "/llms-full.txt", "/ai.txt",
    "/methodology",
    "/compare/predictionlab-vs-prediction-markets",
    "/compare/predictionlab-vs-pick-sites",
    "/plans", "/login", "/signup", "/logout", "/account", "/tutorial", "/faq",
    "/contact", "/privacy", "/terms", "/refund-policy", "/responsible-gaming",
    "/affiliate", "/affiliate-program", "/creator-partnership", "/donate",
    "/results", "/all-sports-results", "/daily-report", "/historic-results",
    "/last-season-results", "/downloads", "/results/downloads", "/results/export.csv",
    "/what-are-ai-sports-betting-picks", "/what-are-ai-sports-predictions",
    # Header search form fallback (JS uses /api/web/search; Enter without JS hits here).
    "/search",
    # Dogs results board (React /dogs iframes /classic/dogs). Same class as sport results:
    # public HTML; prediction cards still go through the normal free/paid card API.
    "/dogs", "/dogs-picks",
})
PUBLIC_CARD_CSS = """
.pl-free-card{border:1px solid #e0e4e8;border-radius:14px;background:#fff;margin:12px 0;padding:16px;color:#0f172a}
.pl-free-card .pick-card-header{display:flex;justify-content:space-between;gap:10px;font-size:12px;color:#64748b;margin-bottom:14px}
.pl-free-card .matchup-row{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);gap:14px;align-items:center}
.pl-free-card .team-slot{text-align:center;min-width:0}.pl-free-card .team-logo{width:44px;height:44px;object-fit:contain}
.pl-free-card .team-name{overflow-wrap:anywhere;font-weight:700;margin:6px 0}.pl-free-card .win-pct{font-size:24px;font-weight:800}
.pl-free-card .model-tag{font-size:11px;color:#64748b}.pl-free-card .odds-pricing-locked{margin-top:16px;padding-top:12px;border-top:1px solid #e5e7eb;font-size:13px;text-align:center}
.pl-free-card .card-confidence,.pl-free-card .soccer-draw-row{text-align:center;margin-top:12px}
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
"""


def _classes(attrs):
    return set((attrs.get("class") or "").split())


def _text(source):
    source = re.sub(r"<(?:script|style)\b[\s\S]*?</(?:script|style)>", "", source, flags=re.I)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", source)).split())


def _element_text(source, cls):
    found = blocks(source, lambda tag, attrs: cls in _classes(attrs))
    return _text(source[found[0].opening_end:found[0].end]) if found else ""


def _percent(value):
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*%?\s*", str(value or ""))
    return match.group(1) if match and 0 <= float(match.group(1)) <= 100 else ""


def _logo(source):
    images = blocks(source, lambda tag, attrs: tag == "img" and "team-logo" in _classes(attrs))
    url = images[0].attrs.get("src", "") if images else ""
    if (url.startswith("/") and not url.startswith("//")) or urlsplit(url).scheme in ("http", "https"):
        return url
    return "/static/pl-logo.svg"


def _card_blocks(source):
    found = blocks(source, lambda tag, attrs: tag == "div" and
                   bool(_classes(attrs) & {"game-card-stack", "game-card", "pick-card"}))
    outer = []
    for block in found:
        if not outer or block.start >= outer[-1].end:
            outer.append(block)
    return outer


def _completed_card(source, attrs):
    if str(attrs.get("data-result") or "").lower() in ("win", "loss", "push", "void", "final"):
        return True
    if re.search(r"\bFINAL\b|\bCOMPLETED\b", _element_text(source, "game-time"), re.I):
        return True
    scores = blocks(source, lambda tag, a: "final-score" in _classes(a))
    return len(scores) >= 2 and all(
        re.fullmatch(r"\d+(?:\.\d+)?", _text(source[score.opening_end:score.end]))
        for score in scores[:2]
    )


def free_card(source, metadata=None, logged_in=False):
    """Whitelist public forecasts; never copy private markup or arbitrary data attributes."""
    metadata = metadata or {}
    cards = _card_blocks(source)
    attrs = cards[0].attrs if cards else {}
    completed = _completed_card(source, attrs)
    slots = blocks(source, lambda tag, a: "team-slot" in _classes(a))[:2]
    names = [metadata.get("away") or attrs.get("data-away") or "",
             metadata.get("home") or attrs.get("data-home") or ""]
    rows = []
    for index, name in enumerate(names):
        slot = source[slots[index].start:slots[index].end] if index < len(slots) else ""
        name = _element_text(slot, "team-name") or unescape(str(name))
        names[index] = name
        match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*%", _element_text(slot, "win-pct"))
        percent = _percent(match.group(1)) if match else ""
        probability = f'<div class="win-pct">{percent}<span class="unit">%</span></div>' if percent else ""
        score = _element_text(slot, "final-score") if completed else ""
        score_html = '<div class="final-score">' + escape(score) + '</div>' if score else ""
        rows.append(
            '<div class="team-slot"><img class="team-logo" width="44" height="44" loading="lazy" alt="" src="'
            + escape(_logo(slot), quote=True) + '"><div class="team-name">' + escape(name)
            + '</div>' + probability + score_html + '</div>'
        )
    date = metadata.get("date") or attrs.get("data-date") or ""
    if not date:
        match = re.search(r'card-details-(\d{4}-\d{2}-\d{2})', source)
        date = match.group(1) if match else ""
    confidence = _percent(attrs.get("data-conf"))
    picked = attrs.get("data-pick") or ""
    public = {
        "data-game-id": attrs.get("data-game-id") or "",
        "data-away": metadata.get("away") or attrs.get("data-away") or names[0],
        "data-home": metadata.get("home") or attrs.get("data-home") or names[1],
        "data-date": date, "data-league": attrs.get("data-league") or "",
        "data-time": attrs.get("data-time") or "", "data-pick": picked, "data-conf": confidence,
    }
    tag_attrs = "".join(f' {key}="{escape(str(value), quote=True)}"' for key, value in public.items())
    confidence_html = (
        '<div class="card-confidence">Forecast confidence · ' + escape(picked)
        + ' <strong>' + confidence + '%</strong></div>'
        if confidence and picked and not any('class="win-pct"' in row for row in rows) else ""
    )
    draw_html = ""
    draws = blocks(source, lambda tag, a: "draw-slot" in _classes(a))
    if draws:
        draw = source[draws[0].start:draws[0].end]
        match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*%", _element_text(draw, "win-pct"))
        percent = _percent(match.group(1)) if match else ""
        if percent:
            draw_html = '<div class="soccer-draw-row"><div class="draw-slot">Draw<div class="win-pct">' + percent + '%</div></div></div>'
    # Public exchange volume (Kalshi) — keep on free NBA React cards when enrich injected it.
    kalshi_html = ""
    kalshi_blocks = blocks(
        source,
        lambda tag, a: tag == "div" and (
            a.get("data-kalshi") == "1" or "kalshi-chip" in _classes(a)
        ),
    )
    if kalshi_blocks:
        kalshi_html = source[kalshi_blocks[0].start:kalshi_blocks[0].end].replace(
            "Exchange volume", "Contracts traded"
        )
    login = '' if logged_in else '<a href="/login">Log in</a> or '
    time_label = _element_text(source, "game-time") or public["data-time"]
    if completed and "FINAL" not in time_label.upper():
        time_label = (time_label + " · FINAL").strip(" ·")
    html = (
        '<div class="game-card-stack game-card pick-card pl-free-card" data-pick-card' + tag_attrs + '>'
        '<header class="pick-card-header"><span class="league-badge">'
        + escape(_element_text(source, "league-badge") or public["data-league"])
        + '</span><span class="game-time">'
        + escape(time_label)
        + '</span></header><div class="matchup-row">' + rows[0] + '<div class="matchup-at">@</div>'
        + rows[1] + '</div>' + draw_html + confidence_html + kalshi_html
        + '<div class="odds-pricing-locked">Prices, lines, projections and additional features require premium. '
        + login + '<a href="/plans">See plans</a>.</div></div>'
    )
    return {"html": html, "home": metadata.get("home") or public["data-home"],
            "away": metadata.get("away") or public["data-away"], "date": date}


def free_cards_payload(payload, logged_in=False):
    """Free/guest cards API: whitelist face only (never ship paid pick-v2 HTML).

    Opt-in PL_LOCAL_FULL_CARDS=1 keeps full pick-v2/Kalshi markup on localhost for
    UI testing. Default off — localhost free visitors (and any Host mishap) must
    still get the stripped face. Gate failed NFL/soccer free feeds on 2026-11-30.
    """
    import os
    try:
        from flask import has_request_context, request
        host = ((request.host or "").split(":")[0].lower()
                if has_request_context() else "")
        path = (request.path or "") if has_request_context() else ""
        local = host in ("127.0.0.1", "localhost")
        # /api/web/sports/<slug>/cards — slug is e.g. nfl-picks, soccer-picks
        kalshi_cards = bool(re.search(
            r"/api/web/sports/[a-z0-9-]+/cards/?$", path, re.I
        ))
        _m = re.search(r"/api/web/sports/([a-z0-9]+)-", path, re.I)
        sport_guess = (_m.group(1).upper() if _m else "") or (
            payload.get("sport") if isinstance(payload, dict) else ""
        ) or "NBA"
    except Exception:
        local = kalshi_cards = False
        sport_guess = "NBA"
        path = host = ""
    allow_full = os.environ.get("PL_LOCAL_FULL_CARDS", "").strip().lower() in {"1", "true", "yes"}
    if allow_full and local and kalshi_cards:
        cards = []
        for card in payload.get("cards") or []:
            if not isinstance(card, dict):
                continue
            html = (card.get("html") or "").replace("Exchange volume", "Contracts traded")
            cards.append(card if html == (card.get("html") or "") else dict(card, html=html))
        paging = {k: payload[k] for k in ("offset", "nextOffset", "hasMore", "building", "refreshing", "retryAfter", "nextAvailable")
                  if k in payload}
        css = payload.get("css") or ""
        if any('data-kalshi="1"' in (c.get("html") or "") for c in cards) and "kalshi-chip" not in css:
            try:
                from kalshi_nba.board import _CHIP_CSS
                css = (css or "") + _CHIP_CSS
            except Exception:
                css = (css or "") + "\n" + (
                    ".kalshi-chip{margin:12px 12px 14px;padding:0;overflow:hidden;border-radius:14px;"
                    "background:rgba(236,253,245,.35);border:1px solid #a7f3d0}"
                    ".kalshi-chip-grid{display:grid!important;grid-template-columns:repeat(4,minmax(0,1fr));gap:0;background:#fff}"
                )
        # Ensure pick-v2 CSS is present when cards use the shared face.
        if any(("pl-pick-v2" in (c.get("html") or "") or "nba-pick-v2" in (c.get("html") or "")
                or "nhl-pick-v2" in (c.get("html") or "")) for c in cards):
            if "pl-pick-v2" not in css and "nba-pick-v2" not in css and "nhl-pick-v2" not in css:
                try:
                    from pathlib import Path as _P
                    _sheet = _P(__file__).resolve().parent / "static" / "css" / "pick-v2-cards.css"
                    if _sheet.is_file():
                        css = (css or "") + "\n" + _sheet.read_text()
                except Exception:
                    pass
        return {
            "cards": cards,
            "total": payload.get("total", len(cards)),
            "css": css or PUBLIC_CARD_CSS,
            "shareImage": payload.get("shareImage") or "",
            "sport": payload.get("sport", "") or sport_guess,
            **paging,
        }
    cards = [free_card(card.get("html") or "", card, logged_in)
             for card in payload.get("cards") or [] if isinstance(card, dict)]
    paging = {k: payload[k] for k in ("offset", "nextOffset", "hasMore", "building", "refreshing", "retryAfter", "nextAvailable")
              if k in payload}
    return {"cards": cards, "total": payload.get("total", len(cards)), "css": PUBLIC_CARD_CSS,
            "shareImage": "", "sport": payload.get("sport", ""), **paging}


def _prediction_path(path):
    return _PREDICTION_PATH.match(path) or _SPORT_ALIAS.match(path) or path.startswith("/sport/SOCCER/predictions/")


def _results_path(path):
    return (bool(_RESULT_PATH.match(path) or _RESULT_ALIAS.match(path))
            or path.startswith((
                "/historic-results/",
                "/share/results/",
                "/share/daily-report/",
                "/share/predictions/",  # picks social jpg + /view/ (same as results share)
            ))
            or path in (
                "/daily-report",
                "/last-season-results",
                "/all-sports-results",
                "/historic-results",
                "/cfl/results-share.jpg",
                "/cfl/share.jpg",
                "/tennis/share.jpg",
                "/tennis-picks/share.jpg",
                "/ufc/share.jpg",
                "/ufc-picks/share.jpg",
                "/ufc/api/results",
            )
            or bool(re.fullmatch(rf"/sport/{_SPORT_RE}/spreads/results", path, re.I))
            or bool(re.match(r"^/api/web/sports/[^/]+/results/?$", path)))


def _feature_query():
    from flask import request
    return ((request.args.get("market") or "").lower() not in ("", "ml", "moneyline", "win")
            or (request.args.get("view") or "").lower() in {
                "chart", "spread", "spreads", "total", "totals", "ats", "markets", "tabbed", "tabs"})


def _app_feed_authorized() -> bool:
    """Streamly/ClipForge video API — only the shared app key, not visitor sessions."""
    import hmac
    import os
    from flask import request

    path = request.path.rstrip("/") or "/"
    if not (path.startswith("/api/app/") or path == "/api/app"):
        return False
    key = (os.environ.get("PL_APP_API_KEY") or "").strip()
    given = (request.headers.get("X-PL-App-Key") or "").strip()
    return bool(key) and bool(given) and hmac.compare_digest(key, given)


def _public_request():
    from flask import request
    path = request.path.rstrip("/") or "/"
    if path.startswith(("/player-props-api/", "/player-props/assets/", "/performance/")):
        return False
    if request.blueprint in ("auth", "affiliate"):
        return True
    if path.startswith(("/static/", "/sport-static/", "/soro-img/", "/blog/", "/cdn/")):
        return True
    # Video app feed: paywall does not apply when X-PL-App-Key matches PL_APP_API_KEY.
    # Wrong/missing key still denied here (or by app_api). Customer picks paywall unchanged.
    if _app_feed_authorized():
        return True
    if path in _PUBLIC_PAGES or path == "/blog" or _results_path(path):
        return True
    if _prediction_path(path) or _CARD_API_PATH.match(path) or path.startswith("/api/picks/"):
        return not _feature_query()
    return path in _PUBLIC_API


def _denied():
    from flask import jsonify, make_response, render_template, request
    from flask_login import current_user
    logged_in = bool(current_user.is_authenticated)
    login_url = "/login?next=" + quote(request.full_path.rstrip("?"), safe="")
    if "/api/" in request.path or request.path.startswith("/player-props-api/"):
        response = jsonify({"locked": True, "loggedIn": logged_in, "premium": False,
                            "error": "Premium membership is required.", "loginUrl": login_url})
        response.status_code = 403 if logged_in else 401
    else:
        response = make_response(render_template("premium_required.html", logged_in=logged_in,
                                                login_url=login_url), 403)
    response.headers["Cache-Control"] = "private, no-store"
    response.vary.add("Cookie")
    return response


def install_access_policy(app):
    from flask import request

    @app.before_request
    def _premium_features():
        from auth_system import is_premium_user
        if request.endpoint is None or is_premium_user() or _public_request():
            return None
        if request.endpoint == "seo_picks_page":
            return None
        return _denied()


_FREE_DONE = OrderedDict()
_FREE_LOCK = threading.Lock()
_FREE_BYTES_MAX = 48 * 1024 * 1024
_UNCHANGED = b""
_free_bytes = 0


def _remember_free(key, data):
    """Free copies are pure functions of the source body, so a repeat is served without re-parsing."""
    global _free_bytes
    with _FREE_LOCK:
        if key in _FREE_DONE:
            return
        _FREE_DONE[key] = data
        _free_bytes += len(data)
        while _free_bytes > _FREE_BYTES_MAX or len(_FREE_DONE) > 400:
            _free_bytes -= len(_FREE_DONE.popitem(last=False)[1])


def enforce_response(response):
    """Final delivery boundary, including cached and compressed response bodies."""
    from flask import current_app, render_template, request
    from flask_login import current_user
    from markupsafe import Markup
    from auth_system import is_premium_user
    path = request.path.rstrip("/") or "/"
    if (path.startswith(("/static/", "/sport-static/", "/soro-img/", "/cdn/"))
            or response.status_code != 200 or response.direct_passthrough):
        return response
    # Require a real login first. Card SSR monkey-patches is_premium_user()→True
    # on background threads (gthread); that made logged-out soccer feeds look paid
    # (gate 2026-11-30: private=True with auth=False).
    _authed = bool(getattr(current_user, "is_authenticated", False))
    private = _authed and bool(is_premium_user())
    if private or path.startswith(("/api/", "/player-props-api/")) or not _public_request():
        response.headers["Cache-Control"] = "private, no-store"
        response.vary.add("Cookie")
    try:
        encoding = response.headers.get("Content-Encoding", "")
        raw = response.get_data()
        if not private:
            key = (hashlib.blake2b(raw, digest_size=16).digest(), request.url, encoding,
                   bool(current_user.is_authenticated), _RAW_PAGE_SOURCE.get())
            with _FREE_LOCK:
                kept = _FREE_DONE.get(key)
                if kept is not None:
                    _FREE_DONE.move_to_end(key)
            if kept is not None:
                if kept is not _UNCHANGED:
                    response.set_data(kept)
                    response.headers["Cache-Control"] = "private, no-store"
                    response.vary.add("Cookie")
                return response
        body = gzip.decompress(raw) if encoding == "gzip" else raw
        if private:
            if response.mimetype == "text/html":
                text = strip_upsell_for_paid(body.decode("utf-8"))
                if 'src="/static/js/pl-access.js"' not in text:
                    script = '<script src="/static/js/pl-access.js" defer></script>'
                    text = re.sub(r"</body\s*>", lambda m: script + m.group(0), text, count=1, flags=re.I) if re.search(r"</body\s*>", text, re.I) else text + script
                out = text.encode()
                if out != body:
                    response.set_data(gzip.compress(out, compresslevel=5) if encoding == "gzip" else out)
            return response
        logged_in = bool(current_user.is_authenticated)
        out = body
        if response.is_json:
            payload = json.loads(body)
            if _CARD_API_PATH.match(path):
                payload = free_cards_payload(payload, logged_in)
            elif path.startswith("/api/picks/"):
                payload = lock_api_picks(payload)
            elif path == "/api/web/golf":
                payload = {
                    "events": [{k: row.get(k) for k in ("id", "name", "date", "status", "group", "selected")}
                               for row in payload.get("events", [])],
                    "selected": payload.get("selected", ""), "picks": [], "locked": True,
                    "field": [{k: row.get(k) for k in ("rank", "photo", "player", "win")}
                              for row in payload.get("field", [])],
                }
            out = json.dumps(payload, separators=(",", ":")).encode()
        elif response.mimetype == "text/html" and not _RAW_PAGE_SOURCE.get():
            text = body.decode("utf-8")
            found = _card_blocks(text)
            if _prediction_path(path) or path == "/":
                cards = [free_card(text[b.start:b.end], logged_in=logged_in) for b in found]
                out = render_template(
                    "free_predictions.html", cards=[Markup(card["html"]) for card in cards],
                    public_css=Markup(PUBLIC_CARD_CSS),
                ).encode()
            elif _results_path(path):
                for block in reversed(found):
                    source = text[block.start:block.end]
                    if not _completed_card(source, block.attrs):
                        text = text[:block.start] + free_card(source, logged_in=logged_in)["html"] + text[block.end:]
                out = text.encode()
        if out != body:
            response.set_data(gzip.compress(out, compresslevel=5) if encoding == "gzip" else out)
            response.headers["Cache-Control"] = "private, no-store"
            response.vary.add("Cookie")
            _remember_free(key, response.get_data())
        else:
            _remember_free(key, _UNCHANGED)
        return response
    except Exception:
        current_app.logger.exception("Premium delivery boundary failed; denying response")
        return _denied()
