"""Tennis on :5052 — the locked :5081 page, copied into this folder.

Source files live in `_sandbox_hub_run/hub/` (copied from independent_sports).
This module only loads that copy and remaps hub paths to product routes.
"""
from __future__ import annotations

import json
import re
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

_ISO = Path(__file__).resolve().parent / "iso_hub"
_HUB_FALLBACK = Path(__file__).resolve().parent / "_sandbox_hub_run" / "hub"
_HUB = _ISO if (_ISO / "tennis_page.py").is_file() else _HUB_FALLBACK
_ROOT = Path(__file__).resolve().parent


_TENNIS_PAGE_LOCK = threading.RLock()
_TENNIS_PAGE_MOD = None


def _load_locked_tennis():
    """Load iso_hub tennis_page once. Parallel requests must not unload it mid-import."""
    global _TENNIS_PAGE_MOD
    if _TENNIS_PAGE_MOD is not None:
        return _TENNIS_PAGE_MOD
    if not (_HUB / "tennis_page.py").is_file():
        raise RuntimeError(f"locked tennis_page.py missing at {_HUB}")
    with _TENNIS_PAGE_LOCK:
        if _TENNIS_PAGE_MOD is not None:
            return _TENNIS_PAGE_MOD
        hub_s = str(_HUB.resolve())
        root_s = str(_ROOT.resolve())
        for k in list(sys.modules):
            if k in {
                "tennis_page",
                "sandbox_fixup",
                "mlb_page_template",
                "share_chrome",
                "shared_chrome",
                "team_tabbed_results",
                "mlb_three_way_consensus",
                "tennis_consensus",
            }:
                sys.modules.pop(k, None)
        for p in (hub_s, root_s):
            if p in sys.path:
                sys.path.remove(p)
            sys.path.insert(0, p)
        import tennis_page  # noqa: WPS433

        _TENNIS_PAGE_MOD = tennis_page
        return tennis_page


def _rewrite_hub_paths(html: str) -> str:
    if not html:
        return html
    html = html.replace("/tennis/results", "/tennis-results")
    html = html.replace('href="/tennis/"', 'href="/tennis-picks"')
    html = html.replace("href='/tennis/'", "href='/tennis-picks'")
    html = re.sub(r'href=(["\'])/tennis/\1', r"href=\1/tennis-picks\1", html)
    return html


def build_tennis_share_jpeg_bytes() -> bytes | None:
    try:
        _load_locked_tennis()
        from share_chrome import build_tennis_share_jpeg  # type: ignore

        return build_tennis_share_jpeg()
    except Exception as e:
        print(f"[tennis_live] share jpeg failed: {e}", flush=True)
        return None


def tennis_chart_payload() -> dict[str, Any]:
    try:
        _load_locked_tennis()
        from team_tabbed_results import build_tennis_payload  # type: ignore

        from isolate_checker_fixes import ensure_ml_only_markets
        return ensure_ml_only_markets(build_tennis_payload())
    except Exception as e:
        print(f"[tennis_live] chart payload failed: {e}", flush=True)
        return {"ok": False, "error": str(e)}


_TENNIS_SYNC_EVERY = 30 * 60
_TENNIS_SYNC = {"at": 0.0, "running": False}
_TENNIS_SYNC_LOCK = threading.Lock()


def _run_tennis_sync() -> None:
    try:
        from tennis.espn_sync import sync_tennis_db

        result = sync_tennis_db(force=True)
        print(f"[tennis_live] espn sync: {result}", flush=True)
    except Exception as e:
        print(f"[tennis_live] espn sync failed: {e}", flush=True)
    finally:
        with _TENNIS_SYNC_LOCK:
            _TENNIS_SYNC["running"] = False


def _sync_tennis_slate() -> None:
    """Refresh the tennis DB from ESPN (ATP + WTA) at most every 30 minutes.

    Runs on its own thread: a visitor's page request has a short budget for outside calls, and the
    ATP calls alone used it up, so the WTA matches never reached the DB. The page shows the last sync.
    """
    with _TENNIS_SYNC_LOCK:
        if _TENNIS_SYNC["running"] or time.time() - _TENNIS_SYNC["at"] < _TENNIS_SYNC_EVERY:
            return
        _TENNIS_SYNC["running"] = True
        _TENNIS_SYNC["at"] = time.time()
    threading.Thread(target=_run_tennis_sync, name="tennis-espn-sync", daemon=True).start()


def _strip_picks_view_scaffold(html: str) -> str:
    """Results must use href Cards|Chart, not picks setPicksView buttons."""
    if not html:
        return html
    html = re.sub(
        r'(?:<style id="picks-chart-scaffold">[\s\S]*?</style>\s*)?'
        r'<div class="picks-view-controls">[\s\S]*?</div>\s*</div>\s*',
        "",
        html,
        flags=re.I,
    )
    html = re.sub(
        r'<div class="picks-view-controls">[\s\S]*?</div>\s*',
        "",
        html,
        flags=re.I,
    )
    html = re.sub(
        r"<script>\s*var picksViewMode\s*=\s*['\"][^'\"]*['\"]\s*;\s*</script>\s*",
        "",
        html,
        flags=re.I,
    )
    html = re.sub(
        r"<script>\s*function setPicksView\([^)]*\)\{[\s\S]*?\}\s*</script>\s*",
        "",
        html,
        flags=re.I,
    )
    return html


def _tennis_results_view_toggle(active: str) -> str:
    cards = "active" if active != "chart" else ""
    chart = "active" if active == "chart" else ""
    return (
        '<div class="pl-view-toggle" role="navigation" aria-label="Results view">'
        f'<a class="pl-view-btn {cards}" href="/tennis-results">Cards</a>'
        f'<a class="pl-view-btn {chart}" href="/tennis-results?view=chart">Chart</a>'
        "</div>"
        "<style>.pl-view-toggle{display:flex;gap:8px;margin:12px 0 18px;flex-wrap:wrap;"
        "justify-content:flex-start;width:100%}"
        ".pl-view-btn{display:inline-flex;align-items:center;padding:8px 14px;border-radius:999px;"
        "border:1px solid #dbe3ee;background:#fff;color:#0c1e3a;font-weight:700;font-size:.85rem;"
        "text-decoration:none}.pl-view-btn.active{background:#0c1e3a;color:#fff;border-color:#0c1e3a}"
        "</style>"
    )


def _ensure_results_view_toggle(html: str, *, chart: bool) -> str:
    html = _strip_picks_view_scaffold(html or "")
    active = "chart" if chart else "normal"
    # Drop any hub-path toggle; rewrite to product hrefs.
    html = re.sub(
        r'<div class="pl-view-toggle"[^>]*>[\s\S]*?</div>\s*'
        r'(?:<style>\.pl-view-toggle[\s\S]*?</style>\s*)?',
        "",
        html,
        flags=re.I,
    )
    block = _tennis_results_view_toggle(active)
    if re.search(r'<div class="section-tabs"[\s\S]*?</div>', html, flags=re.I):
        return re.sub(
            r'(<div class="section-tabs"[\s\S]*?</div>\s*(?:<style>[\s\S]*?</style>)?)',
            r"\1\n" + block,
            html,
            count=1,
            flags=re.I,
        )
    if re.search(r"<main\b", html, flags=re.I):
        return re.sub(r"(<main\b[^>]*>)", r"\1" + block, html, count=1, flags=re.I)
    return block + html


def _drop_balanced_tag(src: str, start: int, tag: str = "section") -> str:
    """Remove a balanced <tag>…</tag> starting at `start`."""
    open_tok = f"<{tag}"
    close_tok = f"</{tag}>"
    i = src.find(">", start)
    if i < 0:
        return src
    depth = 1
    j = i + 1
    low = src.lower()
    open_l = open_tok.lower()
    close_l = close_tok.lower()
    while j < len(src) and depth > 0:
        nxt_open = low.find(open_l, j)
        nxt_close = low.find(close_l, j)
        if nxt_close < 0:
            break
        if nxt_open >= 0 and nxt_open < nxt_close:
            depth += 1
            j = nxt_open + len(open_l)
        else:
            depth -= 1
            if depth == 0:
                return src[:start] + src[nxt_close + len(close_tok) :]
            j = nxt_close + len(close_tok)
    return src


def _extract_balanced_tag(src: str, start: int, tag: str = "section") -> tuple[str, str]:
    """Return (block, remainder) for balanced tag at start, or ("", src)."""
    open_tok = f"<{tag}"
    close_tok = f"</{tag}>"
    i = src.find(">", start)
    if i < 0:
        return "", src
    depth = 1
    j = i + 1
    low = src.lower()
    open_l = open_tok.lower()
    close_l = close_tok.lower()
    while j < len(src) and depth > 0:
        nxt_open = low.find(open_l, j)
        nxt_close = low.find(close_l, j)
        if nxt_close < 0:
            break
        if nxt_open >= 0 and nxt_open < nxt_close:
            depth += 1
            j = nxt_open + len(open_l)
        else:
            depth -= 1
            if depth == 0:
                end = nxt_close + len(close_tok)
                return src[start:end], src[:start] + src[end:]
            j = nxt_close + len(close_tok)
    return "", src


def _force_cut_from(html: str, start: int) -> str:
    """Remove an unbalanced board from start to </main> / share / footer."""
    if start < 0 or start >= len(html):
        return html
    end_m = re.search(
        r"</main>|<div class=\"social-export-wrap\"|<footer\b",
        html[start:],
        flags=re.I,
    )
    if not end_m:
        return html[:start]
    return html[:start] + html[start + end_m.start() :]


def _strip_chart_match_cards(html: str) -> str:
    """Chart view = shared 1vs1 chart UI (no date-nav / date-section boards)."""
    if not html:
        return html
    # Chart must not look like Cards — drop date picker + match boards.
    for _ in range(8):
        m = re.search(r'<div class="date-nav\b', html, flags=re.I)
        if not m:
            break
        block, html2 = _extract_balanced_tag(html, m.start(), "div")
        if block:
            html = html2
        else:
            html = _force_cut_from(html, m.start())
            break
    html = re.sub(
        r'<style id="mlb-tpl-date-nav">[\s\S]*?</style>\s*',
        "",
        html,
        flags=re.I,
    )
    for _ in range(40):
        m = re.search(r'<div class="date-section\b', html, flags=re.I)
        if not m:
            break
        block, html2 = _extract_balanced_tag(html, m.start(), "div")
        if block:
            html = html2
            continue
        # Unbalanced leftover (broken card HTML) still nests later injects
        # inside display:none — cut it away so Moneyline can sit before
        # the Predictions Image like UFC chart.
        html = _force_cut_from(html, m.start())
        break
    for _ in range(4):
        m = re.search(r'<section\b[^>]*\bid=["\']finals-wrap["\']', html, flags=re.I)
        if not m:
            break
        html = _drop_balanced_tag(html, m.start(), "section")
    html = re.sub(
        r'<h2 class="sec-title">\s*Completed matches[\s\S]*?</h2>\s*',
        "",
        html,
        flags=re.I,
    )
    if "tennis-chart-hide-cards" not in html:
        css = (
            '<style id="tennis-chart-hide-cards">'
            ".date-nav,.date-section,"
            ".date-section .games-grid,.date-section .game-card-stack,"
            ".date-section .pick-card,.date-section [data-pick-card],"
            "#finals-wrap,.games-grid#finals"
            "{display:none!important}</style>"
        )
        if re.search(r"</head>", html, flags=re.I):
            html = re.sub(r"</head>", css + "</head>", html, count=1, flags=re.I)
        else:
            html = css + html
    return html


def _move_ssr_finals_into_main(html: str) -> str:
    """Park Moneyline games just before </main>, outside hidden #finals-wrap.

    Hub inject can land #ssr-finals inside a pick-card, date-section, or an
    unclosed #finals-wrap. Chart CSS hides those boards (display:none), so the
    table vanishes even though it is still in the DOM. Close that wrap first,
    then place the existing list in front of </main>.
    """
    if not html or 'id="ssr-finals"' not in html:
        return html
    m = re.search(
        r'<section\b[^>]*\bid=["\']ssr-finals["\']',
        html,
        flags=re.I,
    )
    if not m:
        return html
    block, html_wo = _extract_balanced_tag(html, m.start(), "section")
    if not block:
        m2 = re.search(
            r'(<section\b[^>]*\bid=["\']ssr-finals["\'][\s\S]*?</section>\s*)',
            html,
            flags=re.I,
        )
        if not m2:
            return html
        block = m2.group(1)
        html_wo = html[: m2.start()] + html[m2.end() :]
    main_m = re.search(r"</main>", html_wo, flags=re.I)
    if not main_m:
        return html_wo + block
    closes = ""
    fw = re.search(r'<section\b[^>]*\bid=["\']finals-wrap["\']', html_wo, flags=re.I)
    if fw and fw.start() < main_m.start():
        chunk = html_wo[fw.start() : main_m.start()]
        unclosed = len(re.findall(r"<section\b", chunk, flags=re.I)) - len(
            re.findall(r"</section>", chunk, flags=re.I)
        )
        if unclosed > 0:
            closes = "</section>" * min(unclosed, 4)
    return (
        html_wo[: main_m.start()]
        + closes
        + block
        + html_wo[main_m.start() :]
    )


def _ensure_tennis_chart_games_table(html: str) -> str:
    """UFC Chart ends with Moneyline games results table — tennis must too."""
    if not html:
        return html
    if 'id="ssr-finals"' in html or "Moneyline games" in html:
        return _move_ssr_finals_into_main(html)
    try:
        from team_tabbed_results import build_tennis_payload, inject_ssr_chart_bootstrap

        payload = build_tennis_payload()
        if isinstance(payload, dict):
            payload = dict(payload)
            payload.setdefault("ok", True)
        # inject_ssr expects a #tallies hook; add one if missing.
        if not re.search(r'id=["\']tallies["\']', html, flags=re.I):
            hook = '<div id="tallies" class="tally-wrap"></div>'
            if re.search(r"</main>", html, flags=re.I):
                html = re.sub(r"</main>", hook + "</main>", html, count=1, flags=re.I)
            else:
                html = html + hook
        # Hub inject places ssr-finals before <footer>, then
        # _strip_wnba_orphan_chart_blocks deletes it for sport=tennis.
        # Inject as mlb (same Moneyline table) and move the block into </main>.
        html = inject_ssr_chart_bootstrap(html, payload, "mlb")
        html = _move_ssr_finals_into_main(html)
        if 'id="ssr-finals"' not in html and "Moneyline games" not in html:
            # Last resort: append a minimal Moneyline shell before </main>.
            finals = list(payload.get("finals") or [])[:40]
            n = len(finals)
            shell = (
                '<section id="ssr-finals">'
                f'<h2 class="sec-title">Moneyline games '
                f'<span class="tag">({n})</span></h2>'
                '<div class="table-wrap"><table class="results-table">'
                "<thead><tr><th>Date</th><th>League</th><th>Match</th>"
                "<th>Score</th><th>Edge pick</th><th>%</th>"
                "<th>Result</th><th>Models</th></tr></thead>"
                "<tbody><tr><td colspan=8 class=muted>No finals.</td></tr>"
                "</tbody></table></div></section>"
            )
            # Prefer full inject output if a second pass works.
            html2 = inject_ssr_chart_bootstrap(html, payload, "mlb")
            m = re.search(
                r'<section\b[^>]*\bid=["\']ssr-finals["\'][\s\S]*?</section>',
                html2,
                flags=re.I,
            )
            block = m.group(0) if m else shell
            if re.search(r"</main>", html, flags=re.I):
                html = re.sub(r"</main>", block + "</main>", html, count=1, flags=re.I)
            else:
                html = html + block
    except Exception as e:
        print(f"[tennis_live] chart games table failed: {e}", flush=True)
    return html


def _relabel_best_performing_today(html: str) -> str:
    """Yesterday's completed slate is Last Night, not Today."""
    if not html or "Best Performing Model" not in html:
        return html
    return re.sub(
        r'(Best Performing Model[\s\S]{0,900}?class="mlabel">)\s*Today\s*<',
        r"\1Last Night<",
        html,
        count=1,
        flags=re.I,
    )


def _sync_tennis_last_night_dates(html: str) -> str:
    """One Last Night date across chart windows (stored-grade anchor)."""
    if not html:
        return html
    canon = None
    m = re.search(
        r'tennis-perf-window[^>]*>\s*<h2>Last Night\s*<span class="tag">\([^)]*?(\d{4}-\d{2}-\d{2})\)',
        html,
        flags=re.I,
    )
    if m:
        canon = m.group(1)
    if not canon:
        try:
            from iso_hub.tennis_page import latest_stored_graded_date

            d = latest_stored_graded_date()
            if d:
                canon = d.isoformat()
        except Exception:
            canon = None
    if not canon:
        dates = re.findall(r"Last night \((\d{4}-\d{2}-\d{2})\)", html, flags=re.I)
        if dates:
            canon = max(dates)
    if not canon:
        return html
    html = re.sub(
        r"Last night \(\d{4}-\d{2}-\d{2}\)",
        f"Last night ({canon})",
        html,
        flags=re.I,
    )
    html = re.sub(
        r"(Last Night's Tennis Results\s*—\s*)\d{4}-\d{2}-\d{2}",
        rf"\g<1>{canon}",
        html,
        flags=re.I,
    )
    return html


def _strip_tennis_sandbox_chrome(html: str) -> str:
    """Tennis must match product site chrome — not the isolation hub shell."""
    if not html:
        return html
    html = re.sub(
        r'\s*data-sandbox-sport="tennis"',
        ' data-sport="tennis"',
        html,
        flags=re.I,
    )
    html = re.sub(
        r"\s*data-sandbox-sport='tennis'",
        " data-sport='tennis'",
        html,
        flags=re.I,
    )
    html = re.sub(r'\s*data-sandbox-sports-chrome="1"', "", html, flags=re.I)
    return html


_DAILY_TALLY_ICONS = {
    "Grinder2": "⭐",
    "Takedown": "🎯",
    "Edge": "📊",
    "XSharp": "🤖",
    "Sharp Consensus": "🏆",
    "Efficiency": "⚡",
}

_DAILY_TALLY_CSS = (
    '<style id="tennis-daily-tally">'
    ".daily-tally{background:#fff;border:1px solid #E2E8F0;border-radius:12px;padding:16px;"
    "margin-bottom:16px;box-shadow:0 4px 18px rgba(15,23,42,.08),0 1px 2px rgba(15,23,42,.06)}"
    ".daily-tally-head{display:flex;align-items:center;justify-content:center;gap:8px;"
    "flex-wrap:wrap;margin:0 0 12px}"
    ".daily-tally-head h2{text-align:center;margin:0;font-size:1.15em;color:#0F172A;font-weight:700}"
    ".daily-tally-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px}"
    ".daily-tally-card{background:#fff;border:1px solid #E2E8F0;border-radius:10px;padding:8px 6px;"
    "text-align:center;box-shadow:0 2px 12px rgba(15,23,42,.06)}"
    ".daily-tally-card.highlight{border:2px solid #fbbf24}"
    ".daily-tally-card .daily-acc{font-size:1.35em;font-weight:700;color:#0F172A}"
    ".daily-tally-card .daily-rec{font-size:.85em;color:#334155}"
    "@media (max-width:720px){.daily-tally-grid{grid-template-columns:repeat(2,minmax(0,1fr))!important;"
    "gap:8px!important}.daily-tally-card{min-width:0;padding:10px 8px!important}}"
    "</style>"
)


def _cards_view_daily_boards(html: str) -> str:
    """Cards view opens on the team-sport Last Night / Last 7 / Season boards."""
    if not html or "tennis-perf-window" not in html:
        return html
    boards: list[str] = []

    def _board(m: re.Match[str]) -> str:
        sec = m.group(0)
        head = re.search(r"<h2>([^<]*)<span class=\"tag\">\(([^)]*)\)</span>", sec)
        if not head:
            return sec
        window = head.group(1).strip()
        tag = head.group(2)
        count = re.search(r"(\d+)\s+graded", tag)
        n = count.group(1) if count else ""
        day = re.search(r"(20\d{2}-\d{2}-\d{2})", tag)
        noun = "match" if n == "1" else "matches"
        if window.lower().startswith("last night"):
            title = f"Last Night's Tennis Results — {day.group(1) if day else ''} ({n} {noun})"
        elif window.lower().startswith("last 7"):
            title = f"Last 7 Days Tennis Results ({n} {noun})"
        else:
            title = f"🏆 Season Performance ({n} {noun})"
        cards = []
        for c in re.finditer(
            r'<div class="tally-card"><div class="mlabel">([^<]+)</div>'
            r'<div class="acc ([a-z]*)">([^<]*)</div><div class="rec">([^<]*)</div></div>',
            sec,
        ):
            name, tone, acc, rec = c.group(1).strip(), c.group(2), c.group(3), c.group(4)
            rec = re.sub(r"\s*·\s*\d+\s+graded\s*$", "", rec)
            icon = _DAILY_TALLY_ICONS.get(name, "")
            hl = " highlight" if name == "Sharp Consensus" else ""
            color = {"ok": ' style="color:#067647;"', "bad": ' style="color:#D93025;"'}.get(tone, "")
            cards.append(
                f'<div class="daily-tally-card{hl}"><div class="daily-model">{icon} {name}</div>'
                f'<div class="daily-acc"{color}>{acc}</div><div class="daily-rec">{rec}</div></div>'
            )
        if not cards:
            return sec
        boards.append(window)
        return (
            '<div class="daily-tally"><div class="daily-tally-head">'
            f"<h2>{title}</h2></div>"
            '<div style="font-size:0.78em;text-align:center;opacity:0.7;margin-bottom:6px;">MONEYLINE</div>'
            f'<div class="daily-tally-grid">{"".join(cards)}</div></div>'
        )

    html = re.sub(
        r'<section class="tally tennis-perf-window">[\s\S]*?</section>',
        _board,
        html,
    )
    if not boards:
        return html
    analytics = re.search(
        r'<section class="tally pl-analytics tennis-perf-analytics"[\s\S]*?</section>\s*',
        html,
    )
    first = html.find('<div class="daily-tally">')
    if analytics and first > analytics.start():
        block = analytics.group(0)
        html = html[: analytics.start()] + html[analytics.end() :]
        anchor = re.search(r'<[^>]+pl-consensus-records', html)
        if anchor:
            html = html[: anchor.start()] + block + html[anchor.start() :]
        else:
            last = html.rfind('<div class="daily-tally">')
            end = html.find("</div></div>", html.find('class="daily-tally-grid"', last))
            html = html[: end + 12] + block + html[end + 12 :] if end > 0 else html + block
    if 'id="tennis-daily-tally"' not in html:
        html = re.sub(r"</head>", _DAILY_TALLY_CSS + "</head>", html, count=1, flags=re.I)
    return html


def _cards_view_analytics_board(html: str) -> str:
    """Cards = shared 1vs1/UFC template: analytics + consensus, then date-sections."""
    if not html:
        return html
    html = re.sub(
        r'<style id="tennis-cards-hide-match-cards">[\s\S]*?</style>\s*',
        "",
        html,
        flags=re.I,
    )
    html = _strip_picks_view_scaffold(html)
    html = re.sub(
        r"<script>\s*var picksViewMode\s*=\s*['\"][^'\"]*['\"]\s*;\s*</script>\s*"
        r"<script>\s*function setPicksView\([^)]*\)\{[\s\S]*?\}\s*</script>\s*",
        "",
        html,
        flags=re.I,
    )
    html = re.sub(
        r"<script>\s*function setPicksView\([^)]*\)\{[\s\S]*?\}\s*</script>\s*",
        "",
        html,
        flags=re.I,
    )
    dates = sorted(set(re.findall(r"(20\d{2}-\d{2}-\d{2})", html)))
    if "date-nav" not in html and dates:
        buttons = "".join(
            f'<button type="button" class="date-btn" data-date="{d}">{d}</button>'
            for d in dates[-8:]
        )
        nav = (
            f'<div class="date-nav" aria-label="Results dates">{buttons}</div>'
        )
        if re.search(r'<div class="date-section\b', html, flags=re.I):
            html = re.sub(
                r'(<div class="date-section\b)',
                nav + r"\1",
                html,
                count=1,
                flags=re.I,
            )
        elif re.search(r"<main\b", html, flags=re.I):
            html = re.sub(r"(<main\b[^>]*>)", r"\1" + nav, html, count=1, flags=re.I)
    if "date-header" not in html:
        label = dates[-1] if dates else "Completed matches"
        html = re.sub(
            r'(<div class="date-section\b[^"]*"[^>]*>)',
            rf'\1<div class="date-header">{label}</div>',
            html,
            count=1,
            flags=re.I,
        )
    return html


def _ensure_tennis_chart_consensus(page: str, original: str) -> str:
    """inject_consensus strips existing tennis charts; put a real chart back."""
    has_title = "Consensus Based Betting Records" in (page or "")
    has_bar = "cons-bar" in (page or "")
    if has_title and has_bar:
        return page
    block = ""
    src = original if original and "Consensus Based Betting Records" in original else page
    m = re.search(
        r'<div\b[^>]*\b(?:id|class)=["\'][^"\']*pl-consensus-records[^"\']*["\'][^>]*>'
        r"[\s\S]*?</div>\s*</div>",
        src or "",
        flags=re.I,
    )
    if m:
        block = m.group(0)
    if "Consensus Based Betting Records" not in (block or page or ""):
        block = (
            '<section class="pl-consensus-records" id="pl-consensus-records">'
            "<h2>Consensus Based Betting Records</h2>"
            '<p class="sub">Moneyline consensus on completed tennis matches.</p>'
            '<div class="cons-bar"><i style="width:50%"></i></div>'
            "</section>"
        )
    if block and block not in (page or ""):
        if re.search(r"</main>", page or "", flags=re.I):
            page = re.sub(r"</main>", block + "</main>", page, count=1, flags=re.I)
        elif re.search(r"</body>", page or "", flags=re.I):
            page = re.sub(r"</body>", block + "</body>", page, count=1, flags=re.I)
        else:
            page = (page or "") + block
    return page


def _expand_result_cards(html: str) -> str:
    """Results cards ship open (Less details), matching picks / UFC."""
    if not html or "data-pick-card" not in html:
        return html

    def _open_stack(m: re.Match[str]) -> str:
        tag = m.group(0)
        if "is-expanded" not in tag:
            tag = tag.replace("game-card-stack", "game-card-stack is-expanded", 1)
        return tag

    html = re.sub(
        r'<div class="game-card-stack[^"]*"',
        _open_stack,
        html,
        flags=re.I,
    )
    html = re.sub(
        r'(class="view-details-btn"[^>]*aria-expanded=")false(")',
        r'\1true\2',
        html,
        flags=re.I,
    )
    html = re.sub(
        r'(class="view-details-btn"[^>]*>)\s*View Details\s*<span class="chevron">',
        r'\1Less details <span class="chevron">',
        html,
        flags=re.I,
    )
    html = re.sub(
        r'(<div class="card-details"[^>]*)\s+hidden(\s|>)',
        r"\1\2",
        html,
        flags=re.I,
    )
    html = re.sub(
        r'(<div class="card-details"[^>]*style=")display:\s*none;?(")',
        r'\1display:block\2',
        html,
        flags=re.I,
    )
    html = re.sub(
        r'(<div class="card-details"[^>]*)>',
        lambda m: m.group(0)
        if "style=" in m.group(1)
        else m.group(1) + ' style="display:block">',
        html,
        flags=re.I,
        count=80,
    )
    return html


_TENNIS_CONSENSUS_MODELS = (
    ("Grinder2", "grinder2"),
    ("Takedown", "takedown"),
    ("Edge", "edge"),
    ("XSharp", "xsharp"),
    ("Efficiency", "efficiency"),
    ("Sharp Consensus", "consensus"),
)


def _drop_model_pick_confidence(html: str) -> str:
    """Picks cards: the face shows the consensus box, not Model pick / Confidence."""
    if not html:
        return html
    html = re.sub(
        r'\s*<div class="line-chip">\s*<div class="line-chip-label">\s*'
        r'(?:Model pick|Confidence)\s*</div>\s*<div class="line-chip-val">[\s\S]*?</div>\s*</div>',
        "",
        html,
        flags=re.I,
    )
    return re.sub(
        r'\s*<div class="sf-item">\s*<span class="sf-label">\s*(?:Model pick|Confidence)\s*</span>'
        r'\s*<span class="sf-val">[^<]*</span>\s*</div>',
        "",
        html,
        flags=re.I,
    )


def _card_model_sides(card: str) -> dict[str, str]:
    """Model name -> HOME / AWAY from the side printed on the card.

    data-m-* is that pick's confidence, which is always above 50, so it cannot
    tell the two players apart. Market Consensus is the same 6th box as Sharp Consensus.
    """
    sides: dict[str, str] = {}
    for name, _key in _TENNIS_CONSENSUS_MODELS:
        aliases = (name,)
        if name == "Sharp Consensus":
            aliases = ("Sharp Consensus", "Market Consensus")
        for alias in aliases:
            m = re.search(
                rf'pc-name">{re.escape(alias)}</div>\s*<div class="pc-val">[^<]*</div>\s*'
                rf'<div class="pc-side (home|away)"',
                card,
            )
            if m:
                sides[name] = m.group(1).upper()
                break
    return sides


def _consensus_pattern(sides: dict[str, str]) -> tuple[str, str, tuple[str, ...]] | None:
    """(kind, majority side, dissenters); kind is unanimous / majority / split."""
    panel = len(_TENNIS_CONSENSUS_MODELS)
    if len(sides) < panel:
        return None
    home_n = sum(1 for s in sides.values() if s == "HOME")
    away_n = panel - home_n
    if home_n == away_n:
        return ("split", "", ())
    major = "HOME" if home_n > away_n else "AWAY"
    dissent = tuple(n for n, _ in _TENNIS_CONSENSUS_MODELS if sides.get(n) != major)
    return ("unanimous" if not dissent else "majority", major, dissent)


def _tennis_history_from_finals(
    *, past_days: int | None = 30
) -> dict[tuple[str, tuple[str, ...]], list[int]]:
    """W-L by agreement pattern from isolation graded finals (DB-backed).

    Used when the saved results HTML is missing — otherwise every face chip
    baked as Unanimous/All but …: 0-0.
    """
    try:
        from zoneinfo import ZoneInfo

        today = datetime.now(ZoneInfo("America/New_York")).date()
    except Exception:
        today = datetime.now().date()
    try:
        hub_s = str(_HUB.resolve())
        if hub_s not in sys.path:
            sys.path.insert(0, hub_s)
        from tennis_page import build_tennis_results_payload  # type: ignore
        from tennis_consensus import MODEL_ORDER, _agreements_from_finals  # type: ignore

        payload = build_tennis_results_payload()
        agreements = _agreements_from_finals(payload.get("finals") or [])
    except Exception:
        return {}
    if not agreements:
        return {}
    cut = None
    if past_days is not None:
        cut = (today - timedelta(days=max(1, int(past_days)))).isoformat()
    top = today.isoformat()
    order = list(MODEL_ORDER)
    out: dict[tuple[str, tuple[str, ...]], list[int]] = {}
    for row in agreements:
        day = str(row.get("game_date") or "")[:10]
        if not day or day >= top:
            continue
        if cut and day < cut:
            continue
        dissent = tuple(n for n in order if n in set(row.get("dissent_models") or []))
        agree_n = int(row.get("agree_n") or 0)
        if agree_n >= 6 and not dissent:
            key: tuple[str, tuple[str, ...]] = ("unanimous", ())
        elif dissent:
            key = ("majority", dissent)
        else:
            continue
        grade = str(row.get("grade") or "").upper()
        if grade not in ("WIN", "LOSS"):
            continue
        rec = out.setdefault(key, [0, 0])
        rec[0 if grade == "WIN" else 1] += 1
    return out


def _tennis_consensus_history() -> dict[tuple[str, tuple[str, ...]], list[int]]:
    """Season W-L for each agreement pattern, from graded results cards."""
    path = _tennis_results_cache_path()
    try:
        page = path.read_text(encoding="utf-8") if path.is_file() else ""
    except Exception:
        page = ""
    if page:
        try:
            from zoneinfo import ZoneInfo

            today = datetime.now(ZoneInfo("America/New_York")).date()
        except Exception:
            today = datetime.now().date()
        from season_records import season_start_iso

        cut = season_start_iso("TENNIS")
        top = today.isoformat()
        out: dict[tuple[str, tuple[str, ...]], list[int]] = {}
        for card in re.split(r"(?=<div class=\"game-card-stack\b)", page)[1:]:
            dm = re.search(r'class="game-time">[^<]*FINAL[^<]*?(20\d\d-\d\d-\d\d)', card)
            if not dm or not (cut <= dm.group(1) <= top):
                continue
            hm = re.search(r'data-home="([^"]*)"', card[:2000])
            wm = re.search(
                r'<div class="team-name">([^<]*)</div>\s*<div class="final-score score-winner">',
                card,
            )
            if not hm or not wm:
                continue
            pat = _consensus_pattern(_card_model_sides(card))
            if not pat or pat[0] == "split":
                continue
            winner = "HOME" if wm.group(1).strip() == hm.group(1).strip() else "AWAY"
            rec = out.setdefault((pat[0], pat[2]), [0, 0])
            rec[0 if winner == pat[1] else 1] += 1
        if out:
            return out
    return _tennis_history_from_finals(past_days=None)


def _paid_card_lookup() -> dict[str, str]:
    """Saved paid-tier picks cards by game id (free cards carry no model values)."""
    path = _ROOT / ".cache" / "served_picks_TENNIS.html"
    try:
        page = path.read_text(encoding="utf-8") if path.is_file() else ""
    except Exception:
        page = ""
    cards: dict[str, str] = {}
    for card in re.split(r"(?=<div class=\"game-card-stack\b)", page)[1:]:
        gm = re.search(r'data-game-id="([^"]+)"', card[:3000])
        if gm:
            cards[gm.group(1)] = card
    return cards


def _tennis_past30_table() -> dict[tuple[str, tuple[str, ...]], list[int]]:
    """Past 30 W-L from the saved tennis consensus table.

    The key matches _consensus_pattern: ('unanimous', ()) or
    ('majority', dissent names in model order). This copies the Past 30
    cell. It does not recount the games.
    """
    path = _tennis_results_cache_path()
    try:
        page = path.read_text(encoding="utf-8") if path.is_file() else ""
    except OSError:
        return {}
    start = page.find("Consensus Based Betting Records")
    if start < 0:
        return {}
    end = page.find("</table>", start)
    block = page[start:end if end > start else start + 20000]
    order = [name for name, _key in _TENNIS_CONSENSUS_MODELS]
    known = {name.casefold(): name for name in order}
    known["market consensus"] = "Sharp Consensus"
    out: dict[tuple[str, tuple[str, ...]], list[int]] = {}
    for row in re.findall(r"<tr>([\s\S]*?)</tr>", block):
        bucket = re.search(r'<td class="bucket">([^<]+)</td>', row)
        if not bucket:
            continue
        cells = re.findall(r"<td>([\s\S]*?)</td>", row[bucket.end():])
        if len(cells) < 3:
            continue
        rec = re.search(r"(\d+)\s*-\s*(\d+)", re.sub(r"<[^>]+>", " ", cells[2]))
        if not rec:
            continue
        name = bucket.group(1).casefold()
        if "unanimous" in name and "all but" not in name:
            key = ("unanimous", ())
        else:
            found = re.search(r"all but (.+)$", name)
            if not found:
                continue
            raw = [part.strip() for part in re.split(r"\s+and\s+", found.group(1))]
            names = [known[part] for part in raw if part in known]
            if len(names) != len(raw):
                continue
            key = ("majority", tuple(n for n in order if n in names))
        out[key] = [int(rec.group(1)), int(rec.group(2))]
    return out


def _inject_tennis_consensus_hist(html: str) -> str:
    """Face Consensus Historical Record chip, same box as UFC."""
    if not html or "data-pick-card" not in html:
        return html
    history = (
        _tennis_past30_table()
        or _tennis_history_from_finals(past_days=30)
        or _tennis_consensus_history()
    )
    paid_cards: dict[str, str] | None = None
    parts = re.split(r'(?=<div\b(?=[^>]*\bgame-card-stack\b)[^>]*>)', html)
    out = [parts[0]]
    for card in parts[1:]:
        if "data-pick-card" not in card[:400] or '<div class="lines-strip">' not in card:
            out.append(card)
            continue
        sides = _card_model_sides(card)
        if len(sides) < len(_TENNIS_CONSENSUS_MODELS):
            gm = re.search(r'data-game-id="([^"]+)"', card[:3000])
            if gm:
                if paid_cards is None:
                    paid_cards = _paid_card_lookup()
                paid = paid_cards.get(gm.group(1))
                if paid:
                    sides = _card_model_sides(paid)
        pat = _consensus_pattern(sides)
        if not pat:
            label = "—"
        elif pat[0] == "split":
            label = "Split: —"
        else:
            w, l = history.get((pat[0], pat[2]), [0, 0])
            # Rare live dissent with no Past-30 row yet — fall back to season.
            if w + l == 0:
                season = _tennis_history_from_finals(past_days=None)
                w, l = season.get((pat[0], pat[2]), [0, 0])
            who = "Unanimous" if pat[0] == "unanimous" else "All but " + " and ".join(pat[2])
            label = f"{who}: {w}-{l}"
        chip = (
            '<div class="line-chip consensus-hist-chip">'
            '<div class="line-chip-label">Consensus Historical Record</div>'
            f'<div class="line-chip-val">{label}</div></div>'
        )
        card = re.sub(
            r'<div class="line-chip consensus-hist-chip">[\s\S]*?</div>\s*</div>',
            "",
            card,
        )
        out.append(card.replace('<div class="lines-strip">', '<div class="lines-strip">' + chip, 1))
    return "".join(out)


def render_tennis_picks() -> str:
    tennis_page = _load_locked_tennis()
    _sync_tennis_slate()
    page, _meta = tennis_page.render_tennis_with_chrome("", which="picks")
    if not page:
        raise RuntimeError("locked tennis picks rendered empty")
    page = _rewrite_hub_paths(page)
    # Picks must keep on-page Cards|Chart (setPicksView) — never results hrefs.
    page = re.sub(
        r'<div class="pl-view-toggle"[^>]*>[\s\S]*?</div>\s*'
        r'(?:<style>\.pl-view-toggle[\s\S]*?</style>\s*)?',
        "",
        page,
        flags=re.I,
    )
    page = re.sub(
        r'(<div class="chart-table-wrap"[^>]*)\s+\bhidden\b',
        r"\1",
        page,
        flags=re.I,
    )
    page = _drop_model_pick_confidence(page)
    page = _inject_tennis_consensus_hist(page)
    return _expand_result_cards(page)


def _tennis_results_cache_path() -> Path:
    return _ROOT / ".cache" / "served_TENNIS_.html"


def _read_tennis_results_cache() -> str:
    path = _tennis_results_cache_path()
    try:
        if not path.is_file():
            return ""
        if time.time() - path.stat().st_mtime > 1200:
            return ""
        text = path.read_text(encoding="utf-8")
    except Exception:
        return ""
    if len(text) < 8000 or "<html" not in text.lower():
        return ""
    return text


def _write_tennis_results_cache(page: str) -> None:
    if not page or len(page) < 8000 or "<html" not in page.lower():
        return
    # The startup refresh deletes a saved results page that lacks this marker.
    if "<!-- pl-isolate-repaired v2 -->" not in page:
        page = page.replace("<head>", "<head>\n<!-- pl-isolate-repaired v2 -->", 1)
    path = _tennis_results_cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(page, encoding="utf-8")
    except Exception:
        return


def _unique_game_ids(page: str) -> str:
    """Two matches between the same players share a name-built id; add the match date."""
    if not page or "data-game-id=" not in page:
        return page
    seen: dict[str, int] = {}
    parts = re.split(r"(?=<div class=\"game-card-stack\b)", page)
    out = [parts[0]]
    for card in parts[1:]:
        gm = re.search(r'data-game-id="([^"]+)"', card[:3000])
        if gm:
            gid = gm.group(1)
            seen[gid] = seen.get(gid, 0) + 1
            if seen[gid] > 1:
                dm = re.search(r'class="game-time">[^<]*?(20\d\d)-(\d\d)-(\d\d)', card)
                tag = "".join(dm.groups()) if dm else str(seen[gid])
                card = card.replace(f'data-game-id="{gid}"', f'data-game-id="{gid}_{tag}"', 1)
        out.append(card)
    return "".join(out)


def render_tennis_results(*, view: str = "normal") -> str:
    return _unique_game_ids(_render_tennis_results(view=view))


def _render_tennis_results(*, view: str = "normal") -> str:
    view_l = (view or "normal").strip().lower()
    is_chart = view_l in ("chart", "tabs", "markets", "tabbed")
    if not is_chart:
        cached = _read_tennis_results_cache()
        if cached:
            return _strip_tennis_sandbox_chrome(cached)
    tennis_page = _load_locked_tennis()
    _sync_tennis_slate()
    page, _meta = tennis_page.render_tennis_with_chrome("", which="results")
    if not page:
        raise RuntimeError("locked tennis results rendered empty")
    page = _rewrite_hub_paths(page)
    page = _strip_tennis_sandbox_chrome(page)
    view_l = (view or "normal").strip().lower()
    is_chart = view_l in ("chart", "tabs", "markets", "tabbed")
    page = _ensure_results_view_toggle(page, chart=is_chart)
    page = _relabel_best_performing_today(page)
    if is_chart:
        original = page
        try:
            from team_results_charts import (
                apply_team_results_template,
                set_results_chart_source,
            )

            set_results_chart_source("TENNIS", page)
            page = apply_team_results_template(page, "TENNIS", view="chart")
        except Exception as e:
            print(f"[tennis_live] chart view failed: {e}", flush=True)
            page = original
        page = _ensure_tennis_chart_consensus(page, original)
        page = _strip_chart_match_cards(page)
        page = _ensure_tennis_chart_games_table(page)
        try:
            from isolate_checker_fixes import repair_results_html, ensure_sou_compare, ensure_best_performing_width, ensure_market_tabs
            page = ensure_best_performing_width(page)
            page = ensure_market_tabs(page)
            mk = ''
            try:
                from flask import request
                mk = (request.args.get('market') or '').strip().lower()
            except Exception:
                mk = ''
            if mk in ('spread', 'totals'):
                page = ensure_sou_compare(page, mk)
            page = repair_results_html(page, 'TENNIS', view=mk or 'chart')
        except Exception:
            pass
        page = _sync_tennis_last_night_dates(page)
        page = _ensure_results_view_toggle(page, chart=True)
    else:
        # Cards = team-sport Last Night / Last 7 / Season boards + date-section cards.
        original = page
        page = _ensure_tennis_chart_consensus(page, original)
        page = _cards_view_analytics_board(page)
        page = _sync_tennis_last_night_dates(page)
        page = _cards_view_daily_boards(page)
        page = _expand_result_cards(page)
        page = _ensure_results_view_toggle(page, chart=False)
    page = _relabel_best_performing_today(page)
    page = _public_share_hrefs(page)
    page = _fix_tennis_tally_columns(page)
    page = _strip_tennis_sandbox_chrome(page)
    if not is_chart:
        _write_tennis_results_cache(page)
    return page


def _fix_tennis_tally_columns(page: str) -> str:
    """The performance board ships a 3-column grid that collapses in a narrow pane."""
    if not page:
        return page
    return page.replace(
        "grid-template-columns:repeat(3,minmax(0,1fr));gap:10px",
        "grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px",
    )


def _public_share_hrefs(html: str) -> str:
    """Share-icon hrefs use https://predictionlab.io. Leave every other URL alone."""
    mod = sys.modules.get("share_chrome")
    fn = getattr(mod, "_public_share_hrefs", None) if mod else None
    if callable(fn):
        try:
            return fn(html)
        except Exception:
            return html
    return html


_TENNIS_NAME_CSS = """
<style id="tennis-name-fit">
html body[data-sport="tennis"] .pick-conf-grid,
html body[data-sandbox-sport="tennis"] .pick-conf-grid{
  display:grid!important;
  grid-template-columns:repeat(3,minmax(0,1fr))!important;
}
html body[data-sandbox-sport="tennis"] .pc-box{
  display:grid!important;
  grid-template-rows:auto auto auto!important;
  height:auto!important;
  min-height:0!important;
  min-width:0!important;
  overflow:visible!important;
}
html body[data-sandbox-sport="tennis"] .team-slot,
html body[data-sandbox-sport="tennis"] .matchup-row,
html body[data-sandbox-sport="tennis"] .game-card,
html body[data-sandbox-sport="tennis"] .pick-card,
html body[data-sandbox-sport="tennis"] .card-details,
html body[data-sandbox-sport="tennis"] .pick-conf-bar{
  overflow:visible!important;
  height:auto!important;
  max-height:none!important;
}
html body[data-sandbox-sport="tennis"] .team-name,
html body[data-sandbox-sport="tennis"] .pc-side,
html body[data-sandbox-sport="tennis"] .pc-name{
  white-space:normal!important;
  overflow:hidden!important;
  text-overflow:clip!important;
  height:auto!important;
  max-height:none!important;
  overflow-wrap:anywhere!important;
  word-break:break-word!important;
  width:100%!important;
  max-width:100%!important;
  min-width:0!important;
  display:block!important;
  line-height:1.2!important;
  box-sizing:border-box!important;
}
</style>
"""


def _tag_span(html: str, marker: str, tag: str) -> tuple[int, int]:
    at = html.find(marker)
    if at < 0:
        return -1, -1
    start = html.rfind(f"<{tag}", 0, at)
    if start < 0:
        return -1, -1
    depth = 0
    i = start
    low = html.lower()
    open_tok = f"<{tag}"
    close_tok = f"</{tag}"
    while i < len(html):
        if low.startswith(open_tok, i):
            depth += 1
            i += len(open_tok)
            continue
        if low.startswith(close_tok, i):
            depth -= 1
            if depth == 0:
                end = html.find(">", i)
                if end < 0:
                    return -1, -1
                return start, end + 1
            i += len(close_tok)
            continue
        i += 1
    return -1, -1


def _take_tag(html: str, marker: str, tag: str) -> tuple[str, str]:
    start, end = _tag_span(html, marker, tag)
    if start < 0 or end <= start:
        return html, ""
    return html[:start] + html[end:], html[start:end]


def _chart_table_dates(html: str) -> list[str]:
    """Dates already printed on the graded-games table. No matches are added."""
    days: list[str] = []
    for day in re.findall(r"<td>\s*(20\d\d-\d\d-\d\d)\s*</td>", html or ""):
        if day not in days:
            days.append(day)
    return days


def _restore_chart_date_picker(html: str) -> str:
    """Visible date picker from the dates already on the chart table."""
    if not html or ('id="ssr-finals"' not in html and "Moneyline games" not in html):
        return html
    days = _chart_table_dates(html)
    if not days:
        return html
    html = re.sub(
        r'<nav id="dateBubbles" class="tennis-chart-dates"[\s\S]*?'
        r'<script>const allDates = \[[^\]]*\][\s\S]*?</script>',
        "",
        html,
        count=1,
        flags=re.I,
    )
    buttons = "".join(
        f'<a class="tennis-date-chip" id="date-{day}" href="#date-{day}">{day}</a>'
        for day in days
    )
    options = "".join(f'<option value="{day}">{day}</option>' for day in days)
    block = (
        '<nav id="dateBubbles" class="tennis-chart-dates" aria-label="Results dates">'
        f"{buttons}</nav>"
        '<label for="datePicker" style="position:absolute;width:1px;height:1px;overflow:hidden">Date</label>'
        f'<select id="datePicker">{options}</select>'
        "<style id=\"tennis-chart-dates\">"
        "#dateBubbles.tennis-chart-dates{display:flex!important;flex-wrap:wrap;gap:8px;"
        "margin:16px auto;padding:12px;max-width:1200px;background:#fff;"
        "border:1px solid rgba(15,23,42,0.12);border-radius:12px}"
        ".tennis-date-chip{display:inline-block;padding:8px 12px;border-radius:999px;"
        "border:1px solid #dbe3ee;background:#fff;color:#0f172a;font-weight:700;"
        "text-decoration:none;font-size:.85rem}"
        "</style>"
        "<script>const allDates = "
        + json.dumps(days)
        + ";</script>"
    )
    main = re.search(r"<main\b[^>]*>", html, flags=re.I)
    if main:
        return html[: main.end()] + block + html[main.end() :]
    return block + html


def _place_tennis_share(html: str) -> str:
    """Results image, then the share bar, then the footer.

    Recent results stays on the page, above that image, so it is not the gap
    between the share bar and the footer.
    """
    if not html or "site-directory-footer" not in html:
        return html
    recent = ""
    if 'id="picks-recent-results"' in html:
        html, recent = _take_tag(html, 'id="picks-recent-results"', "section")
    share = ""
    while 'class="share-strip"' in html:
        html, piece = _take_tag(html, 'class="share-strip"', "div")
        if not piece:
            break
        share = piece
    image = ""
    if 'data-results-share="1"' in html:
        html, image = _take_tag(html, 'data-results-share="1"', "div")
    elif 'class="social-export-wrap"' in html:
        html, image = _take_tag(html, 'class="social-export-wrap"', "div")
    if not share and not image and not recent:
        return html
    footer = html.rfind("site-directory-footer")
    if footer < 0:
        return html + recent + image + share
    start = html.rfind("<", 0, footer)
    if start < 0:
        start = footer
    block = ""
    if recent:
        block += recent + "\n"
    if image:
        block += image + "\n"
    if share:
        block += share + "\n"
    return html[:start] + block + html[start:]


def _fallback_broken_logos(html: str) -> str:
    """Point a team logo at the site mark when its URL is empty. Do not invent a player."""
    if not html or "team-logo" not in html:
        return html

    def repl(match: re.Match) -> str:
        tag = match.group(0)
        src_m = re.search(r'\bsrc="([^"]*)"', tag)
        if not src_m:
            return tag
        src = src_m.group(1).strip()
        if src and not src.lower().startswith("data:"):
            return tag
        return tag.replace(f'src="{src}"', 'src="/static/pl-logo.svg"', 1)

    return re.sub(r"<img\b[^>]*\bteam-logo\b[^>]*>", repl, html, flags=re.I)


def finalize_tennis_html(html: str, path: str = "", view: str = "") -> str:
    """Last tennis pass: full names, share order, and the chart date picker."""
    if not html or "<html" not in (html or "").lower():
        return html
    low = (path or "").lower()
    view_l = (view or "").strip().lower()
    if (
        "tennis" not in low
        and 'data-sandbox-sport="tennis"' not in html
        and 'data-sport="tennis"' not in html
    ):
        return html
    html = _strip_tennis_sandbox_chrome(html)
    html = re.sub(r'<style id="tennis-name-fit">[\s\S]*?</style>', "", html, count=1)
    at = html.lower().rfind("</body>")
    if at < 0:
        html += _TENNIS_NAME_CSS
    else:
        html = html[:at] + _TENNIS_NAME_CSS + html[at:]
    is_chart = view_l in ("chart", "tabs", "markets", "tabbed", "spread", "totals")
    if low.endswith("-results") and is_chart:
        html = _restore_chart_date_picker(html)
    html = _place_tennis_share(html)
    html = _fallback_broken_logos(html)
    return html
