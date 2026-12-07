"""Signed-off MLB chart shape + soccer card/books checks.

Consensus Based Betting Records must be dissent combinations
(N/N unanimous, all but …) with color bars — not per-model 0-0 stubs.

PL vs Market must be the Market favorite / PL favorite table with bars —
not the stub title Books · Prediction Lab · XSharp.
"""
from __future__ import annotations

import html as html_lib
import re
from datetime import date, datetime, timedelta

ML_CHART = "Consensus Based Betting Records"
PL_VS_BOOKS = "PL vs Market"
OU_CHART_DOT = "Prediction Lab · XSharp — Totals"
OU_CHART_AMP = "Prediction Lab & XSharp — Totals"
PL_VS_ROWS = (
    "Market favorite",
    "PL favorite",
    "PL vs Market disagree",
    "PL and Market agree",
)
# Match sports: moneyline only — no spread / totals books or chart markets.
_ML_ONLY_LINE_SPORTS = frozenset({"tennis", "ufc", "golf"})


def has_dissent_consensus(html: str) -> bool:
    html = html or ""
    if ML_CHART not in html:
        return False
    if not re.search(r"unanimous|all but", html, flags=re.I):
        return False
    return "cons-bar" in html


def has_pl_vs_sportsbook(html: str) -> bool:
    html = html or ""
    if PL_VS_BOOKS not in html:
        return False
    if any(row not in html for row in PL_VS_ROWS):
        return False
    return "cons-bar" in html


def has_market_tabs(html: str) -> bool:
    html = html or ""
    if not re.search(r">\s*Moneyline\s*<", html, flags=re.I):
        return False
    if not re.search(r">\s*(?:Spread|Run Line|Puck Line)\s*<", html, flags=re.I):
        return False
    return bool(re.search(r">\s*Totals\s*<", html, flags=re.I))


def has_totals_chart(html: str) -> bool:
    html = html or ""
    return OU_CHART_DOT in html or OU_CHART_AMP in html


SPREAD_CHART_DOT = "Prediction Lab · XSharp — Spread"
SPREAD_CHART_AMP = "Prediction Lab & XSharp — Spread"
EMPTY_MARKET_STUB = "No graded games for this market"


def has_spread_chart(html: str) -> bool:
    html = html or ""
    return SPREAD_CHART_DOT in html or SPREAD_CHART_AMP in html


def empty_market_chart_issues(html: str) -> list[str]:
    """FAIL when Moneyline|Spread|Totals tabs are present but a market is a stub."""
    html = html or ""
    if EMPTY_MARKET_STUB not in html:
        return []
    if not has_market_tabs(html):
        return []
    issues: list[str] = []
    if not has_spread_chart(html):
        issues.append("Spread tab has no Prediction Lab / XSharp chart")
    if not has_totals_chart(html):
        issues.append("Totals tab has no Prediction Lab / XSharp chart")
    return issues


def missing_signed_off_charts(
    html: str,
    *,
    require_pl_vs_books: bool = True,
    require_market_tabs: bool = True,
    require_totals: bool = False,
) -> list[str]:
    html = html or ""
    missing: list[str] = []
    if ML_CHART not in html:
        missing.append(ML_CHART)
    elif not re.search(r"unanimous|all but|Strong consensus", html, flags=re.I):
        missing.append("Consensus dissent rows (N/N unanimous / all but)")
    if "among the 4 live models" in html:
        for label in (
            "Unanimous",
            "Strong consensus",
            "Split / no consensus",
            "Strong disagreement",
        ):
            if label not in html:
                missing.append(f"4-model consensus meaning: {label}")
    elif "cons-bar" not in html:
        missing.append("Consensus color bars")
    if require_pl_vs_books:
        if PL_VS_BOOKS not in html:
            missing.append("PL vs Market")
        else:
            for row in PL_VS_ROWS:
                if row not in html:
                    missing.append(f"PL vs Market row: {row}")
            if "cons-bar" not in html:
                missing.append("PL vs Market color bars")
    if require_market_tabs and not has_market_tabs(html):
        missing.append("Moneyline | Spread | Totals market tabs")
    if require_totals and not has_totals_chart(html):
        missing.append(OU_CHART_DOT)
    return missing


def has_two_cards_per_row(html: str) -> bool:
    """Desktop pick/results cards sit 2 across, not full-bleed 3-up."""
    html = html or ""
    compact = re.sub(r"\s+", "", html)
    if re.search(
        r"(?:games-grid|results-grid)[^{]{0,220}\{[^}]{0,500}"
        r"grid-template-columns:repeat\(2",
        compact,
        flags=re.I,
    ):
        return True
    if 'id="pl-two-card-row"' in html:
        return True
    return bool(
        re.search(
            r"(?:games-grid|results-grid)[^{;]{0,80}repeat\(\s*2",
            html,
            flags=re.I,
        )
    )


def has_three_cards_per_row(html: str) -> bool:
    """Back-compat alias — product is 2 per row now."""
    return has_two_cards_per_row(html)


def _plain_cell(raw: str) -> str:
    plain = re.sub(r"<[^>]+>", "", raw or "")
    plain = re.sub(r"&mdash;|&ndash;|&nbsp;", " ", plain, flags=re.I)
    plain = re.sub(r"[—–]", " ", plain)
    return re.sub(r"\s+", " ", plain).strip()


def _books_cell_present(raw: str) -> bool:
    cell = _plain_cell(raw)
    if cell.upper() == "PK":
        return True
    return bool(re.search(r"\d", cell))


def soccer_spread_books_missing(html: str) -> int:
    """Spread Books empty while the same card has other book numbers.

    PK (pick'em) counts as present. A dash is only a gap when Moneyline or
    Total on that card already has a book line.
    """
    html = html or ""
    tables = re.findall(
        r'(?is)<table[^>]*class="[^"]*odds-pricing-table[^"]*"[\s\S]*?</table>',
        html,
    )
    missing = 0
    for table in tables:
        spread = re.search(
            r'(?is)<td[^>]*class="[^"]*market-k[^"]*"[^>]*>\s*Spread\s*</td>'
            r'\s*<td[^>]*class="[^"]*val-books[^"]*"[^>]*>([\s\S]*?)</td>',
            table,
        )
        if not spread:
            continue
        if _books_cell_present(spread.group(1)):
            continue
        ml = re.search(
            r'(?is)<td[^>]*class="[^"]*market-k[^"]*"[^>]*>\s*Moneyline\s*</td>'
            r'\s*<td[^>]*class="[^"]*val-books[^"]*"[^>]*>([\s\S]*?)</td>',
            table,
        )
        # Totals-only books (OU posted, no AH) are not a missing-spread bug.
        if ml and _books_cell_present(ml.group(1)):
            missing += 1
    return missing


_COINFLIP = frozenset({"50", "50.0", "50.00"})
_DASH = frozenset({"", "—", "–", "-", "&mdash;", "&ndash;", "n/a", "na"})


def _is_fifty(raw: str) -> bool:
    text = (raw or "").strip().replace("%", "")
    try:
        return abs(float(text) - 50.0) < 0.05
    except ValueError:
        return text in _COINFLIP


def _is_dash(raw: str) -> bool:
    text = re.sub(r"<[^>]+>", "", raw or "")
    text = re.sub(r"&(?:mdash|ndash|nbsp);", "", text, flags=re.I)
    return re.sub(r"\s+", "", text).strip().lower() in _DASH


def picks_placeholder_issues(html: str) -> list[str]:
    """Coin-flip face %, Pick Confidence stuck at 50%, blank Books ML."""
    html = re.sub(r"<script\b[^>]*>[\s\S]*?</script>", "", html or "", flags=re.I)
    issues: list[str] = []
    face = [
        m.strip()
        for m in re.findall(r'class="win-pct[^"]*">\s*([^<]+)', html)
        if m.strip()
    ]
    if len(face) >= 6:
        n50 = sum(1 for v in face if _is_fifty(v))
        if n50 / len(face) >= 0.9:
            issues.append(
                f"coin-flip slate: {n50}/{len(face)} face win% are 50.0 "
                "(placeholder / no model)"
            )
    pairs = re.findall(
        r'class="pc-name">([^<]+)</div>\s*<div class="pc-val">([^<]+)',
        html,
    )
    by_model: dict[str, list[str]] = {}
    for name, val in pairs:
        name = re.sub(r"[^A-Za-z0-9 ]+", "", name).strip()
        if name:
            by_model.setdefault(name, []).append(val.strip())
    # College basketball opening weeks: Edge is a real 50% with no rating history.
    college = re.search(
        r"<link[^>]*canonical[^>]*ncaa[bw]-picks|<link[^>]*ncaa[bw]-picks[^>]*canonical",
        html,
    )
    stuck_models = ("XSharp", "Market Consensus") if college else ("Edge", "XSharp", "Market Consensus")
    for model in stuck_models:
        vals = by_model.get(model) or []
        if len(vals) < 8:
            continue
        n50 = sum(1 for v in vals if _is_fifty(v))
        if n50 / len(vals) >= 0.8:
            issues.append(f"{model} Pick Confidence stuck at 50% ({n50}/{len(vals)})")
    books = re.findall(
        r'class="ml-src books">[\s\S]{0,160}?class="ml-num[^"]*">\s*([^<]+)',
        html,
        flags=re.I,
    )
    if len(books) >= 6:
        blank = sum(
            1 for v in books
            if (_is_dash(v) or "—" in v) and "n/a" not in (v or "").lower()
            and re.sub(r"\s+", "", v or "").lower() not in {"n/a", "na"}
        )
        if blank / len(books) >= 0.9:
            issues.append(f"Books ML blank on {blank}/{len(books)} face lines (—)")
    return issues


_CLOCK_STUBS = frozenset(
    {"upcoming", "tbd", "tba", "time tba", "time tbd", "—", "–", "-", ""}
)
_CLOCK_STATUS_OK = frozenset(
    {"final", "live", "in progress", "delayed", "postponed", "suspended", "cancelled", "canceled"}
)


def picks_clock_issues(html: str) -> list[str]:
    """FAIL when card kickoff is Upcoming / TBD instead of a clock.

    Finished / in-progress status labels (FINAL, LIVE, …) are not kickoff stubs.
    """
    html = re.sub(r"<script\b[^>]*>[\s\S]*?</script>", "", html or "", flags=re.I)
    times = [t.strip() for t in re.findall(r'class="game-time">([^<]+)', html)]
    if len(times) < 2:
        times = [t.strip() for t in re.findall(r'data-time="([^"]*)"', html)]
    if len(times) < 2:
        return []

    def _stub(t: str) -> bool:
        low = re.sub(r"\s+", " ", t).strip().lower()
        if low in _CLOCK_STATUS_OK or low.startswith("final") or low.startswith("live"):
            return False
        if low in _CLOCK_STUBS:
            return True
        if low == "upcoming":
            return True
        return not bool(re.search(r"\d", t))

    open_times = [
        t
        for t in times
        if re.sub(r"\s+", " ", t).strip().lower() not in _CLOCK_STATUS_OK
        and not re.sub(r"\s+", " ", t).strip().lower().startswith(("final", "live"))
    ]
    check = open_times if open_times else times
    stub = sum(1 for t in check if _stub(t))
    if stub == 0:
        return []
    if stub == len(check):
        return [f"Kickoff time stuck on Upcoming / no clock ({stub}/{len(check)})"]
    return [f"Kickoff time missing on {stub}/{len(check)} cards"]

def _logo_src_missing(src: str) -> bool:
    s = (src or "").strip()
    if not s or s in {"#", "/", "about:blank"}:
        return True
    low = s.lower()
    if "placeholder" in low or "missing" in low:
        return True
    if re.search(r"/500/?(?:\.png)?$", low):
        return True
    return False


def picks_logo_issues(html: str) -> list[str]:
    """FAIL when a face is missing a team logo (empty src or site fallback)."""
    html = re.sub(r"<script\b[^>]*>[\s\S]*?</script>", "", html or "", flags=re.I)
    slots = re.findall(
        r'<div class="team-slot[^"]*">([\s\S]*?)<div class="(?:model-tag|win-pct)',
        html,
        flags=re.I,
    )
    if len(slots) < 4:
        logos = re.findall(r'<img class="team-logo"[^>]*>', html, flags=re.I)
        if len(logos) < 4:
            return []
        missing = 0
        for tag in logos:
            src_m = re.search(r'src="([^"]*)"', tag)
            if _logo_src_missing(src_m.group(1) if src_m else ""):
                missing += 1
        if missing:
            return [f"Team logo missing on {missing}/{len(logos)} faces"]
        return []
    missing_names: list[str] = []
    for sl in slots:
        name_m = re.search(r'class="team-name">([^<]+)', sl)
        src_m = re.search(r'<img class="team-logo"[^>]*src="([^"]*)"', sl, flags=re.I)
        name = (name_m.group(1) if name_m else "").strip()
        src = src_m.group(1) if src_m else ""
        if _logo_src_missing(src):
            missing_names.append(name or "?")
    if not missing_names:
        return []
    uniq = list(dict.fromkeys(missing_names))
    who = ", ".join(uniq[:8])
    return [
        f"Team logo missing on {len(missing_names)}/{len(slots)} faces ({who})"
    ]


def h2h_gap_issues(html: str) -> list[str]:
    """H2H Last 10 present on some cards but — on others (or all —).

    Face dashes count even when ``data-h2h-reason`` is set. ``First meeting``
    is a real label, not a missing value.
    """
    html = html or ""
    parts = re.split(r"(?=<div\b[^>]*\bdata-pick-card\b)", html or "", flags=re.I)
    vals: list[str] = []
    for part in parts[1:] if len(parts) > 1 else [html]:
        found = re.findall(
            r"H2H Last 10</span>\s*<span class=\"sf-val\">([\s\S]*?)</span>",
            part,
            flags=re.I,
        )
        if not found:
            found = re.findall(
                r'class="line-chip-label">\s*H2H Last 10\s*</div>\s*'
                r'<div class="line-chip-val">([\s\S]*?)</div>',
                part,
                flags=re.I,
            )
        vals.extend(found)
        if not found:
            data = re.search(r'data-h2h="([^"]*)"', part, flags=re.I)
            if data:
                vals.append(data.group(1))
    if len(vals) < 3:
        return []

    def _blank(v: str) -> bool:
        if re.search(r"first meeting", v or "", flags=re.I):
            return False
        return _is_dash(v)

    blank = sum(1 for v in vals if _blank(v))
    if blank == 0:
        return []
    if blank == len(vals):
        return [f"H2H Last 10 missing on {blank}/{len(vals)} cards (all —)"]
    return [f"H2H Last 10 missing on {blank}/{len(vals)} cards"]


_SIX_MODEL_SPORTS = frozenset({"MLB", "NFL", "NHL", "NCAAF", "CFL"})
_TEAM_SPORTS_SHARED_UI = frozenset({
    "MLB", "NHL", "NBA", "NCAAB", "NCAAW", "NFL", "NCAAF", "WNBA", "CFL",
})
_IN_SEASON_FOOTBALL = frozenset({"NFL", "NCAAF", "CFL"})
_OFFSEASON_TEAM = frozenset({"NBA", "NCAAB", "NCAAW"})
_WEEKLY_FRANKENSTEIN = (
    "NFL - Week by Week",
    "Week by Week Results",
    'class="week-section"',
    "class='week-section'",
)
_CHART_CARD_BOARD = (
    "Last Night's NFL Results",
    "Last Night's NCAA Football Results",
    "Last Night's CFL Results",
    "Last 7 Days NFL Results",
    "Season Performance",
    "Moneyline Accuracy by Model",
    "Overall Model Performance",
)


def six_model_chart_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when a 6-model sport's consensus is not the MLB 6/6 dissent table.

    Required shape (MLB Consensus Based Betting Records):
    6 live models, 6/6 unanimous + all-but rows, Agreement / Last night /
    Past 7 / Past 30, color bars, Moneyline | Spread | Totals tabs.
    """
    sport_u = (sport or "").strip().upper()
    if sport_u not in _SIX_MODEL_SPORTS:
        return []
    html = html or ""
    if "Consensus Based Betting Records" not in html:
        return []
    issues: list[str] = []
    if re.search(
        r"among the [45] live models|[45] live models",
        html,
        flags=re.I,
    ):
        issues.append(f"{sport_u} consensus is not 6-model (must be 6/6 like MLB)")
    if "4 live models" in html or "among the 4 live" in html:
        issues.append(f"{sport_u} consensus is 4-model (must be 6/6 like MLB)")
    if re.search(r"\b4/4\b", html):
        issues.append(f"{sport_u} consensus rows are 4/4 (must be 6/6 like MLB)")
    if re.search(r"\b5/5\b", html) and not re.search(r"\b6/6\b", html):
        issues.append(f"{sport_u} consensus rows are 5/5 (must be 6/6 like MLB)")
    if "2/4 Split / no consensus" in html or "1/4 Strong disagreement" in html:
        issues.append(f"{sport_u} chart has WNBA 2/4 / 1/4 rows")
    if not re.search(r"6/6\s+unanimous", html, flags=re.I):
        issues.append(f"{sport_u} consensus missing 6/6 unanimous row")
    if not re.search(r"all but", html, flags=re.I):
        issues.append(f"{sport_u} consensus missing all-but dissent rows")
    buckets = re.findall(r'class="bucket">([^<]+)', html)
    cons_rows = [
        b
        for b in buckets
        if re.search(r"\d+\s*/\s*\d+|unanimous|all but", b, flags=re.I)
    ]
    if len(cons_rows) < 2:
        issues.append(
            f"{sport_u} consensus has {len(cons_rows)} agreement row(s) "
            "(MLB lists 6/6 + all-but rows)"
        )
    if "cons-bar" not in html:
        issues.append(f"{sport_u} consensus missing color bars")
    if not re.search(r"Agreement", html, flags=re.I):
        issues.append(f"{sport_u} consensus missing Agreement column")
    if not re.search(r"Last night", html, flags=re.I):
        issues.append(f"{sport_u} consensus missing Last night column")
    if not re.search(r"Past 7 days", html, flags=re.I):
        issues.append(f"{sport_u} consensus missing Past 7 days column")
    if not re.search(r"Past 30 days", html, flags=re.I):
        issues.append(f"{sport_u} consensus missing Past 30 days column")
    if not has_market_tabs(html):
        issues.append(f"{sport_u} consensus missing Moneyline | Spread | Totals tabs")
    return issues


def react_shell(html: str) -> bool:
    """The predictions page is the React app. Its cards are not in this HTML."""
    text = html or ""
    return 'id="root"' in text and "data-pick-card" not in text


def team_picks_template_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when a team-sport picks page leaves the shared pick-card template."""
    if react_shell(html):
        return []
    sport_u = (sport or "").strip().upper()
    if sport_u not in _TEAM_SPORTS_SHARED_UI:
        return []
    html = html or ""
    if sport_u in _OFFSEASON_TEAM and "data-pick-card" not in html:
        return []
    issues: list[str] = []
    if "data-pick-card" not in html and "pick-conf-grid" not in html:
        issues.append(
            f"{sport_u} picks is missing the shared pick-conf-grid cards"
        )
        return issues
    if "pick-conf-grid" not in html and "pc-name" not in html:
        issues.append(f"{sport_u} picks cards are not the shared model grid")
    return issues


def team_results_template_issues(
    html: str, sport: str = "", today: date | None = None
) -> list[str]:
    """FAIL when a team-sport results page is not the shared daily template.

    Catches the empty NFL page (Last Night + one Thursday card) that the
    weekly pipeline produced while August/Week-1 games sat in the DB.
    """
    sport_u = (sport or "").strip().upper()
    if sport_u not in _TEAM_SPORTS_SHARED_UI:
        return []
    html = html or ""
    if len(html) < 400 and "daily-tally" not in html and "Last Night" not in html:
        return [f"{sport_u} results did not load the shared daily template"]
    if sport_u in _OFFSEASON_TEAM and "game-card" not in html and "data-pick-card" not in html:
        return []
    issues: list[str] = []
    for marker in _WEEKLY_FRANKENSTEIN:
        if marker in html:
            issues.append(
                f"{sport_u} results uses a sport-specific weekly board "
                "(must use the shared daily results template)"
            )
            break
    if "daily-tally" not in html and "Last Night" not in html:
        issues.append(f"{sport_u} results missing the shared Last Night tally")
    if "Season Performance" not in html:
        issues.append(f"{sport_u} results missing shared Season Performance")
    n_cards = html.count("game-card") + html.count('data-pick-card')
    n_dates = len(set(re.findall(r'id="date-(\d{4}-\d{2}-\d{2})"', html)))
    if n_cards < 1:
        issues.append(f"{sport_u} results has no shared game cards")
    if "date-nav" not in html and n_dates < 1:
        issues.append(f"{sport_u} results missing the shared date nav")
    if "Consensus Based Betting Records" not in html:
        issues.append(
            f"{sport_u} results missing shared Consensus Based Betting Records"
        )
    today = today or date.today()
    if sport_u in _IN_SEASON_FOOTBALL and today.month in (8, 9, 10, 11, 12):
        if n_dates <= 1 or n_cards < 3:
            issues.append(
                f"{sport_u} results only has {n_dates} date(s) and {n_cards} "
                "game card(s) — team-sports results must show the shared "
                "multi-day slate, not last night only"
            )
    return issues


def team_chart_template_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when a team-sport chart view is still the card board."""
    sport_u = (sport or "").strip().upper()
    if sport_u not in _TEAM_SPORTS_SHARED_UI:
        return []
    html = html or ""
    if not html:
        return [f"{sport_u} chart view did not load"]
    issues: list[str] = []
    if "Consensus Based Betting Records" not in html:
        issues.append(f"{sport_u} chart view missing Consensus Based Betting Records")
    board = (
        "Season Performance",
        "Moneyline Accuracy by Model",
        "Overall Model Performance",
        f"Last Night's {sport_u} Results",
        "Last Night's NCAA Football Results" if sport_u == "NCAAF" else "",
        f"Last 7 Days {sport_u} Results",
    )
    for marker in board:
        if marker and marker in html:
            issues.append(
                f"{sport_u} chart view still shows {marker} "
                "(must be the shared consensus table)"
            )
    if sport_u in _SIX_MODEL_SPORTS:
        issues.extend(six_model_chart_issues(html, sport_u))
    issues.extend(team_chart_leftover_board_issues(html, sport_u))
    issues.extend(team_chart_window_tally_issues(html, sport_u))
    return issues


_SIX_MODEL_TALLY = (
    "Grinder2",
    "Takedown",
    "Edge",
    "XSharp",
    "Market Consensus",
    "Efficiency",
)
_FOUR_MODEL_TALLY = ("Edge", "XSharp", "Market Consensus", "Efficiency")
_CHART_LEFTOVER = (
    "ncaafTopDates",
    "ncaaf-top-dates",
    "Model Performance (Flat Unit Tracking)",
    "Moneyline Accuracy by Model",
)


def _tally_models_for_sport(sport: str) -> tuple[str, ...]:
    sport_u = (sport or "").strip().upper()
    if sport_u in ("WNBA", "NBA"):
        return _FOUR_MODEL_TALLY
    return _SIX_MODEL_TALLY


def _section_between(html: str, start: str, end: str) -> str:
    i = html.find(start)
    if i < 0:
        return ""
    j = html.find(end, i + len(start)) if end else -1
    return html[i:j] if j > i else html[i : i + 4000]


def team_results_tally_model_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when Last Night / Last 7 / Season Accuracy hide a required model.

    NFL-only nfl_missing_efficiency_issues missed NCAAF because Efficiency
    was deleted from the board instead of shown as a dash.
    """
    sport_u = (sport or "").strip().upper()
    if sport_u not in _TEAM_SPORTS_SHARED_UI:
        return []
    html = html or ""
    if "Last Night" not in html and "Moneyline Accuracy by Model" not in html:
        return []
    if re.search(r"data-ssr-chart\s*=\s*[\"']1[\"']", html) or (
        f"{sport_u.lower()}-results-chart" in html
        and "Last Night's" not in html
        and "Moneyline Accuracy by Model" not in html
    ):
        return []
    required = _tally_models_for_sport(sport_u)
    issues: list[str] = []
    sections = (
        ("Last Night", "Last Night", "Last 7 Days"),
        ("Last 7 Days", "Last 7 Days", "Season Performance"),
        (
            "Moneyline Accuracy by Model",
            "Moneyline Accuracy by Model",
            'class="date-nav"',
        ),
    )
    for label, start, end in sections:
        chunk = _section_between(html, start, end)
        if not chunk:
            if label == "Last Night" and "Last Night" not in html:
                issues.append(f"{sport_u} results missing Last Night tally")
            elif label == "Last 7 Days" and "Last 7 Days" not in html:
                issues.append(f"{sport_u} results missing Last 7 Days tally")
            elif (
                label == "Moneyline Accuracy by Model"
                and "Moneyline Accuracy by Model" not in html
            ):
                issues.append(
                    f"{sport_u} results missing Moneyline Accuracy by Model"
                )
            continue
        missing = [name for name in required if name not in chunk]
        if missing:
            issues.append(
                f"{sport_u} {label} is missing {', '.join(missing)} "
                "(team-sports results must show every live model)"
            )
    return issues


def results_card_parameter_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when results game-cards drop Odds & Lines, models, or Efficiency."""
    sport_u = (sport or "").strip().upper()
    if sport_u not in _TEAM_SPORTS_SHARED_UI:
        return []
    html = html or ""
    parts = re.split(
        r'(?=<div\b[^>]*class="[^"]*\bgame-card\b)',
        html,
        flags=re.I,
    )
    cards = [p for p in parts[1:] if "pick-conf-grid" in p or "pc-name" in p]
    if len(cards) < 2:
        return []
    required = _tally_models_for_sport(sport_u)
    missing_model = 0
    blank_eff = 0
    missing_odds = 0
    missing_h2h = 0
    for card in cards:
        names = [
            re.sub(r"<[^>]+>", "", n).strip()
            for n in re.findall(
                r'class="pc-name">\s*([\s\S]*?)</div>', card, flags=re.I
            )
        ]
        vals = [
            re.sub(r"<[^>]+>", "", v).strip()
            for v in re.findall(
                r'class="pc-val"[^>]*>\s*([\s\S]*?)</div>', card, flags=re.I
            )
        ]
        have = {n.lower() for n in names}
        if any(model.lower() not in have for model in required):
            missing_model += 1
        for name, val_html in zip(names, vals):
            if name.lower() != "efficiency":
                continue
            val = val_html.lower().replace("&mdash;", "—").replace("&ndash;", "–")
            if val in {"", "n/a", "na", "—", "–", "-"}:
                titled = re.search(
                    rf'class="pc-val"[^>]*title="[^"]*is not available[^"]*"[^>]*>\s*{re.escape(val_html)}\s*</div>',
                    card,
                    flags=re.I,
                )
                if not titled:
                    blank_eff += 1
        if "Odds" not in card and "odds-pricing" not in card:
            missing_odds += 1
        if "H2H Last 10" not in card:
            missing_h2h += 1
    issues: list[str] = []
    label = sport_u or "results"
    if missing_model:
        issues.append(
            f"{label}: {missing_model}/{len(cards)} results cards are missing a "
            "model box (Grinder2 / Takedown / Edge / XSharp / Market Consensus / "
            "Efficiency)"
        )
    if blank_eff:
        issues.append(
            f"{label}: {blank_eff}/{len(cards)} results cards show Efficiency "
            "as N/A or blank"
        )
    if missing_odds:
        issues.append(
            f"{label}: {missing_odds}/{len(cards)} results cards are missing "
            "Odds & Lines"
        )
    if missing_h2h:
        issues.append(
            f"{label}: {missing_h2h}/{len(cards)} results cards are missing "
            "H2H Last 10"
        )
    return issues


def team_chart_leftover_board_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when ?view=chart still has cards-page leftovers (date strip, ROI)."""
    sport_u = (sport or "").strip().upper()
    if sport_u not in _TEAM_SPORTS_SHARED_UI:
        return []
    html = html or ""
    if not html:
        return [f"{sport_u} chart view did not load"]
    issues: list[str] = []
    for marker in _CHART_LEFTOVER:
        if marker in html:
            issues.append(
                f"{sport_u} chart view still shows leftover cards chrome "
                f"({marker}) — Chart must be the shared consensus table"
            )
    visible = re.sub(r"<style\b[^>]*>[\s\S]*?</style>", " ", html, flags=re.I)
    visible = re.sub(r"<script\b[^>]*>[\s\S]*?</script>", " ", visible, flags=re.I)
    n_cards = visible.count("game-card") + visible.count("data-pick-card")
    if n_cards >= 3:
        issues.append(
            f"{sport_u} chart view still has {n_cards} game cards "
            "(Chart must not be a stripped cards page)"
        )
    return issues


def team_chart_window_tally_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when team-sport chart lacks Last Night / Last 7 / Season model cards."""
    sport_u = (sport or "").strip().upper()
    if sport_u not in _TEAM_SPORTS_SHARED_UI:
        return []
    html = html or ""
    if not html:
        return [f"{sport_u} chart view did not load"]
    issues: list[str] = []
    if not re.search(r"Last Night", html, flags=re.I):
        issues.append(f"{sport_u} chart missing Last Night tally")
    if not re.search(r"Last 7|Past 7", html, flags=re.I):
        issues.append(f"{sport_u} chart missing Last 7 tally")
    if not re.search(r">\s*Season\s*<", html, flags=re.I) and "Season " not in html:
        issues.append(f"{sport_u} chart missing Season tally")
    n_cards = html.count("tally-card") + html.count("daily-tally-card")
    need = 4 if sport_u in ("WNBA", "NBA") else 6
    if n_cards < need:
        issues.append(
            f"{sport_u} chart Last Night / Last 7 / Season have {n_cards} "
            f"model card(s) — shared chart shows the {need}-model rows"
        )
    return issues


def team_chart_same_as_cards_issues(
    cards_html: str, chart_html: str, sport: str = ""
) -> list[str]:
    """FAIL when Cards and Chart are the same board."""
    sport_u = (sport or "").strip().upper()
    cards_html = cards_html or ""
    chart_html = chart_html or ""
    if not cards_html or not chart_html:
        return [f"{sport_u} cards or chart view did not load"]
    if cards_html == chart_html:
        return [f"{sport_u} results chart view looks the same as cards"]
    leftovers = team_chart_leftover_board_issues(chart_html, sport_u)
    if leftovers:
        return leftovers
    return []


_ML_TALLY_MODELS = (
    "Grinder2",
    "Takedown",
    "Edge",
    "XSharp",
    "Market Consensus",
    "Efficiency",
)
_ML_TALLY_REQUIRED = ("Grinder2", "Takedown", "Efficiency")
_ML_TALLY_SIBLINGS = ("Edge", "XSharp", "Market Consensus")
_DASH_REC = frozenset({"", "—", "–", "-", "n/a", "na", "&mdash;", "&ndash;"})


def _plain_results_text(html: str) -> str:
    """HTML or copied results text → line-oriented plain text."""
    text = re.sub(r"<script\b[^>]*>[\s\S]*?</script>", "\n", html or "", flags=re.I)
    text = re.sub(r"<style\b[^>]*>[\s\S]*?</style>", "\n", text, flags=re.I)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</(?:div|tr|p|h[1-6]|li|section)>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = (
        text.replace("&mdash;", "—")
        .replace("&ndash;", "–")
        .replace("&nbsp;", " ")
        .replace("⭐", " ")
        .replace("🎯", " ")
        .replace("📊", " ")
        .replace("🤖", " ")
        .replace("🏆", " ")
        .replace("⚡", " ")
        .replace("📈", " ")
        .replace("🎲", " ")
        .replace("💰", " ")
    )
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    return text


def _is_blank_tally_val(raw: str) -> bool:
    text = re.sub(r"\s+", "", raw or "").strip().lower()
    return text in _DASH_REC


def _is_zero_rec(raw: str) -> bool:
    return bool(re.fullmatch(r"0-0(?:-0)?", (raw or "").strip()))


def _has_wl_rec(raw: str) -> bool:
    return bool(re.search(r"\b\d+-\d+(?:-\d+)?\b", raw or "")) and not _is_zero_rec(raw)


def _tally_sections(text: str) -> list[tuple[str, str]]:
    """Last Night / Last 7 / season moneyline-accuracy blocks."""
    starts = [
        m
        for m in re.finditer(
            r"Last Night's \w[\w /]* Results|Last 7 Days \w[\w /]* Results|"
            r"Moneyline Accuracy by Model|Season Performance",
            text,
            flags=re.I,
        )
    ]
    out: list[tuple[str, str]] = []
    for i, m in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
        label = re.sub(r"\s+", " ", m.group(0)).strip()
        # Season Performance also contains Edge/Spread/O/U hero rows — only the
        # per-model moneyline list is a blank-G2/TD/Eff fail.
        chunk = text[m.start() : end]
        if re.search(r"Season Performance", label, flags=re.I):
            acc = re.search(r"Moneyline Accuracy by Model", chunk, flags=re.I)
            if acc:
                chunk = chunk[acc.start() :]
                label = "Moneyline Accuracy by Model"
            else:
                continue
        if re.search(r"Moneyline Accuracy by Model", label, flags=re.I):
            stop = re.search(
                r"Consensus Based Betting Records|PL vs Market|"
                r"Moneyline Spread Totals|📅|date-nav",
                chunk[40:],
                flags=re.I,
            )
            if stop:
                chunk = chunk[: stop.start() + 40]
        out.append((label, chunk))
    return out


def _models_in_tally_chunk(chunk: str) -> dict[str, tuple[str, str]]:
    found: dict[str, tuple[str, str]] = {}
    names = "|".join(re.escape(n) for n in _ML_TALLY_MODELS)
    for m in re.finditer(
        rf"\b({names})\b\s+([^\n]+)\s+([^\n]+)",
        chunk,
    ):
        name, a, b = m.group(1), m.group(2).strip(), m.group(3).strip()
        if name not in found:
            found[name] = (a, b)
    return found


def blank_moneyline_model_issues(html: str) -> list[str]:
    """FAIL when G2 / Takedown / Efficiency are — on a slate that graded other ML models.

    Catches the Aug 29 NFL last-night / last-7 / season accuracy board where
    Edge / XSharp / Market Consensus have W-L but Grinder2, Takedown, and
    Efficiency are dashes.
    """
    text = _plain_results_text(html)
    # NBA / WNBA / hoops list leftover G2/TD rows — only 6-model football/hockey
    # slates must have those moneyline models filled.
    if not re.search(
        r"(?:Last Night's|Last 7 Days) (?:NFL|NHL|CFL|NCAA Football) Results",
        text,
        flags=re.I,
    ):
        return []
    issues: list[str] = []
    for label, chunk in _tally_sections(text):
        if not re.search(r"Last Night|Last 7 Days", label, flags=re.I):
            continue
        models = _models_in_tally_chunk(chunk)
        # Footer "Premium Edge — $4.99/wk" is not a moneyline board.
        sibling_hit = any(
            _has_wl_rec(models[n][0]) or _has_wl_rec(models[n][1])
            for n in _ML_TALLY_SIBLINGS
            if n in models
        )
        if not sibling_hit:
            continue
        required = _ML_TALLY_REQUIRED
        if re.search(r"NCAA Football", label, flags=re.I):
            # NCAAF still hides a blank Efficiency tile when no PL spread
            # is stored. Missing G2/TD is the miss; do not fail Efficiency.
            required = ("Grinder2", "Takedown")
        missing = [n for n in required if n not in models]
        blank = [
            n
            for n in required
            if n in models
            and _is_blank_tally_val(models[n][0])
            and _is_blank_tally_val(models[n][1])
        ]
        bad = missing + blank
        if bad:
            issues.append(
                f"{label}: {', '.join(bad)} are missing or — while other "
                "moneyline models have a record"
            )
    return issues


def _last_night_dates(text: str) -> list[str]:
    dates = re.findall(
        r"Last Night's [^—\n]{0,40}—\s*(\d{4}-\d{2}-\d{2})",
        text,
        flags=re.I,
    )
    dates += re.findall(r"Last night \((\d{4}-\d{2}-\d{2})\)", text, flags=re.I)
    return dates


def last_night_window_mismatch_issues(html: str) -> list[str]:
    """FAIL when Last Night is Super Bowl on one chart and Aug 29 on another."""
    dates = list(dict.fromkeys(_last_night_dates(_plain_results_text(html))))
    if len(dates) < 2:
        return []
    return [f"Last night windows disagree ({', '.join(dates)})"]


def _last_night_game_count(text: str) -> int:
    nums = [
        int(n)
        for n in re.findall(
            r"Last Night's [^—\n]{0,40}—\s*\d{4}-\d{2}-\d{2}\s*\((\d+)\s*games?\)",
            text,
            flags=re.I,
        )
    ]
    return max(nums) if nums else 0


def _first_col_records(block: str, row_pat: str) -> list[str]:
    recs: list[str] = []
    wl = re.compile(r"\b(\d{1,3}-\d{1,3}(?:-\d{1,3})?)\b")
    for m in re.finditer(row_pat, block, flags=re.I | re.M):
        tail = block[m.end() : m.end() + 180]
        found = wl.search(tail)
        if found:
            recs.append(found.group(1))
    return recs


def consensus_empty_vs_tally_issues(html: str) -> list[str]:
    """FAIL when last-night consensus is all 0-0 but the daily tally graded games."""
    text = _plain_results_text(html)
    if ML_CHART not in text:
        return []
    games = _last_night_game_count(text)
    if games < 1:
        return []
    start = text.find(ML_CHART)
    end = text.find(PL_VS_BOOKS, start + 1)
    block = text[start : end if end > start else start + 4000]
    recs = _first_col_records(
        block, r"(?m)^(?:\d+/\d+\s+unanimous|\d+/\d+\s+[—-]\s+all but)"
    )
    if len(recs) < 2:
        return []
    if all(_is_zero_rec(r) for r in recs):
        return [
            f"Consensus last night is all 0-0 while Last Night tally has {games} games"
        ]
    return []


def pl_vs_books_empty_vs_tally_issues(html: str) -> list[str]:
    """FAIL when PL vs Market last night is 0-0 but the daily tally graded games."""
    text = _plain_results_text(html)
    if PL_VS_BOOKS not in text:
        return []
    games = _last_night_game_count(text)
    if games < 1:
        return []
    start = text.find(PL_VS_BOOKS)
    block = text[start : start + 2500]
    recs = _first_col_records(
        block,
        r"(?m)^(Market favorite|PL favorite|PL vs Market disagree|PL and Market agree)",
    )
    if len(recs) < 2:
        return []
    if all(_is_zero_rec(r) for r in recs):
        return [
            f"PL vs Market last night is all 0-0 while Last Night tally has {games} games"
        ]
    # row order: Market favorite, PL favorite, disagree, agree
    if len(recs) >= 2 and _is_zero_rec(recs[0]) and not _is_zero_rec(recs[1]):
        return [
            "Market favorite last night is 0-0 while PL favorite has a graded record"
        ]
    return []


_SIX_CONSENSUS_MODELS = (
    "Grinder2",
    "Takedown",
    "Edge",
    "XSharp",
    "Market Consensus",
    "Efficiency",
)


def _norm_cons_label(label: str) -> str:
    text = html_lib.unescape(label or "")
    text = re.sub(r"[–—]", "-", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def _wl_parts(text: str) -> tuple[int, int, int] | None:
    m = re.search(r"\b(\d{1,3})-(\d{1,3})(?:-(\d{1,3}))?\b", text or "")
    if not m:
        return None
    wins, losses = int(m.group(1)), int(m.group(2))
    pushes = int(m.group(3) or 0)
    return wins, losses, wins + losses + pushes


def _last_night_consensus_date(html: str) -> str:
    m = re.search(r"Last night \((\d{4}-\d{2}-\d{2})\)", html or "", flags=re.I)
    if m:
        return m.group(1)
    m = re.search(
        r"Last Night(?:'s)?[^<—\-]{0,40}[—\-]\s*(\d{4}-\d{2}-\d{2})",
        html or "",
        flags=re.I,
    )
    return m.group(1) if m else ""


def _six_model_games_from_cards(html: str, sport: str = "") -> list[dict]:
    """One row per results card: date, dissent bucket, W/L."""
    html = html or ""
    games: list[dict] = []
    chunks = re.split(r'<div id="date-(\d{4}-\d{2}-\d{2})"', html)
    it = iter(chunks[1:])
    for dk in it:
        content = next(it, "")
        parts = re.split(r'(<div class="game-card\b[^"]*"[^>]*>)', content, flags=re.I)
        idx = 1
        while idx < len(parts):
            open_tag = parts[idx]
            body = parts[idx + 1] if idx + 1 < len(parts) else ""
            idx += 2
            gid_m = re.search(r'data-game-id="([^"]+)"', open_tag or "")
            game_id = gid_m.group(1) if gid_m else ""
            team_names = re.findall(r'class="team-name">([^<]+)</div>', body[:8000])
            away_name = team_names[0].strip() if team_names else ""
            home_name = team_names[1].strip() if len(team_names) > 1 else ""
            boxes = re.findall(
                r'class="pc-name">([^<]+)</div>\s*'
                r'<div class="pc-val"[^>]*>([^<]+)</div>\s*'
                r'<div class="pc-side([^"]*)"[^>]*>([^<]+)</div>',
                body[:25000],
            )
            picks: dict[str, tuple[str, bool | None]] = {}
            for name, _pct, side_cls, side in boxes:
                name = re.sub(r"[^A-Za-z0-9 ]+", "", name).strip()
                if name not in _SIX_CONSENSUS_MODELS:
                    continue
                side_txt = re.sub(r"[✅❌]", "", side).strip()
                if not side_txt:
                    # MLB-style box: only a ✅/❌ mark; the pick side is the class.
                    cls_m = re.search(r"\b(home|away)\b", side_cls or "")
                    side_txt = cls_m.group(1).upper() if cls_m else ""
                if not side_txt or side_txt.upper() in ("N/A", "NA", "—", "-"):
                    continue
                ok = True if "✅" in side else False if "❌" in side else None
                picks[name] = (side_txt, ok)
            if len(picks) < 6:
                continue
            sides = [picks[n][0] for n in _SIX_CONSENSUS_MODELS if n in picks]
            counts: dict[str, int] = {}
            for side in sides:
                counts[side] = counts.get(side, 0) + 1
            maj_side, maj_n = max(counts.items(), key=lambda kv: kv[1])
            if list(counts.values()).count(maj_n) > 1:
                # Even split: no majority side. NFL prints one Split row
                # graded as a push; every other sport omits these.
                if (sport or "").strip().upper() in ("NFL", "CFL"):
                    games.append(
                        {"date": dk, "label": "3/6 Split / no consensus", "grade": "PUSH"}
                    )
                continue
            dissent = [
                n for n in _SIX_CONSENSUS_MODELS
                if n in picks and picks[n][0] != maj_side
            ]
            if maj_n >= 6:
                label = "6/6 unanimous"
            elif dissent:
                label = f"{maj_n}/6 — all but " + " and ".join(dissent)
            else:
                continue
            # Every sport grades the pregame majority side (the table's
            # "Moneyline on the pregame majority"), NFL included.
            grade_ok = next(
                (
                    picks[n][1]
                    for n in _SIX_CONSENSUS_MODELS
                    if picks.get(n, ("", None))[0] == maj_side
                ),
                None,
            )
            if grade_ok is True:
                grade = "WIN"
            elif grade_ok is False:
                grade = "LOSS"
            else:
                continue
            side_u = str(maj_side or "").strip().upper()
            if side_u == "HOME" or maj_side == home_name:
                bet_side = "home"
            elif side_u == "AWAY" or maj_side == away_name:
                bet_side = "away"
            else:
                bet_side = ""
            games.append({
                "date": dk,
                "label": label,
                "grade": grade,
                "game_id": game_id,
                "side": bet_side,
                "home": home_name,
                "away": away_name,
            })
    return games


def _displayed_consensus_last_night(html: str) -> dict[str, tuple[int, int, int]]:
    rows: dict[str, tuple[int, int, int]] = {}
    start = (html or "").find(ML_CHART)
    if start < 0:
        return rows
    end = (html or "").find(PL_VS_BOOKS, start + 1)
    block = html[start : end if end > start else start + 8000]
    for m in re.finditer(
        r'<td class="bucket">([^<]+)</td>\s*<td>([\s\S]*?)</td>',
        block,
        flags=re.I,
    ):
        parts = _wl_parts(re.sub(r"<[^>]+>", " ", m.group(2)))
        if not parts:
            continue
        rows[_norm_cons_label(m.group(1))] = parts
    return rows


def six_model_consensus_from_cards_issues(
    html: str,
    cards_html: str | None = None,
    sport: str = "",
) -> list[str]:
    """FAIL when Consensus last-night W-L does not match the 6 model picks on the cards."""
    html = html or ""
    if ML_CHART not in html or "6/6 unanimous" not in html:
        return []
    cards = cards_html or html
    games = _six_model_games_from_cards(cards, sport)
    ln_key = _last_night_consensus_date(html)
    if not games or not ln_key:
        return []
    # Last night is the games on that date. The week belongs in Past 7.
    ln_games = [g for g in games if g["date"] == ln_key]
    if len(ln_games) < 3:
        return []
    expected: dict[str, list[str]] = {}
    for g in ln_games:
        expected.setdefault(_norm_cons_label(g["label"]), []).append(g["grade"])
    shown = _displayed_consensus_last_night(html)
    if not shown:
        return []
    label = (sport or "").strip().upper() or "Team"
    issues: list[str] = []
    for key, grades in expected.items():
        want_w = sum(1 for g in grades if g == "WIN")
        want_l = sum(1 for g in grades if g == "LOSS")
        got = shown.get(key)
        if not got or got[0] != want_w or got[1] != want_l:
            got_s = f"{got[0]}-{got[1]}" if got else "missing"
            pretty = next(
                (g["label"] for g in ln_games if _norm_cons_label(g["label"]) == key),
                key,
            )
            issues.append(
                f"{label} consensus last night {pretty} is {got_s}; "
                f"cards grade {want_w}-{want_l}"
            )
    count_splits = (sport or "").strip().upper() in ("NFL", "CFL")
    shown_n = sum(
        v[2] for k, v in shown.items()
        if (v[0] + v[1] > 0 or v[2] > 0) and (count_splits or "split" not in k)
    )
    if shown_n and shown_n != len(ln_games):
        issues.append(
            f"{label} consensus last-night buckets cover {shown_n} game(s); "
            f"cards have {len(ln_games)} classifiable 6-model game(s)"
        )
    return issues


def pl_vs_books_partition_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when agree + disagree does not partition PL favorite / Last Night."""
    text = _plain_results_text(html)
    if PL_VS_BOOKS not in text:
        return []
    games = _last_night_game_count(text)
    start = text.find(PL_VS_BOOKS)
    block = text[start : start + 2500]
    recs = _first_col_records(
        block,
        r"(?m)^(Market favorite|PL favorite|PL vs Market disagree|PL and Market agree)",
    )
    if len(recs) < 4:
        return []
    parsed = [_wl_parts(r) for r in recs[:4]]
    if any(p is None for p in parsed):
        return []
    books, pl, disagree, agree = parsed  # type: ignore[misc]
    label = (sport or "").strip().upper() or "Team"
    issues: list[str] = []
    part_n = agree[2] + disagree[2]
    if pl[2] >= 3 and part_n != pl[2]:
        issues.append(
            f"{label} PL vs Books agree+disagree is {part_n} game(s) "
            f"but PL favorite is {pl[0]}-{pl[1]} ({pl[2]} games)"
        )
    if games >= 3 and part_n and part_n != games:
        issues.append(
            f"{label} PL vs Books agree+disagree is {part_n} game(s); "
            f"Last Night has {games}"
        )
    if games >= 3 and books[2] and books[2] != games:
        issues.append(
            f"{label} Market favorite last night is {books[0]}-{books[1]} "
            f"({books[2]} games); Last Night has {games}"
        )
    return issues


def best_performing_today_issues(
    html: str,
    sport: str = "",
    today: date | None = None,
) -> list[str]:
    """FAIL when Best Performing still says Today for yesterday's completed slate."""
    html = html or ""
    start = html.find("Best Performing Model")
    if start < 0:
        return []
    block = html[start : start + 1800]
    if not re.search(r'class="mlabel">\s*Today\s*<', block, flags=re.I):
        return []
    ln_key = _last_night_consensus_date(html)
    if not ln_key:
        m = re.search(
            r"Last Night(?:'s)?[^<]{0,80}(\d{4}-\d{2}-\d{2})",
            html,
            flags=re.I,
        )
        ln_key = m.group(1) if m else ""
    if not ln_key:
        return []
    try:
        ln_d = date.fromisoformat(ln_key)
    except ValueError:
        return []
    today = today or date.today()
    if ln_d >= today:
        return []
    label = (sport or "").strip().upper() or "Team"
    return [
        f"{label} Best Performing Model says Today but the completed window is "
        f"{ln_key} — use Last Night or Previous Day"
    ]


def ncaaf_results_date_nav_issues(html: str) -> list[str]:
    """FAIL when NCAAF results hide dates below Last Night or leave the strip empty."""
    html = html or ""
    if "ncaaf-results" not in html and "NCAA Football Results" not in html:
        return []
    dates = list(dict.fromkeys(re.findall(r'id="date-(\d{4}-\d{2}-\d{2})"', html)))
    if len(dates) < 3:
        return []
    issues: list[str] = []
    top = re.search(
        r'<nav[^>]*(?:id="ncaafTopDates"|class="[^"]*ncaaf-top-dates)[^>]*>([\s\S]*?)</nav>',
        html,
        flags=re.I,
    )
    ln = html.find("Last Night")
    if not top:
        issues.append("NCAAF results has no date strip at the top")
        return issues
    if ln >= 0 and top.start() > ln:
        issues.append("NCAAF date strip is below Last Night (must be at the top)")
    bubbles = len(re.findall(r'data-date="\d{4}-\d{2}-\d{2}"', top.group(1)))
    if bubbles < 3:
        issues.append(f"NCAAF top date strip has {bubbles} day(s) (need at least 3)")
    return issues


def _parse_ymd(raw: str) -> date | None:
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        return None


def nfl_stale_season_week_issues(html: str, today: date | None = None) -> list[str]:
    """FAIL when NFL results still open on last season's Super Bowl / playoffs.

    Owner 2026-09-10: page led with Week 22, Seattle @ New England on
    2026-02-08, during Week 1 of the new regular season.
    """
    today = today or date.today()
    if today.month not in (8, 9, 10, 11, 12):
        return []
    blob = html or ""
    text = _plain_results_text(blob)
    if not re.search(r"Week\s+\d+", text):
        return []
    nflish = bool(
        re.search(
            r"\bNFL\b|nfl-results|week-title|Seahawks|Patriots|Grinder2",
            blob,
            flags=re.I,
        )
    )
    if not nflish:
        return []
    weeks = list(re.finditer(r"(?:🏈\s*)?Week\s+(\d+)\b", text, flags=re.I))
    if not weeks:
        return []
    lead = int(weeks[0].group(1))
    start = weeks[0].start()
    end = weeks[1].start() if len(weeks) > 1 else min(len(text), start + 2500)
    chunk = text[start:end]
    dates = [d for d in (_parse_ymd(x) for x in re.findall(r"\b(20\d{2}-\d{2}-\d{2})\b", chunk)) if d]
    newest = max(dates) if dates else None
    playoff_week = lead >= 19
    last_season_date = newest is not None and newest.month in (1, 2)
    if not playoff_week and not last_season_date:
        return []
    extra = f", newest game {newest.isoformat()}" if newest else ""
    return [
        f"NFL results lead with Week {lead}{extra} — last season's playoffs "
        f"during the {today.year} regular season"
    ]


def nfl_stale_season_perf_issues(html: str, today: date | None = None) -> list[str]:
    """FAIL when Season Performance still shows last season's 200+ game sample.

    Owner 2026-09-10: banner was Moneyline (XSharp) 72.3% 206-79 from the
    frozen 2025-26 snapshot while Week 1 of 2026 was on the cards.
    """
    today = today or date.today()
    blob = html or ""
    text = _plain_results_text(blob)
    if "Season Performance" not in text:
        return []
    nflish = bool(
        re.search(
            r'rel=["\']canonical["\'][^>]+/nfl-results|Last Night\'s NFL Results',
            blob,
            flags=re.I,
        )
    )
    if not nflish:
        return []
    idx = text.find("Season Performance")
    chunk = text[idx : idx + 1200]
    rec = re.search(
        r"Moneyline[^\n]*\n\s*[\d.]+%\s*\n\s*(\d+)-(\d+)",
        chunk,
        flags=re.I,
    )
    if not rec:
        rec = re.search(r"Moneyline[^\n]*?(\d+)-(\d+)", chunk, flags=re.I)
    if not rec:
        return []
    wins = int(rec.group(1))
    losses = int(rec.group(2))
    total = wins + losses
    n_cards = len(re.findall(r"class=[\"'][^\"']*game-card", blob, flags=re.I))
    early = today.month in (8, 9, 10)
    if early and total >= 180:
        return [
            f"NFL Season Performance moneyline is {wins}-{losses} ({total} games) "
            f"— last season's snapshot during {today.strftime('%B')} {today.year}"
        ]
    has_preseason = bool(re.search(r"\b20\d{2}-08-\d{2}\b", blob))
    week1 = today.month == 9 and today.day <= 14
    if week1 and has_preseason and total >= 8:
        return [
            f"NFL Season Performance moneyline is {wins}-{losses} ({total} games) "
            f"— preseason is still in the Season board; regular season only"
        ]
    # Results cards cover only recent nights; the season record is bounded by
    # the games a regular season can have played by today (16 a week from September).
    if today.month >= 9 or today.month == 1:
        season_start = date(today.year if today.month >= 9 else today.year - 1, 9, 1)
        played_max = 16 * ((today - season_start).days // 7 + 1)
        if total > played_max + 16:
            return [
                f"NFL Season Performance moneyline is {wins}-{losses} ({total} games) "
                f"but at most {played_max} games have been played this season — last season leak"
            ]
    return []


def results_missing_efficiency_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when results omit Efficiency while the other ML models are shown."""
    sport_u = (sport or "").strip().upper()
    blob = html or ""
    text = _plain_results_text(blob)
    if sport_u and sport_u not in _TEAM_SPORTS_SHARED_UI:
        return []
    label = sport_u or "Team"
    has_board = bool(
        re.search(
            r"Last Night's .+ Results|Week by Week|Season Performance",
            blob,
            flags=re.I,
        )
    )
    if not has_board:
        return []
    if not re.search(r"(?:Last Night|Last 7 Days|Week by Week|Overall Model)", text, flags=re.I):
        return []
    issues: list[str] = []
    if not re.search(r"\bEfficiency\b", text):
        issues.append(
            f"{label} results omit Efficiency while the other moneyline "
            "models are shown"
        )
        return issues
    if re.search(r"<th>\s*Grinder2\s*</th>", blob, flags=re.I) and not re.search(
        r"<th>\s*Efficiency\s*</th>", blob, flags=re.I
    ):
        issues.append(f"{label} week game table has no Efficiency column")
    return issues


def nfl_missing_efficiency_issues(html: str) -> list[str]:
    """NFL alias for results_missing_efficiency_issues."""
    blob = html or ""
    nflish = bool(
        re.search(
            r"Last Night's NFL Results|NFL - Week by Week|nfl-results|\bNFL\b",
            blob,
            flags=re.I,
        )
    )
    if not nflish:
        return []
    if "Last Night's NFL Results" not in blob and "NFL - Week by Week" not in blob:
        return []
    return results_missing_efficiency_issues(html, "NFL")


_CARD_MODELS = (
    "Edge",
    "XSharp",
    "Market Consensus",
    "Efficiency",
    "Grinder2",
    "Takedown",
)


def _norm_team(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower())


def _name_is_side(name: str, home: str, away: str) -> bool:
    n = _norm_team(name)
    if not n or n in {"na", "n/a"}:
        return True
    sides = [_norm_team(home), _norm_team(away)]
    return any(s and (n == s or n in s or s in n) for s in sides)


def card_matchup_mismatch_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when a card's face / projection / models are a different game."""
    html = html or ""
    parts = re.split(r"(?=<div\b[^>]*\bdata-pick-card\b)", html, flags=re.I)
    bad = 0
    examples: list[str] = []
    for part in parts[1:]:
        tag = re.match(r"<div\b[^>]*>", part, flags=re.I)
        if not tag:
            continue
        home_m = re.search(r'\bdata-home="([^"]*)"', tag.group(0), flags=re.I)
        away_m = re.search(r'\bdata-away="([^"]*)"', tag.group(0), flags=re.I)
        home = html_lib.unescape((home_m.group(1) if home_m else "").strip())
        away = html_lib.unescape((away_m.group(1) if away_m else "").strip())
        if not home or not away:
            continue
        faces = [
            html_lib.unescape(re.sub(r"<[^>]+>", "", n).strip())
            for n in re.findall(
                r'class="team-name[^"]*"[^>]*>\s*([\s\S]*?)</div>', part, flags=re.I
            )
        ]
        faces = [n for n in faces if n][:2]
        projs = [
            html_lib.unescape(re.sub(r"<[^>]+>", "", v).strip())
            for v in re.findall(
                r'class="proj-val"[^>]*>\s*([\s\S]*?)</span>', part, flags=re.I
            )
        ]
        sides = [
            html_lib.unescape(re.sub(r"<[^>]+>", "", s).strip())
            for s in re.findall(
                r'class="pc-side[^"]*"[^>]*>\s*([\s\S]*?)</div>', part, flags=re.I
            )
        ]
        mismatch = False
        if len(faces) >= 2 and not (
            _name_is_side(faces[0], home, away) and _name_is_side(faces[1], home, away)
        ):
            mismatch = True
        for proj in projs:
            names = re.findall(r"[A-Za-z][A-Za-z\- ]{2,}", proj)
            names = [n.strip(" –-") for n in names if not re.fullmatch(r"\d+", n)]
            if any(not _name_is_side(n, home, away) for n in names if len(n) > 3):
                mismatch = True
                break
        if any(s and not _name_is_side(s, home, away) for s in sides):
            mismatch = True
        if mismatch:
            bad += 1
            if len(examples) < 2:
                examples.append(f"{away} @ {home}")
    if not bad:
        return []
    label = (sport or "cards").strip() or "cards"
    extra = f" (e.g. {'; '.join(examples)})" if examples else ""
    return [
        f"{label}: {bad} card(s) show a different matchup on the face / "
        f"projected score / models than the card header{extra}"
    ]


def wrong_sport_heading_issues(html: str, sport: str) -> list[str]:
    """FAIL when the picks H1 / sportName JS is a different sport."""
    sport_u = (sport or "").strip().upper()
    if not sport_u or not html:
        return []
    issues = []
    heading = re.search(
        r'<h1\b[^>]*id="pageHeading"[^>]*>([\s\S]*?)</h1>', html, flags=re.I
    )
    if heading:
        text = re.sub(r"<[^>]+>", " ", heading.group(1))
        text = re.sub(r"\s+", " ", text).strip()
        others = ("MLB", "NBA", "NFL", "NHL", "WNBA", "NCAAF", "NCAAB", "NCAAW", "CFL", "SOCCER")
        for other in others:
            if other == sport_u:
                continue
            if re.search(rf"\b{re.escape(other)}\b", text):
                issues.append(f"Heading is {other} on a {sport_u} page: {text[:80]}")
                break
    names = re.findall(r"const sportName = ([\"'])([^\"']+)\1", html)
    for _q, name in names:
        if name.strip().upper() not in {sport_u, sport_u.replace("SOCCER", "SOCCER")} and name.strip().upper() != sport_u:
            if name.strip().upper() in {
                "MLB", "NBA", "NFL", "NHL", "WNBA", "NCAAF", "NCAAB", "NCAAW", "CFL",
            } and name.strip().upper() != sport_u:
                issues.append(f"sportName JS is {name!r} on a {sport_u} page")
                break
    return issues


def card_missing_model_value_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when pick cards drop model boxes or leave them blank/N/A."""
    html = html or ""
    parts = re.split(r"(?=<div\b[^>]*\bdata-pick-card\b)", html, flags=re.I)
    cards = [p for p in parts[1:] if "pick-conf-grid" in p or "pc-name" in p]
    if len(cards) < 2:
        return []
    missing_box = 0
    blank_val = 0
    required = _CARD_MODELS
    if (sport or "").strip().lower() == "soccer":
        required = ("Edge", "XSharp", "Market Consensus")
    # Owner 2026-10-08: WNBA has only these 4 models.
    if (sport or "").strip().lower() == "wnba":
        required = ("Edge", "XSharp", "Market Consensus", "Efficiency")
    for card in cards:
        names = [
            re.sub(r"<[^>]+>", "", n).strip()
            for n in re.findall(
                r'class="pc-name">\s*([\s\S]*?)</div>', card, flags=re.I
            )
        ]
        vals = [
            re.sub(r"<[^>]+>", "", v).strip()
            for v in re.findall(
                r'class="pc-val"[^>]*>\s*([\s\S]*?)</div>', card, flags=re.I
            )
        ]
        have = {n.lower() for n in names}
        for model in required:
            if model.lower() not in have:
                missing_box += 1
                break
        need = {n.lower() for n in required}
        # Owner rule: Efficiency comes from the PL spread; a card with no PL and
        # no book line keeps Efficiency N/A (not an error).
        no_line = all(
            re.search(rf'\bdata-{a}="\s*"', card) or not re.search(rf'\bdata-{a}=', card)
            for a in ("pl-spread", "books-spread")
        )
        if no_line:
            need.discard("efficiency")
        fifty_flags = []
        for name, val_html in zip(names, vals):
            if name.lower() not in need:
                continue
            val = val_html.lower().replace("&mdash;", "—").replace("&ndash;", "–")
            if val in {"", "n/a", "na", "—", "–", "-"}:
                blank_val += 1
                fifty_flags = []
                break
            fifty_flags.append(_is_fifty(val_html))
        # Owner 2026-10-17: one model at 50% is fine; every model at 50% is an error.
        if len(fifty_flags) >= 2 and all(fifty_flags):
            blank_val += 1
    issues = []
    label = (sport or "cards").strip() or "cards"
    if missing_box:
        issues.append(
            f"{label}: {missing_box}/{len(cards)} cards are missing a model box "
            f"({' / '.join(required)})"
        )
    if blank_val:
        issues.append(
            f"{label}: {blank_val}/{len(cards)} cards have a blank or N/A model value, or every model at 50%"
        )
    nested = 0
    long_side = 0
    for card in cards:
        if re.search(
            r'class="pc-name">[^<]*<div class="pc-side',
            card,
            flags=re.I,
        ):
            nested += 1
        for side in re.findall(
            r'class="pc-side[^"]*"[^>]*>\s*([^<]+)',
            card,
            flags=re.I,
        ):
            text = re.sub(r"[✅❌]", "", side).strip()
            if len(text.split()) >= 3:
                long_side += 1
                break
    if nested:
        issues.append(
            f"{label}: {nested}/{len(cards)} cards nest the team name inside the "
            "model label (team name in the %)"
        )
    if long_side:
        issues.append(
            f"{label}: {long_side}/{len(cards)} cards put a full team name in "
            "Pick Confidence instead of a short nickname"
        )
    return issues


def _odds_cells(card: str, market: str) -> tuple[str, str, str] | None:
    m = re.search(
        rf'<td class="market-k">\s*{re.escape(market)}\s*</td>\s*'
        r'(?:<td class="val-books">([\s\S]*?)</td>\s*)?'
        r'<td class="val-pl">([\s\S]*?)</td>\s*'
        r'<td class="val-xs">([\s\S]*?)</td>',
        card,
        flags=re.I,
    )
    if not m:
        return None
    books = re.sub(r"<[^>]+>", "", m.group(1) or "").strip()
    pl = re.sub(r"<[^>]+>", "", m.group(2) or "").strip()
    xs = re.sub(r"<[^>]+>", "", m.group(3) or "").strip()
    return books, pl, xs


def card_blank_market_line_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when Odds & Lines leaves PL / XSharp spread or total as —."""
    html = html or ""
    parts = re.split(r"(?=<div\b[^>]*\bdata-pick-card\b)", html, flags=re.I)
    cards = [p for p in parts[1:] if "market-k" in p]
    if len(cards) < 2:
        return []
    xs_sp = pl_tot = xs_tot = xs_proj = 0
    for card in cards:
        spread = _odds_cells(card, "Spread") or _odds_cells(card, "Run Line")
        total = _odds_cells(card, "Total")
        if spread:
            books, pl, xs = spread
            if not _is_dash(books) and _is_dash(xs):
                xs_sp += 1
        if total:
            books, pl, xs = total
            if not _is_dash(books) and _is_dash(pl):
                pl_tot += 1
            if not _is_dash(books) and _is_dash(xs):
                xs_tot += 1
        proj = re.search(
            r'<span\b[^>]*\bclass="[^"]*\bproj-model\b[^"]*"[^>]*>\s*XSharp\s*</span>\s*'
            r'<span\b[^>]*\bclass="[^"]*\bproj-val\b[^"]*"[^>]*>([\s\S]*?)</span>',
            card,
            flags=re.I,
        )
        if proj and _is_dash(re.sub(r"<[^>]+>", "", proj.group(1) or "").strip()):
            xs_proj += 1
    issues = []
    label = (sport or "cards").strip() or "cards"
    n = len(cards)
    if xs_sp:
        issues.append(f"{label}: {xs_sp}/{n} cards have a blank XSharp spread")
    if pl_tot:
        issues.append(f"{label}: {pl_tot}/{n} cards have a blank Prediction Lab total")
    if xs_tot:
        issues.append(f"{label}: {xs_tot}/{n} cards have a blank XSharp total")
    if xs_proj:
        issues.append(f"{label}: {xs_proj}/{n} cards have a blank XSharp projected score")
    return issues


def results_missing_pl_line_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when a results card has a books line and a blank Prediction Lab line.

    XSharp having a number does not fill Prediction Lab. The books number
    does not either.
    """
    html = html or ""
    sport_u = (sport or "").strip().upper()
    if sport_u in {"CFL", "TENNIS", "UFC", "GOLF"}:
        return []
    if "val-pl" not in html or "val-books" not in html:
        return []
    dash = {"", "—", "–", "-", "n/a", "N/A"}
    missing_spread = 0
    missing_total = 0
    missing_proj = 0
    cards = re.split(r'class="game-card\b', html)
    for card in cards[1:]:
        rows = re.findall(
            r'class="market-k">\s*([^<]*)</td>\s*<td class="val-books">([^<]*)</td>\s*'
            r'<td class="val-pl">([^<]*)</td>\s*<td class="val-xs">([^<]*)</td>',
            card,
        )
        for market, books, pl, _xs in rows:
            market = re.sub(r"\s+", " ", market).strip().lower()
            books = re.sub(r"\s+", " ", books).strip()
            pl = re.sub(r"\s+", " ", pl).strip()
            if books in dash or pl not in dash:
                continue
            if market == "spread":
                missing_spread += 1
            elif market == "total":
                missing_total += 1
        proj = re.search(
            r'class="proj-model pl"[^>]*>[\s\S]{0,200}?class="proj-val">\s*([^<]*)',
            card,
            flags=re.I,
        )
        if proj and re.sub(r"\s+", " ", proj.group(1)).strip() in dash:
            if any(re.sub(r"\s+", " ", b).strip() not in dash for _m, b, _p, _x in rows):
                missing_proj += 1
    issues = []
    label = sport_u or "results"
    if missing_spread:
        issues.append(
            f"{label}: {missing_spread} results cards have a books spread and no Prediction Lab spread"
        )
    if missing_total:
        issues.append(
            f"{label}: {missing_total} results cards have a books total and no Prediction Lab total"
        )
    if missing_proj:
        issues.append(
            f"{label}: {missing_proj} results cards have a books line and no Prediction Lab projected score"
        )
    return issues


def nba_last_season_gap_issues(html: str) -> list[str]:
    """FAIL when NBA results last-season boards are empty stubs."""
    html = html or ""
    if "NBA" not in html and "nba-results" not in html:
        return []
    text = _plain_results_text(html)
    issues = []
    if "Season Performance" not in text and "Moneyline Accuracy" not in text:
        issues.append("NBA last-season results have no Season Performance / moneyline board")
    if ML_CHART not in html:
        issues.append("NBA last-season results missing Consensus Based Betting Records")
    if PL_VS_BOOKS not in html:
        issues.append("NBA last-season results missing PL vs Market")
    zeros = len(re.findall(r"\b0-0(?:-0)?\b", text))
    real = len(re.findall(r"\b[1-9]\d*-\d+\b", text))
    if zeros >= 8 and real < 4:
        issues.append(
            f"NBA last-season results look empty ({zeros} 0-0 rows, {real} real records)"
        )
    return issues


def team_xsharp_totals_issues(
    cards_html: str = "",
    chart_html: str = "",
    sport: str = "MLB",
) -> list[str]:
    """FAIL when results drop Prediction Lab · XSharp — Totals (MLB miss)."""
    sport_u = (sport or "MLB").strip().upper()
    if sport_u not in _TEAM_SPORTS_SHARED_UI:
        return []
    issues: list[str] = []
    for label, html in (("cards", cards_html or ""), ("chart", chart_html or "")):
        if not html:
            if label == "chart" and cards_html:
                issues.append(
                    f"{sport_u} /{sport_u.lower()}-results?view=chart did not load"
                )
            continue
        if not has_totals_chart(html):
            issues.append(
                f"{sport_u} results {label} missing Prediction Lab · XSharp — Totals"
            )
        if "XSharp" not in html:
            issues.append(f"{sport_u} results {label} has no XSharp face at all")
    return issues


def mlb_xsharp_totals_issues(cards_html: str = "", chart_html: str = "") -> list[str]:
    """MLB alias for team_xsharp_totals_issues."""
    return team_xsharp_totals_issues(cards_html, chart_html, "MLB")


def nhl_chart_view_missing_issues(chart_html: str, cards_html: str = "") -> list[str]:
    """FAIL when NHL has no real chart view (offseason skip used to hide this)."""
    chart_html = chart_html or ""
    if not chart_html:
        return ["NHL /nhl-results?view=chart did not load"]
    if ML_CHART not in chart_html and "cons-bar" not in chart_html:
        return ["NHL chart view does not exist (no Consensus Based Betting Records)"]
    cards = cards_html or ""
    if cards and chart_html == cards:
        return ["NHL chart view is the same page as cards"]
    return []


_NFL_CHART_CARD_BOARD = (
    "Last Night's NFL Results",
    "Last 7 Days NFL Results",
    "Season Performance",
    "Moneyline Accuracy by Model",
    "Overall Model Performance",
)


def nfl_chart_not_mlb_issues(chart_html: str) -> list[str]:
    """FAIL when NFL ?view=chart is not the MLB consensus table.

    The signed-off MLB chart is Moneyline | Spread | Totals plus the
    6/6 + all-but dissent table. Cards-board titles belong on Cards.
    Chart Last Night / Last 7 / Season must still show model tally cards.
    """
    html = chart_html or ""
    if not html:
        return ["NFL chart view did not load"]
    issues = six_model_chart_issues(html, "NFL")
    if "Consensus Based Betting Records" not in html:
        issues.append("NFL chart view missing Consensus Based Betting Records")
    for marker in _NFL_CHART_CARD_BOARD:
        if marker in html:
            issues.append(
                f"NFL chart view still shows {marker} (must be the MLB consensus table)"
            )
    return issues


def nfl_chart_window_tally_issues(chart_html: str) -> list[str]:
    """FAIL when NFL chart Last Night / Last 7 / Season have no model cards."""
    html = chart_html or ""
    if not html:
        return ["NFL chart view did not load"]
    issues: list[str] = []
    if not re.search(r"Last Night", html, flags=re.I):
        issues.append("NFL chart missing Last Night tally")
    if not re.search(r"Last 7|Past 7", html, flags=re.I):
        issues.append("NFL chart missing Last 7 tally")
    if not re.search(r">\s*Season\s*<", html, flags=re.I) and "Season " not in html:
        issues.append("NFL chart missing Season tally")
    n_cards = html.count("tally-card") + html.count("daily-tally-card")
    if n_cards < 6:
        issues.append(
            f"NFL chart Last Night / Last 7 / Season have {n_cards} model "
            "card(s) — MLB chart shows the 6-model rows"
        )
    return issues


def team_chart_api_issues(payload: dict | None, sport: str) -> list[str]:
    """FAIL when /{sport}/api/picks cannot hydrate the markets that sport posts."""
    sport_l = (sport or "").strip().lower()
    if sport_l == "golf":
        return []
    label = sport_l.upper() or "TEAM"
    path = f"/{sport_l}/api/picks"
    if not isinstance(payload, dict) or not payload.get("ok"):
        return [f"{label} chart API {path} did not return ok"]
    issues: list[str] = []
    markets = payload.get("markets") or {}
    keys = (
        ("moneyline",)
        if sport_l in _ML_ONLY_LINE_SPORTS
        else ("moneyline", "spread", "totals")
    )
    for key in keys:
        market = markets.get(key) or {}
        if not market:
            issues.append(f"{label} chart API missing {key} market")
            continue
        tallies = market.get("tallies") or {}
        ln = (tallies.get("last_night") or {}).get("models") or {}
        l7 = (tallies.get("last_7") or {}).get("models") or {}
        if key == "moneyline" and len(ln) < 3:
            issues.append(
                f"{label} chart API moneyline Last Night has {len(ln)} model(s)"
            )
        if key == "moneyline" and len(l7) < 3:
            issues.append(
                f"{label} chart API moneyline Last 7 has {len(l7)} model(s)"
            )
    return issues


def nfl_chart_api_issues(payload: dict | None) -> list[str]:
    return team_chart_api_issues(payload, "nfl")


def nfl_chart_same_as_cards_issues(cards_html: str, chart_html: str) -> list[str]:
    """FAIL when NFL Cards and Chart are the same board."""
    cards_html = cards_html or ""
    chart_html = chart_html or ""
    if not cards_html or not chart_html:
        return ["NFL cards or chart view did not load"]
    if cards_html == chart_html:
        return ["NFL results chart view looks the same as cards"]
    issues = nfl_chart_not_mlb_issues(chart_html)
    if issues:
        return issues
    if "nfl-results-chart" not in chart_html and re.search(
        r'class="[^"]*(?:week-section|date-section|game-card|daily-tally)',
        chart_html,
    ):
        return ["NFL chart view still shows the card board"]
    return []


def empty_last_night_spread_tally_issues(html: str) -> list[str]:
    """FAIL when Last Night moneyline graded but Spread/O/U say no data."""
    html = html or ""
    if "Last Night's NFL Results" not in html:
        return []
    issues: list[str] = []
    if "no spread data" in html:
        issues.append("Last Night Spread tally says no spread data")
    if "no O/U data" in html:
        issues.append("Last Night Over/Under tally says no O/U data")
    if "No graded picks in range" in html and "Model Performance" in html:
        issues.append("NFL Model Performance has no graded spread/total picks")
    return issues


def duplicate_h2h_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when H2H Last 10 is on the card face and again in details."""
    html = html or ""
    sport_u = (sport or "").strip().upper()
    if sport_u == "NCAAF":
        # NCAAF face must show Consensus Historical Record, not H2H.
        return ncaaf_consensus_hist_face_issues(html)
    if sport_u == "WNBA":
        return wnba_consensus_hist_face_issues(html)
    if "h2h-face-chip" not in html:
        return []
    cards = re.split(r'(?=<div\b[^>]*\bdata-pick-card\b)', html, flags=re.I)
    if len(cards) < 2:
        cards = re.split(r'(?=<div\b[^>]*\bgame-card-stack\b)', html, flags=re.I)
    duped = 0
    for card in cards[1:]:
        if "h2h-face-chip" not in card:
            continue
        if re.search(r'class="sf-label">\s*H2H Last 10', card, flags=re.I):
            duped += 1
    if duped:
        label = sport_u or "PICK"
        return [
            f"{duped} {label} pick card(s) show H2H Last 10 on the face and again "
            "under details"
        ]
    return []


def wnba_consensus_hist_face_issues(html: str) -> list[str]:
    """FAIL when WNBA picks lack Consensus Historical Record or still dup H2H."""
    html = html or ""
    if "data-pick-card" not in html:
        return []
    issues: list[str] = []
    cards = re.split(r'(?=<div\b[^>]*\bdata-pick-card\b)', html, flags=re.I)
    cards = [c for c in cards[1:] if "pick-conf-grid" in c or "pc-name" in c]
    if len(cards) < 2:
        return []
    missing_hist = 0
    face_h2h = 0
    wrong_pattern = 0
    for card in cards:
        if "consensus-hist-chip" not in card and "Consensus Historical Record" not in card:
            missing_hist += 1
        if "h2h-face-chip" in card:
            face_h2h += 1
        # Chip must match this card's 4-model agreement (not a blanket 4/4).
        hm = re.search(r'data-home="([^"]*)"', card[:2000], flags=re.I)
        am = re.search(r'data-away="([^"]*)"', card[:2000], flags=re.I)
        home = html_lib.unescape(hm.group(1) if hm else "")
        away = html_lib.unescape(am.group(1) if am else "")
        sides: dict[str, str] = {}
        for name in ("Edge", "XSharp", "Market Consensus", "Efficiency"):
            m = re.search(
                rf'<div class="pc-name">\s*{re.escape(name)}\s*</div>\s*'
                r'<div class="pc-val"[^>]*>\s*([^<]*)</div>\s*'
                r'<div class="pc-side([^"]*)"[^>]*>\s*([^<]*)',
                card,
                flags=re.I,
            )
            if not m:
                continue
            raw = (m.group(1) or "").strip().replace("%", "")
            if raw.lower() in {"", "n/a", "na", "—", "–", "-"}:
                continue
            classes, side_txt = m.group(2) or "", (m.group(3) or "").strip()
            if re.search(r"\bhome\b", classes, flags=re.I):
                sides[name] = "HOME"
            elif re.search(r"\baway\b", classes, flags=re.I):
                sides[name] = "AWAY"
            else:
                sn = re.sub(r"[^a-z0-9]+", "", side_txt.lower())
                hn = re.sub(r"[^a-z0-9]+", "", home.lower())
                an = re.sub(r"[^a-z0-9]+", "", away.lower())
                if sn and hn and (sn in hn or hn in sn):
                    sides[name] = "HOME"
                elif sn and an and (sn in an or an in sn):
                    sides[name] = "AWAY"
        # (rest of WNBA function continues below — keep file intact)
        chip = re.search(
            r"Consensus Historical Record</div>\s*"
            r'<div class="line-chip-val">([^<]+)',
            card,
            flags=re.I,
        )
        chip_t = chip.group(1) if chip else ""
        if len(sides) >= 4 and chip_t:
            from collections import Counter

            counts = Counter(sides.values())
            top_n = counts.most_common(1)[0][1]
            if top_n == 4 and (
                not chip_t.startswith("Unanimous:")
                or re.search(r"\d\s*/\s*\d", chip_t)
            ):
                wrong_pattern += 1
            elif top_n == 3:
                dissent = [
                    n
                    for n in ("Edge", "XSharp", "Market Consensus", "Efficiency")
                    if sides.get(n) != counts.most_common(1)[0][0]
                ]
                need = "All but " + " and ".join(dissent)
                if (
                    not chip_t.lower().startswith(need.lower() + ":")
                    or re.search(r"\d\s*/\s*\d", chip_t)
                    or "Last 7" in chip_t
                    or "Strong consensus" in chip_t
                ):
                    wrong_pattern += 1
            elif top_n == 2 and (
                not chip_t.startswith("Split:")
                or re.search(r"\d\s*/\s*\d", chip_t)
                or "Unanimous:" in chip_t
            ):
                wrong_pattern += 1
    if missing_hist:
        issues.append(
            f"WNBA: {missing_hist}/{len(cards)} cards missing Consensus Historical "
            "Record on the face (not live Market Consensus %)"
        )
    if face_h2h:
        issues.append(
            f"WNBA: {face_h2h}/{len(cards)} cards still show H2H Last 10 on the face "
            "— use Consensus Historical Record instead"
        )
    if wrong_pattern:
        issues.append(
            f"WNBA: {wrong_pattern}/{len(cards)} cards show the wrong Consensus "
            "Historical pattern (must match this card's 4-model agreement)"
        )
    return issues


_CHIP_PANEL_MODELS = ("Grinder2", "Takedown", "Edge", "XSharp", "Market Consensus", "Efficiency")
_CHIP_PANEL_4 = ("Edge", "XSharp", "Market Consensus", "Efficiency")


def _card_face_model_sides(card: str, models: tuple[str, ...]) -> dict[str, str]:
    hm = re.search(r'data-home="([^"]*)"', card[:3000], flags=re.I)
    am = re.search(r'data-away="([^"]*)"', card[:3000], flags=re.I)
    home = re.sub(r"[^a-z0-9]+", "", html_lib.unescape(hm.group(1) if hm else "").lower())
    away = re.sub(r"[^a-z0-9]+", "", html_lib.unescape(am.group(1) if am else "").lower())
    sides: dict[str, str] = {}
    for name in models:
        m = re.search(
            rf'<div class="pc-name">\s*{re.escape(name)}\s*</div>\s*'
            r'<div class="pc-val"[^>]*>\s*([^<]*)</div>\s*'
            r'<div class="pc-side([^"]*)"[^>]*>\s*([^<]*)',
            card,
            flags=re.I,
        )
        if not m:
            continue
        raw = (m.group(1) or "").strip().replace("%", "")
        if raw.lower() in {"", "n/a", "na", "—", "–", "-"}:
            continue
        classes, side_txt = m.group(2) or "", (m.group(3) or "").strip()
        sn = re.sub(r"[^a-z0-9]+", "", html_lib.unescape(side_txt).lower())
        if re.search(r"\bhome\b", classes, flags=re.I):
            sides[name] = "HOME"
        elif re.search(r"\baway\b", classes, flags=re.I):
            sides[name] = "AWAY"
        elif sn and home and (sn in home or home.endswith(sn)):
            sides[name] = "HOME"
        elif sn and away and (sn in away or away.endswith(sn)):
            sides[name] = "AWAY"
    return sides


def consensus_chip_vs_boxes_issues(html: str, sport: str = "") -> list[str]:
    """MAJOR when the Consensus Historical Record pattern disagrees with the
    Pick Confidence boxes on the same card (e.g. Unanimous while two models
    pick the other team)."""
    html = html or ""
    if "data-pick-card" not in html or "Consensus Historical Record" not in html:
        return []
    sport_u = (sport or "").strip().upper()
    models = _CHIP_PANEL_4 if sport_u == "WNBA" else _CHIP_PANEL_MODELS
    cards = re.split(r'(?=<div\b[^>]*\bdata-pick-card\b)', html, flags=re.I)[1:]
    bad: list[str] = []
    checked = 0
    for card in cards:
        chip = re.search(
            r"Consensus Historical Record</div>\s*"
            r'<div class="line-chip-val">([^<]+)',
            card,
            flags=re.I,
        )
        chip_t = html_lib.unescape(chip.group(1)).strip() if chip else ""
        if not chip_t or chip_t in {"—", "Consensus Record: —"}:
            continue
        shown = [n for n in models if re.search(
            rf'<div class="pc-name">\s*{re.escape(n)}\s*</div>', card, flags=re.I)]
        sides = _card_face_model_sides(card, tuple(shown))
        if len(shown) < 2 or len(sides) < len(shown):
            continue
        checked += 1
        from collections import Counter

        counts = Counter(sides.values())
        top_side, top_n = counts.most_common(1)[0]
        even = len(counts) == 2 and top_n * 2 == len(sides)
        dissent = {n for n, s in sides.items() if s != top_side}
        low = chip_t.lower()
        wrong = ""
        if "unanimous" in low:
            if dissent:
                wrong = f"says Unanimous but {' and '.join(sorted(dissent))} {'picks' if len(dissent) == 1 else 'pick'} the other team"
        elif "all but" in low:
            named = re.split(r"\s+and\s+|,\s*", re.split(r"all but\s+", chip_t, flags=re.I)[1])
            named = {re.split(r"[:(]", n)[0].strip() for n in named}
            named = {n for n in named if n}
            if even or named != dissent:
                want = "Split" if even else ("Unanimous" if not dissent else "All but " + " and ".join(sorted(dissent)))
                wrong = f"says '{chip_t.split(':')[0]}' but the boxes show {want}"
        elif "split" in low:
            if not even:
                want = "Unanimous" if not dissent else "All but " + " and ".join(sorted(dissent))
                wrong = f"says Split but the boxes show {want}"
        if wrong:
            gid = re.search(r'data-game-id="([^"]*)"', card[:3000], flags=re.I)
            bad.append(f"{gid.group(1) if gid else '?'} {wrong}")
    if not bad:
        return []
    label = sport_u or "PICKS"
    return [
        f"{label}: {len(bad)}/{checked} cards — Consensus Historical Record pattern "
        f"does not match the card's Pick Confidence boxes (e.g. {'; '.join(bad[:3])})"
    ]


def ufc_consensus_hist_face_issues(html: str) -> list[str]:
    """FAIL when UFC cards lack Consensus Historical Record face chips."""
    html = html or ""
    if "data-pick-card" not in html:
        return []
    cards = re.split(r'(?=<div\b[^>]*\bdata-pick-card\b)', html, flags=re.I)
    cards = [c for c in cards[1:] if "pick-conf-grid" in c or "pc-name" in c]
    if len(cards) < 2:
        return []
    missing = 0
    bad = 0
    for card in cards:
        if "consensus-hist-chip" not in card and "Consensus Historical Record" not in card:
            missing += 1
            continue
        m = re.search(
            r"Consensus Historical Record</div>\s*"
            r'<div class="line-chip-val">([^<]+)',
            card,
            flags=re.I,
        )
        val = (m.group(1) if m else "").strip()
        if not val or val == "—":
            continue
        if not (
            val.startswith("Unanimous:")
            or val.startswith("All but ")
            or val.startswith("Split:")
        ):
            bad += 1
        if re.search(r"\d\s*/\s*\d", val) or "Last 7" in val or "Consensus Record:" in val:
            bad += 1
    issues: list[str] = []
    if missing:
        issues.append(
            f"UFC: {missing}/{len(cards)} cards missing Consensus Historical Record"
        )
    if bad:
        issues.append(
            f"UFC: {bad}/{len(cards)} cards have the wrong Consensus Historical format "
            "(need Unanimous / All but / Split + W-L)"
        )
    return issues


def golf_picks_board_issues(html: str) -> list[str]:
    """FAIL when golf picks board CSS/chrome is missing or still bare-link junk."""
    if react_shell(html):
        return []
    html = html or ""
    if not html:
        return ["Golf picks page did not load"]
    issues: list[str] = []
    if "golf-table" not in html:
        issues.append("Golf picks missing ranked field table")
    if "golf-model-cell" not in html and "golf-mrank" in html:
        issues.append("Golf model cells are not stacked (rank/% still inline mess)")
    if "golf-chip" in html and "golf-active-list" not in html:
        issues.append("Golf active tournament chips missing list chrome")
    if 'id="golf-event"' not in html and "golf-picker" not in html:
        issues.append("Golf tournament dropdown missing")
    # Bare blue-link Active row without chip class
    if re.search(r">Active\s+Biltmore[^<]*</a>", html, flags=re.I) and "golf-chip" not in html:
        issues.append("Golf Active tournament link is a bare blue link (need golf-chip)")
    return issues


def wnba_season_games_undercount_issues(html: str) -> list[str]:
    """FAIL when Season Performance is stuck near the July ~67-game snapshot.

    2026 WNBA slate is 15×44 = 330 regular-season games. ESPN had ~320 finals
    by mid-September; a Season Moneyline total under ~100 after Aug means the
    page is still on a stale / incomplete season window.
    """
    html = html or ""
    totals: list[int] = []
    # Prefer Moneyline Accuracy by Model (not Spread/O/U season tiles).
    ml_acc = re.search(
        r'Moneyline Accuracy by Model[\s\S]{0,2500}',
        html,
        flags=re.I,
    )
    if ml_acc:
        for rec in re.finditer(r'(\d+)\s*[-–]\s*(\d+)', ml_acc.group(0)):
            w, l = int(rec.group(1)), int(rec.group(2))
            n = w + l
            if 20 <= n <= 400:
                totals.append(n)
    if not totals:
        tile = re.search(
            r'Moneyline\s*\(\s*Efficiency\s*\)[\s\S]{0,400}?(\d+)\s*[-–]\s*(\d+)',
            html,
            flags=re.I,
        )
        if tile:
            n = int(tile.group(1)) + int(tile.group(2))
            if 20 <= n <= 400:
                totals.append(n)
    if not totals:
        return []
    best = max(totals)
    # Mid-season floor: reject the known stale ~67-game July snapshot band.
    if best < 100:
        return [
            f"WNBA Season Performance tops out at {best} graded games — "
            "expected well above the stale July snapshot (~67) toward the "
            "2026 330-game slate"
        ]
    return []


def wnba_results_graded_clarity_issues(html: str) -> list[str]:
    """FAIL when WNBA results omit 'graded decisions' vs completed-games copy."""
    html = html or ""
    if "Model Performance" not in html and "Season Performance" not in html:
        return []
    issues: list[str] = []
    if "Model Performance" in html and not re.search(
        r"graded decisions?", html, flags=re.I
    ):
        issues.append(
            "WNBA Model Performance must state records are graded decisions "
            "(not every completed final)"
        )
    if "Season Performance" in html and not re.search(
        r"graded model decisions|graded decisions?", html, flags=re.I
    ):
        issues.append(
            "WNBA Season Performance must state W-L tiles are graded model decisions"
        )
    return issues


def cfl_h2h_and_books_issues(html: str) -> list[str]:
    """FAIL CFL picks: all First meeting when history exists; empty Books chips."""
    html = html or ""
    if "data-pick-card" not in html:
        return []
    issues: list[str] = []
    face_vals = re.findall(
        r'H2H Last 10</div>\s*<div class="line-chip-val">([^<]+)',
        html,
        flags=re.I,
    )
    if len(face_vals) >= 3:
        first = sum(1 for v in face_vals if re.search(r"first meeting", v, re.I))
        real = sum(1 for v in face_vals if re.search(r"\d", v))
        if first == len(face_vals) or real == 0:
            issues.append(
                "CFL: H2H Last 10 is all First meeting — expected meeting "
                "averages from CFL isolation history"
            )
    empty_books = len(
        re.findall(
            r'<div class="line-chip-label">\s*Books?\s*(?:Spread|Total)\s*</div>\s*'
            r'<div class="line-chip-val">\s*(?:—|&mdash;|&ndash;|N/A|–|-)?\s*</div>',
            html,
            flags=re.I,
        )
    )
    if empty_books:
        issues.append(
            f"CFL: {empty_books} empty Books spread/total chip(s) — omit when missing"
        )
    return issues


def cfl_chart_consensus_issues(html: str) -> list[str]:
    """FAIL when CFL chart view is a thin stub without consensus tables."""
    html = html or ""
    if not html:
        return ["CFL chart HTML empty"]
    issues: list[str] = []
    if "Consensus Based Betting Records" not in html:
        issues.append("CFL chart missing Consensus Based Betting Records")
    if "6/6" not in html and "unanimous" not in html.lower():
        issues.append("CFL chart missing 6/6 unanimous consensus row")
    return issues


def compact_consensus_hist_face_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when 6-model team sports use verbose Consensus face copy.

    Expected compact form (NFL-style): ``Consensus Record: 3/6 Split (0-0)``.
    Rejects ``Last 7 Days``, ``/ no consensus``, and pct clutter.
    """
    html = html or ""
    sport_u = (sport or "").strip().upper()
    # NCAAB / NCAAW / NHL / NBA use the same compact face chip as NFL/MLB.
    # WNBA and UFC have their own face checkers.
    if sport_u and sport_u not in (
        "MLB", "NFL", "NCAAF", "CFL", "NCAAB", "NCAAW", "NHL", "NBA",
    ):
        return []
    if "data-pick-card" not in html:
        return []
    cards = re.split(r'(?=<div\b[^>]*\bdata-pick-card\b)', html, flags=re.I)
    cards = [c for c in cards[1:] if "pick-conf-grid" in c or "pc-name" in c]
    if len(cards) < 2:
        return []
    issues: list[str] = []
    missing_hist = 0
    face_h2h = 0
    verbose = 0
    for card in cards:
        if "consensus-hist-chip" not in card and "Consensus Historical Record" not in card:
            missing_hist += 1
        if "h2h-face-chip" in card:
            face_h2h += 1
        chip = re.search(
            r"Consensus Historical Record</div>\s*"
            r'<div class="line-chip-val">([^<]+)',
            card,
            flags=re.I,
        )
        chip_t = html_lib.unescape(chip.group(1) if chip else "").strip()
        if not chip_t:
            continue
        low = chip_t.lower()
        if (
            "last 7" in low
            or "/ no consensus" in low
            or re.search(r"\(\s*[—\-–]\s*\)", chip_t)
            or re.search(r"\(\s*\d{1,3}%\s*\)", chip_t)
        ):
            verbose += 1
            continue
        if not re.search(r"Consensus Record:\s*.+\(\s*\d", chip_t, flags=re.I):
            # Allow em-dash empty only when inject could not classify.
            if chip_t not in {"—", "–", "-", "Consensus Record: —"}:
                verbose += 1
    label = sport_u or "TEAM"
    if missing_hist:
        issues.append(
            f"{label}: {missing_hist}/{len(cards)} cards missing Consensus Historical "
            "Record on the face"
        )
    if face_h2h:
        issues.append(
            f"{label}: {face_h2h}/{len(cards)} cards still show H2H Last 10 on the face "
            "— use Consensus Historical Record instead"
        )
    # NCAAB / NCAAW / NHL / NBA keep Season · pattern copy on the face; only
    # MLB / NFL / NCAAF / CFL require the short `Consensus Record: 3/6 Split (0-0)`.
    if verbose and sport_u in ("MLB", "NFL", "NCAAF", "CFL"):
        issues.append(
            f"{label}: {verbose}/{len(cards)} cards still use verbose Consensus face "
            "(Last 7 Days / no consensus / pct) — need compact "
            "`Consensus Record: 3/6 Split (0-0)`"
        )
    return issues


def ncaaf_consensus_hist_face_issues(html: str) -> list[str]:
    """FAIL when NCAAF picks lack Consensus Historical Record or still dup H2H."""
    html = html or ""
    if "data-pick-card" not in html:
        return []
    issues: list[str] = []
    cards = re.split(r'(?=<div\b[^>]*\bdata-pick-card\b)', html, flags=re.I)
    cards = [c for c in cards[1:] if "pick-conf-grid" in c or "pc-name" in c]
    if len(cards) < 2:
        return []
    missing_hist = 0
    face_h2h = 0
    g2_na = 0
    for card in cards:
        if "consensus-hist-chip" not in card and "Consensus Historical Record" not in card:
            missing_hist += 1
        if "h2h-face-chip" in card:
            face_h2h += 1
        for name in ("Grinder2", "Takedown"):
            m = re.search(
                rf'<div class="pc-name">\s*{name}\s*</div>\s*'
                r'<div class="pc-val"[^>]*>\s*([^<]+)',
                card,
                flags=re.I,
            )
            if not m:
                continue
            val = (m.group(1) or "").strip().lower()
            if val in {"n/a", "na", "—", "–", "-", ""}:
                others = 0
                for other in ("Edge", "XSharp", "Market Consensus", "Efficiency"):
                    om = re.search(
                        rf'<div class="pc-name">\s*{other}\s*</div>\s*'
                        r'<div class="pc-val"[^>]*>\s*([^<]+)',
                        card,
                        flags=re.I,
                    )
                    if not om:
                        continue
                    ov = (om.group(1) or "").strip().lower()
                    if ov and ov not in {"n/a", "na", "—", "–", "-"} and "%" in (om.group(1) or ""):
                        others += 1
                if others >= 2:
                    g2_na += 1
                    break
    if missing_hist:
        issues.append(
            f"NCAAF: {missing_hist}/{len(cards)} cards missing Consensus Historical "
            "Record on the face (not live Market Consensus %)"
        )
    if face_h2h:
        issues.append(
            f"NCAAF: {face_h2h}/{len(cards)} cards still show H2H Last 10 on the face "
            "— use Consensus Historical Record instead"
        )
    if g2_na:
        issues.append(
            f"NCAAF: {g2_na}/{len(cards)} cards show Grinder2/Takedown as N/A while "
            "other models have values"
        )
    for msg in compact_consensus_hist_face_issues(html, "NCAAF"):
        if "verbose Consensus" in msg:
            issues.append(msg)
    return issues


def model_performance_wl_pct_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when Model Performance big % does not match the W-L win rate.

    Catches ROI (~9%) shown where win rate for 108-89 (~55%) belongs.
    Applies to every sport that shows Flat Unit Tracking.
    """
    html = html or ""
    if "Model Performance" not in html or "Flat Unit" not in html:
        return []
    # Skip sports that still document unit ROI as the big %
    if re.search(
        r"Percentages are\s*<strong>\s*unit ROI\s*</strong>",
        html,
        flags=re.I,
    ):
        return []
    block_m = re.search(
        r"Model Performance \(Flat Unit Tracking\)([\s\S]{0,8000})</div>\s*</div>\s*<!--",
        html,
        flags=re.I,
    )
    block = block_m.group(1) if block_m else html
    issues: list[str] = []
    sport_u = (sport or "").strip().upper() or "results"
    for label in ("7 Days", "Season"):
        for m in re.finditer(
            rf"{re.escape(label)}</div>\s*<div[^>]*>\s*([0-9]+(?:\.[0-9]+)?)%\s*</div>\s*"
            r"<div[^>]*>\s*(\d+)-(\d+)-(\d+)",
            block,
            flags=re.I,
        ):
            shown = float(m.group(1))
            wins = int(m.group(2))
            losses = int(m.group(3))
            graded = wins + losses
            if graded <= 0:
                continue
            expected = round(wins / graded * 100, 1)
            if abs(shown - expected) > 1.5:
                issues.append(
                    f"{sport_u} Model Performance {label} shows {shown}% next to "
                    f"{wins}-{losses} (win rate is {expected}%)"
                )
    # Season Flat Unit W-L must match Season Performance tiles when both present
    sp = re.search(
        r"Season Performance[\s\S]{0,3500}?"
        r"Spread(?:\s*\([^)]+\))?</div>\s*"
        r"<div[^>]*>\s*[0-9.]+%</div>\s*"
        r"<div[^>]*>\s*(\d+)-(\d+)",
        html,
        flags=re.I,
    )
    fu = re.search(
        r"Model Performance \(Flat Unit Tracking\)[\s\S]{0,4000}?"
        r">\s*Spread\s*<[\s\S]{0,800}?"
        r"Season</div>\s*<div[^>]*>\s*[0-9.]+%</div>\s*"
        r"<div[^>]*>\s*(\d+)-(\d+)-\d+",
        html,
        flags=re.I,
    )
    if sp and fu and (sp.group(1), sp.group(2)) != (fu.group(1), fu.group(2)):
        issues.append(
            f"{sport_u} Flat Unit Season Spread {fu.group(1)}-{fu.group(2)} "
            f"does not match Season Performance Spread {sp.group(1)}-{sp.group(2)}"
        )
    return issues


def results_spread_ou_model_label_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when Last Night / Last 7 Spread or Over/Under tiles omit the model name."""
    html = html or ""
    if "daily-model" not in html:
        return []
    issues: list[str] = []
    sport_u = (sport or "").strip().upper() or "results"
    bare = re.findall(
        r'class="daily-model">\s*(Spread|Over/Under)\s*</div>',
        html,
        flags=re.I,
    )
    if bare:
        issues.append(
            f"{sport_u} results Spread/Over/Under tiles missing model name "
            f"(need Prediction Lab or XSharp) — found bare {sorted(set(bare))}"
        )
    return issues


def picks_missing_xsharp_line_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when picks cards show XSharp N/A in the odds table while other models have lines."""
    html = html or ""
    sport_u = (sport or "").strip().upper()
    if sport_u not in ("NCAAB", "NCAAW", "NBA", "WNBA"):
        return []
    if "data-pick-card" not in html and "val-xs" not in html:
        return []
    cards = re.split(r'(?=<div\b[^>]*\bdata-pick-card\b)', html, flags=re.I)
    missing = 0
    checked = 0
    for part in cards[1:]:
        checked += 1
        xs = re.search(r'<td class="val-xs">([^<]*)</td>', part, flags=re.I)
        pl = re.search(r'<td class="val-pl">([^<]*)</td>', part, flags=re.I)
        if not xs:
            continue
        xs_v = re.sub(r"\s+", " ", xs.group(1)).strip()
        pl_v = re.sub(r"\s+", " ", (pl.group(1) if pl else "")).strip()
        if xs_v in ("", "N/A", "—", "–", "-", "&mdash;", "&ndash;") and pl_v not in (
            "",
            "N/A",
            "—",
            "–",
            "-",
            "&mdash;",
            "&ndash;",
        ):
            missing += 1
    if missing:
        return [
            f"{sport_u} picks: {missing}/{checked} cards missing XSharp spread/total "
            "while Prediction Lab has a line"
        ]
    return []


def nfl_duplicate_h2h_issues(html: str) -> list[str]:
    return duplicate_h2h_issues(html, "NFL")


def nfl_preseason_results_issues(html: str) -> list[str]:
    """FAIL when NFL results still list August / preseason games."""
    html = html or ""
    if "nfl-results" not in html.lower() and "NFL Results" not in html:
        return []
    dates = set(re.findall(r'id="date-(20\d{2}-08-\d{2})"', html))
    dates.update(re.findall(r'data-date="(20\d{2}-08-\d{2})"', html))
    dates.update(re.findall(r'[?&]date=(20\d{2}-08-\d{2})', html))
    if dates:
        shown = ", ".join(sorted(dates)[:6])
        return [
            f"NFL results still include preseason date(s) {shown} "
            "— regular season only"
        ]
    return []


def nfl_spread_result_card_issues(html: str) -> list[str]:
    """FAIL when NFL results have a Spread tab but no ATS result cards."""
    html = html or ""
    if not re.search(r">\s*Spread\s*<", html):
        return []
    if "game-card" in html or "data-pick-card" in html or "nfl-ats-card" in html:
        return []
    if "Last Night's NFL Results" not in html and "Week by Week Results" not in html:
        return []
    return ["NFL Spread tab has no result cards showing whether the spread hit"]


def tennis_chart_same_as_cards_issues(cards_html: str, chart_html: str) -> list[str]:
    """FAIL when tennis results Cards ≠ shared 1vs1/UFC template.

    Cards = date-nav + Best Performing / LN·L7·Season / Consensus table +
    date-section result cards (normal shared card width).
    Chart = analytics only (no date-section match boards).
    """
    cards_html = cards_html or ""
    chart_html = chart_html or ""
    issues: list[str] = []
    if not cards_html or not chart_html:
        return ["Tennis cards or chart view did not load"]
    if cards_html == chart_html:
        return ["Tennis results chart view looks the same as cards"]

    def _has_href_toggle(html: str, *, chart: bool) -> bool:
        if 'aria-label="Results view"' not in html and "pl-view-toggle" not in html:
            return False
        if chart:
            return bool(
                re.search(
                    r'pl-view-btn[^>]*active[^>]*>\s*Chart\s*<|'
                    r'pl-view-btn active"[^>]*>\s*Chart',
                    html,
                    flags=re.I,
                )
            )
        return bool(
            re.search(
                r'pl-view-btn[^>]*active[^>]*>\s*Cards\s*<|'
                r'pl-view-btn active"[^>]*>\s*Cards',
                html,
                flags=re.I,
            )
        )

    if "setPicksView" in cards_html or "pvChartBtn" in cards_html:
        issues.append(
            "Tennis results Cards view has picks setPicksView controls "
            "(need href Cards|Chart like UFC)"
        )
    if "setPicksView" in chart_html or "pvChartBtn" in chart_html:
        issues.append(
            "Tennis results Chart view has picks setPicksView controls "
            "(need href Cards|Chart like UFC)"
        )
    if not _has_href_toggle(cards_html, chart=False):
        issues.append("Tennis Cards view missing active Cards|Chart href toggle")
    if not _has_href_toggle(chart_html, chart=True):
        issues.append("Tennis Chart view missing active Cards|Chart href toggle")

    # Cards must be analytics + date-section result cards (UFC Cards UI).
    if "date-nav" not in cards_html:
        issues.append(
            "Tennis Cards missing date-nav (shared 1vs1/UFC Cards template)"
        )
    if "date-section" not in cards_html or "date-header" not in cards_html:
        issues.append(
            "Tennis Cards missing date-section boards "
            "(shared 1vs1/UFC Cards template)"
        )
    if "Best Performing Model" not in cards_html and "Last Night" not in cards_html:
        issues.append(
            "Tennis Cards view missing results analytics "
            "(Best Performing / Last Night · Last 7 · Season)"
        )
    if "Consensus Based Betting Records" not in cards_html:
        issues.append("Tennis Cards view missing Consensus Based Betting Records")
    if "class=\"bucket\"" not in cards_html and "class='bucket'" not in cards_html:
        if "<table" not in cards_html or "Past 7 days" not in cards_html:
            issues.append(
                "Tennis Cards consensus is missing the Agreement / LN / 7d / 30d table"
            )
    cards_n = cards_html.count("data-pick-card") + cards_html.count("game-card-stack")
    if cards_n < 2:
        issues.append(
            "Tennis Cards view missing result cards in date-sections "
            "(shared 1vs1/UFC Cards template)"
        )
    # Chart must not be a Cards clone — no date-nav; must have Moneyline games table.
    if "date-nav" in chart_html and "tennis-chart-hide-cards" not in chart_html:
        issues.append(
            "Tennis Chart still has date-nav (Cards chrome) — "
            "Chart should match UFC chart UI"
        )
    if "Moneyline games" not in chart_html and 'id="ssr-finals"' not in chart_html:
        issues.append(
            "Tennis Chart missing Moneyline games results table at the bottom"
        )
    if re.search(r'class="date-section[^"]*visible', chart_html) and chart_html.count(
        "data-pick-card"
    ) > 5:
        if "tennis-chart-hide-cards" not in chart_html:
            issues.append(
                "Tennis Chart view still shows date-section match cards "
                "(should be tallies/consensus + Moneyline games, like UFC)"
            )
    if ML_CHART not in chart_html and "cons-bar" not in chart_html:
        issues.append("Tennis chart view has no results chart")
    if "Best Performing Model" not in chart_html and "Consensus Based" not in chart_html:
        issues.append("Tennis Chart view missing performance / consensus analytics")
    return issues


def tennis_picks_slate_issues(html: str) -> list[str]:
    """FAIL when tennis picks is an empty shell while the product expects a slate."""
    html = html or ""
    if not html:
        return ["Tennis picks page did not load"]
    issues: list[str] = []
    empty = "No upcoming Tennis matches" in html or "No upcoming tennis matches" in html
    n_cards = html.count("data-pick-card") + html.count("game-card-stack")
    if empty and n_cards < 1:
        issues.append(
            "Tennis picks shows empty slate (No upcoming matches) — "
            "check ESPN ATP/WTA sync"
        )
    if n_cards < 1 and "data-pick-card" not in html and not empty:
        issues.append("Tennis picks has no pick cards")
    return issues


def college_results_h2h_issues(html: str) -> list[str]:
    """FAIL when college results call every game a first meeting or leave H2H blank.

    H2H Last 10 is each team's last 3 finals, not whether the two teams have met.
    """
    html = html or ""
    vals = re.findall(
        r'H2H Last 10</span>\s*<span class="sf-val">([^<]*)',
        html,
        flags=re.I,
    )
    if len(vals) < 8:
        vals = re.findall(
            r'H2H Last 10</div>\s*<div class="line-chip-val">([^<]*)',
            html,
            flags=re.I,
        )
    if len(vals) < 8:
        return []
    first = dash = real = 0
    for raw in vals:
        v = re.sub(r"\s+", " ", raw or "").strip()
        if re.search(r"first meeting", v, flags=re.I):
            first += 1
        elif v in ("—", "–", "-", "", "&mdash;", "&ndash;"):
            dash += 1
        elif "·" in v or re.search(r"\d", v):
            real += 1
        else:
            dash += 1
    n = len(vals)
    if first >= max(8, int(n * 0.8)):
        return [
            f"H2H Last 10 says First meeting on {first}/{n} cards. "
            "That line is each team's last 3 games, not whether these two teams have played."
        ]
    if dash == n:
        return [
            f"H2H Last 10 is blank on all {n} cards. "
            "It should be each team's last 3 games."
        ]
    if real < max(8, int(n * 0.5)):
        return [
            f"H2H Last 10 has a last-3 line on only {real}/{n} cards "
            f"({first} First meeting, {dash} blank)."
        ]
    return []


def book_roi_window_issues(html: str) -> list[str]:
    """FAIL when Last Night / Last 7 graded a spread or total and hid book ROI.

    Season stays win-loss. Last Night and Last 7 show book ROI.
    """
    html = html or ""
    if "Last Night" not in html or "Book ROI for these games" in html:
        return []
    if not re.search(
        r"(?:Spread|Over/Under|O/U)[\s\S]{0,180}?\d+\s*[-–]\s*\d+",
        html,
        flags=re.I,
    ):
        return []
    return [
        "Last Night / Last 7 has a spread or total record and no Book ROI line."
    ]


def nhl_consensus_chip_issues(cards_html: list[str]) -> list[str]:
    """FAIL when NHL consensus chips are 0-0 while a real season record exists.

    ``5/6 (0-0)`` with no "all but" name is a missed lookup (the card's
    Market Consensus box was not counted). ``5/6 all but Edge (0-0)`` next
    to other real records can be a pattern that has not graded yet.
    """
    zeros = real = broken = named_zero = 0
    for html in cards_html or []:
        vals = re.findall(
            r"consensus-hist[\s\S]{0,400}?line-chip-val[^>]*>([^<]*)",
            html or "",
            flags=re.I,
        )
        for v in vals:
            text = (v or "").strip()
            if re.search(r"\(0-0(?:-\d+)?\)\s*$", text):
                zeros += 1
                if re.search(r"all but|split", text, flags=re.I):
                    named_zero += 1
                else:
                    broken += 1
            elif re.search(r"\(\d+-\d+", text):
                real += 1
    if zeros >= 1 and (real >= 1 or zeros >= 3):
        tail = f" while {real} card(s) have a real record" if real else ""
        why = (
            f" {broken} of those have no pattern name, so the season lookup missed"
            f" (Market Consensus was not matched)."
            if broken
            else f" {named_zero} name a real pattern with no graded games yet."
        )
        return [
            f"NHL Consensus Historical Record is 0-0 on {zeros} card(s){tail}.{why}"
        ]
    return []


def props_board_js_issues(js: str) -> list[str]:
    """FAIL when the props page invents Saved picks or drops the prop-type board."""
    js = js or ""
    issues: list[str] = []
    if "Saved picks" in js:
        issues.append('Props board still names a model "Saved picks".')
    if "Results by prop type" not in js:
        issues.append("Props results board is missing Results by prop type.")
    return issues


def footer_gap_css_issues(css: str) -> list[str]:
    """FAIL when research pages still reserve a tall empty band above the footer."""
    css = css or ""
    if re.search(r"min-height:\s*58vh", css):
        return [
            "Research layout still uses min-height 58vh, which leaves a white gap above the footer."
        ]
    return []


def blog_size_css_issues(css: str) -> list[str]:
    """FAIL when the blog cards are still the old small scroller."""
    css = css or ""
    if "blog" not in css.lower() and "960px" not in css and "1344px" not in css:
        return []
    if "960px" in css and "1344px" not in css:
        return ["Blog cards are still the old 960px scroller. They were enlarged."]
    return []


def performance_roi_issues(html: str) -> list[str]:
    """FAIL when Model Performance shows a record table and no ROI."""
    html = html or ""
    if "Model Performance" not in html and "performance" not in html.lower():
        return []
    if not re.search(r"\d+\s*[-–]\s*\d+", html):
        return []
    if not re.search(r"\bROI\b", html):
        return ["Model Performance shows a record and no ROI."]
    return []


def results_math_issues(
    html: str, cards_html: str | None = None, sport: str = ""
) -> list[str]:
    """2/4 chart vs cards, Past 7 dropping last night, empty spread/totals,
    blank G2/TD/Efficiency tallies, 0-0 last-night charts on a graded slate,
    and Last Night date mismatches across moneyline / spread / totals."""
    html = html or ""
    sport_u = (sport or "").strip().upper()
    is_nfl = sport_u == "NFL" or bool(
        re.search(
            r'rel=["\']canonical["\'][^>]+/nfl-results|Last Night\'s NFL Results|'
            r'class="sport-nfl"|nfl-results-chart|/nfl-results\b',
            html,
            flags=re.I,
        )
    )
    issues = empty_market_chart_issues(html)
    issues.extend(blank_moneyline_model_issues(html))
    issues.extend(last_night_window_mismatch_issues(html))
    issues.extend(consensus_empty_vs_tally_issues(html))
    issues.extend(pl_vs_books_empty_vs_tally_issues(html))
    issues.extend(pl_vs_books_partition_issues(html))
    issues.extend(
        six_model_consensus_from_cards_issues(
            html, cards_html, sport_u or ("NFL" if is_nfl else "")
        )
    )
    issues.extend(best_performing_today_issues(html))
    issues.extend(empty_last_night_spread_tally_issues(html))
    if is_nfl:
        issues.extend(nfl_missing_efficiency_issues(html))
        issues.extend(nfl_stale_season_perf_issues(html))
    if "Consensus Based Betting Records" not in html and "PL vs Market" not in html:
        return issues
    try:
        from team_results_charts import four_model_chart_mismatches
    except Exception:
        return issues
    issues.extend(four_model_chart_mismatches(html, cards_html))
    return issues


def efficiency_copied_na_issues(html: str) -> list[str]:
    """FAIL when Efficiency shows another model's % but the side is still N/A."""
    html = html or ""
    n = 0
    for box in re.findall(
        r'<div class="pc-name">\s*Efficiency\s*</div>[\s\S]*?</div>\s*</div>',
        html,
        flags=re.I,
    ):
        val_m = re.search(r'class="pc-val"[^>]*>\s*([^<]+)', box, flags=re.I)
        side_m = re.search(r'class="pc-side[^"]*"[^>]*>\s*([^<]+)', box, flags=re.I)
        val = (val_m.group(1) if val_m else "").strip()
        side = (side_m.group(1) if side_m else "").strip()
        if re.fullmatch(r"\d+(?:\.\d+)?%", val) and side.upper() == "N/A":
            n += 1
    if n:
        return [f"Efficiency shows a copied % with N/A side on {n} card(s)"]
    return []


def picks_chart_view_css_issues(html: str) -> list[str]:
    """FAIL when Chart on the predictions page cannot hide the card grid."""
    html = html or ""
    if "pvChartBtn" not in html and "setPicksView" not in html:
        return []
    block = re.search(
        r'<style id="pl-two-card-row">([\s\S]*?)</style>',
        html,
        flags=re.I,
    )
    if not block:
        return []
    css = block.group(1)
    if "display:grid" not in css.replace(" ", ""):
        return []
    compact = re.sub(r"\s+", "", css)
    if "chart-mode.games-grid{display:none" in compact or "chart-mode .games-grid{display:none" in compact:
        return []
    return [
        "Predictions Chart view still shows the card grid "
        "(the 2-column layout overrides Chart)"
    ]


def predictions_share_image_issues(
    html: str,
    image_bytes: bytes | None,
    status: int,
    content_type: str = "",
) -> list[str]:
    """FAIL when the bottom predictions image is missing or has no picks drawn."""
    html = html or ""
    if "social-export-wrap" not in html and "Predictions Image" not in html:
        return ["Predictions page is missing the bottom predictions image"]
    if status != 200 or "image" not in (content_type or "").lower():
        return [
            f"Predictions image did not load (HTTP {status}) — nothing is displayed on it"
        ]
    data = image_bytes or b""
    if len(data) < 8000:
        return ["Predictions image is blank — no picks are drawn on it"]
    try:
        import io

        from PIL import Image

        im = Image.open(io.BytesIO(data)).convert("RGB")
        w, h = im.size
        if w < 200 or h < 200:
            return ["Predictions image is blank — no picks are drawn on it"]
        crop = im.crop((30, int(h * 0.16), w - 30, int(h * 0.88)))
        dark = 0
        step = 6
        pixels = crop.getdata()
        for i in range(0, len(pixels), step):
            r, g, b = pixels[i]
            if r < 90 and g < 100 and b < 120:
                dark += 1
        if dark < 40:
            return ["Predictions image has no picks drawn on it"]
        # A header bar can supply the dark pixels above. The middle of a
        # blank card is one flat color.
        mid = im.crop((int(w * 0.15), int(h * 0.35), int(w * 0.85), int(h * 0.75)))
        sample = list(mid.getdata())[::12]
        if len(sample) >= 20:
            avg = tuple(sum(px[i] for px in sample) / len(sample) for i in range(3))
            spread = 0
            for r, g, b in sample:
                spread += abs(r - avg[0]) + abs(g - avg[1]) + abs(b - avg[2])
            if spread / len(sample) < 12:
                return ["Predictions image is blank — the middle of the card has no picks"]
    except Exception:
        return ["Predictions image could not be read, so a blank card would pass"]
    return []


def share_ad_card_issues(html: str, min_picks: int = 2) -> list[str]:
    """FAIL when the bottom advertising / share card is missing or has <2 picks."""
    if react_shell(html):
        return []
    html = html or ""
    if "social-export-wrap" not in html:
        return ["Picks page missing bottom share / advertising card"]
    m = re.search(r'data-share-picks="(\d+)"', html)
    if not m:
        return ["Share card does not report how many picks it drew"]
    n = int(m.group(1))
    on_page = len(re.findall(r'<div\b[^>]*\bdata-pick-card\b', html, flags=re.I))
    if n < min_picks and not (on_page == n and on_page >= 1):
        return [f"Share card has {n} pick(s); need at least {min_picks}"]
    return []


def team_chart_sou_table_issues(html: str, market: str, sport: str = "") -> list[str]:
    """FAIL when Spread/Totals still show the moneyline table or omit line compare."""
    if (sport or "").strip().lower() in _ML_ONLY_LINE_SPORTS:
        return []
    html = html or ""
    market = (market or "").lower()
    if market not in ("spread", "totals"):
        return []
    issues: list[str] = []
    ssr = re.search(
        r'id="ssr-finals"[^>]*data-ssr-market="([^"]+)"', html, flags=re.I
    )
    ssr_m = (ssr.group(1) if ssr else "").lower()
    if ssr_m == "moneyline" or (
        "Moneyline games" in html and "Edge pick" in html and ssr_m != market
    ):
        issues.append(f"{market} chart still showing the moneyline Edge pick table")
    if not re.search(r">\s*(?:Books?|Market)\s*<", html, flags=re.I):
        issues.append(f"{market} chart missing Market line column")
    if not re.search(r"Actual vs lines|Act \d", html, flags=re.I):
        issues.append(
            f"{market} chart does not compare actual score to books / PL lines"
        )
    return issues


def best_performing_width_issues(html: str) -> list[str]:
    """FAIL when Best Performing Model is not stretched to the tally row width."""
    html = html or ""
    if "Best Performing Model" not in html:
        return []
    if "ncaaf-chart-best-width" in html or "mlb-chart-best-width" in html:
        return []
    if re.search(
        r"section\.pl-analytics\s+\.tally-grid\s*\{[^}]*width\s*:\s*100%",
        html,
        flags=re.I,
    ):
        return []
    return ["Best Performing Model box is not as wide as the other tally boxes"]


def ncaaf_chart_api_issues(payload: dict | None) -> list[str]:
    return team_chart_api_issues(payload, "ncaaf")


def picks_pagespeed_a11y_issues(html: str, sport: str | None = None) -> list[str]:
    """PageSpeed / a11y misses on picks pages (generic; enforce via PSI_ENFORCE_SPORTS).

    Mirrors PSI reports so the site checker catches regressions without re-running
    PageSpeed Insights on every sport. Logo /100/ is enforced for sports listed in
    qa.contract_auditors.LOGO_CARD_SIZE_BY_SPORT (currently MLB).
    """
    html = html or ""
    sport_u = (sport or "").strip().upper()
    issues: list[str] = []

    if not re.search(r"<html\b[^>]*\blang\s*=", html, flags=re.I):
        issues.append("html missing lang attribute")

    if not re.search(r"<main\b", html, flags=re.I) and not re.search(
        r'\brole=["\']main["\']', html, flags=re.I
    ):
        issues.append("document missing main landmark")

    if not re.search(r'<nav\b|role=["\']navigation["\']|hamburger|pl2-nav', html, flags=re.I):
        issues.append("no navigation landmark/hamburger found")

    # Cards|Chart tablist must have role=tab children + aria-selected on active
    if re.search(r'role=["\']tablist["\']', html, flags=re.I):
        if not re.search(r'<button\b[^>]*\brole=["\']tab["\']', html, flags=re.I):
            issues.append("Cards|Chart tablist missing role=tab on buttons")
        if not re.search(r'\baria-selected=["\']true["\']', html, flags=re.I):
            issues.append("Cards|Chart tabs missing aria-selected=true on active tab")

    # Share link needs a discernible name
    for m in re.finditer(
        r'<a\b([^>]*\bclass="[^"]*\bsocial-image-link\b[^"]*"[^>]*)>',
        html,
        flags=re.I,
    ):
        attrs = m.group(1)
        has_aria = bool(re.search(r"\baria-label\s*=", attrs, flags=re.I))
        start = m.end()
        chunk = html[start : start + 400]
        img_alt = re.search(r'<img\b[^>]*\balt="([^"]*)"', chunk, flags=re.I)
        alt_ok = bool(img_alt and img_alt.group(1).strip())
        if not has_aria and not alt_ok:
            issues.append("social-image-link missing discernible name (aria-label or img alt)")
            break

    # Oversized ESPN logos when sport expects /100/
    try:
        from contract_auditors import LOGO_CARD_SIZE_BY_SPORT, logo_size_issues
        issues.extend(logo_size_issues(html, sport_u))
    except Exception:
        if sport_u == "MLB":
            big = re.findall(
                r"https://a\.espncdn\.com/i/teamlogos/mlb/500/[a-z0-9]+\.png",
                html,
                flags=re.I,
            )
            if big:
                issues.append(
                    f"MLB team logos still using /500/ ({len(big)} URLs); use /100/ for card faces"
                )

    # Share preview downscale (all sports once wrap exists)
    for m in re.finditer(
        r'<img\b[^>]*src="([^"]*/share/predictions/[^"]+)"[^>]*>',
        html,
        flags=re.I,
    ):
        src = m.group(1)
        if "w=" not in src:
            issues.append("share preview image missing ?w= downscale param")
        break

    # Sync Google Ads / GA tag must not block in <head>
    if re.search(
        r'<script\b[^>]*src="https://www\.googletagmanager\.com/gtag/js\?id=(?:AW-|G-)',
        html,
        flags=re.I,
    ):
        issues.append(
            "gtag.js loaded as script src in HTML; defer after load/idle (do not remove tag)"
        )

    # Chart CSS should not be render-blocking on cards-first picks pages
    for href in ("mlb-picks-chart.css", "picks-chart.css", "pl-info-tips.css"):
        for m in re.finditer(
            rf'<link\b[^>]*href="[^"]*{re.escape(href)}[^"]*"[^>]*>',
            html,
            flags=re.I,
        ):
            tag = m.group(0)
            if 'media="print"' not in tag.lower() and "onload=" not in tag.lower():
                issues.append(f"render-blocking stylesheet: {href}")
            break

    return issues


_ASR_SPORT_ALIASES = {
    "nhl": "NHL",
    "nba": "NBA",
    "mlb": "MLB",
    "nfl": "NFL",
    "ncaab": "NCAAB",
    "ncaa basketball": "NCAAB",
    "ncaaw": "NCAAW",
    "ncaa women's basketball": "NCAAW",
    "ncaa womens basketball": "NCAAW",
    "ncaaf": "NCAAF",
    "ncaa football": "NCAAF",
    "wnba": "WNBA",
    "soccer": "SOCCER",
}
_ASR_DASHBOARD = frozenset(_ASR_SPORT_ALIASES.values())
_ASR_ML_MODELS = (
    "Grinder2",
    "Takedown",
    "Edge",
    "XSharp",
    "Market Consensus",
    "Efficiency",
)
_ASR_ML_ONLY = frozenset({"TENNIS", "UFC", "GOLF"})


def _asr_norm_sport(name: str) -> str:
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", name or ""))
    text = re.sub(r"['’]", "", text)
    text = re.sub(r"[^\w\s]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip().lower()
    if text in _ASR_SPORT_ALIASES:
        return _ASR_SPORT_ALIASES[text]
    for key, sport in _ASR_SPORT_ALIASES.items():
        if key in text:
            return sport
    return text.upper()


def parse_all_sports_results(html: str) -> dict[str, dict]:
    """Sport → {ml, spread, ou} records from /all-sports-results."""
    html = html or ""
    out: dict[str, dict] = {}
    if "All Sports Prediction Results" not in html and "asr-table" not in html:
        return out

    def _section(title: str) -> str:
        m = re.search(
            rf"<h2>\s*{re.escape(title)}\s*</h2>([\s\S]{{0,80000}}?)</table>",
            html,
            flags=re.I,
        )
        return (m.group(0) if m else "")

    def _cells(block: str) -> list[tuple[str, list[tuple[int, int, float | None]]]]:
        rows = []
        for tr in re.findall(r"<tr>([\s\S]*?)</tr>", block, flags=re.I):
            link = re.search(
                r'class="sport-link"[^>]*>([\s\S]*?)</a>', tr, flags=re.I
            )
            if not link:
                continue
            sport = _asr_norm_sport(link.group(1))
            recs: list[tuple[int, int, float | None]] = []
            tds = re.findall(r"<td>([\s\S]*?)</td>", tr, flags=re.I)
            for td in tds[1:]:
                pct_m = re.search(r'class="asr-pct">\s*([\d.]+)\s*%', td, flags=re.I)
                rec_m = re.search(r'class="asr-rec">\s*(\d+)\s*-\s*(\d+)', td, flags=re.I)
                if rec_m:
                    pct = float(pct_m.group(1)) if pct_m else None
                    recs.append((int(rec_m.group(1)), int(rec_m.group(2)), pct))
                else:
                    recs.append((-1, -1, None))
            rows.append((sport, recs))
        return rows

    for sport, recs in _cells(_section("Moneyline")):
        row = out.setdefault(sport, {"ml": {}, "spread": {}, "ou": {}})
        for name, rec in zip(_ASR_ML_MODELS, recs):
            if rec[0] >= 0:
                row["ml"][name] = rec
    for sport, recs in _cells(_section("Spread vs book")):
        row = out.setdefault(sport, {"ml": {}, "spread": {}, "ou": {}})
        for name, rec in zip(("XSharp", "PL"), recs):
            if rec[0] >= 0:
                row["spread"][name] = rec
    for sport, recs in _cells(_section("Over / Under vs book")):
        row = out.setdefault(sport, {"ml": {}, "spread": {}, "ou": {}})
        for name, rec in zip(("XSharp", "PL"), recs):
            if rec[0] >= 0:
                row["ou"][name] = rec
    return out


def _season_ml_from_results(html: str) -> dict[str, tuple[int, int]]:
    """Season moneyline W-L by model from /{sport}-results tally boards."""
    found: dict[str, tuple[int, int]] = {}
    text = _plain_results_text(html)
    for label, chunk in _tally_sections(text):
        if not re.search(r"Season|Moneyline Accuracy", label, flags=re.I):
            continue
        for name, pair in _models_in_tally_chunk(chunk).items():
            a, b = pair
            rec = a if _has_wl_rec(a) else b
            parts = _wl_parts(rec)
            if parts:
                found[name] = (parts[0], parts[1])
    return found


def _card_grade_vs_score_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when a results card checkmark does not match the final score."""
    html = html or ""
    wrong = 0
    checked = 0
    parts = re.split(r'(<div class="game-card\b[^"]*"[^>]*>)', html, flags=re.I)
    idx = 1
    while idx < len(parts):
        open_tag = parts[idx]
        body = parts[idx + 1] if idx + 1 < len(parts) else ""
        idx += 2
        stack = open_tag + body[:20000]
        scores = re.findall(r'class="(?:card-)?final-score[^"]*">\s*(\d+)', stack)
        if len(scores) < 2:
            hs = re.search(r'data-home-score="(\d+)"', stack)
            as_ = re.search(r'data-away-score="(\d+)"', stack)
            if hs and as_:
                scores = [as_.group(1), hs.group(1)]
        if len(scores) < 2:
            continue
        try:
            away_s, home_s = int(scores[0]), int(scores[1])
        except ValueError:
            continue
        if away_s == home_s:
            continue
        home_won = home_s > away_s
        for box in re.findall(
            r'<div class="pc-box[^"]*">([\s\S]*?)</div>\s*</div>',
            stack,
            flags=re.I,
        ):
            mark = "✅" if "✅" in box else ("❌" if "❌" in box else "")
            if not mark:
                continue
            side = re.search(r'class="pc-side\s+(home|away)"', box, flags=re.I)
            if not side:
                continue
            picked_home = side.group(1).lower() == "home"
            correct = picked_home == home_won
            checked += 1
            if mark == "✅" and not correct:
                wrong += 1
            if mark == "❌" and correct:
                wrong += 1
    if checked < 3:
        return []
    if wrong:
        label = (sport or "Results").strip() or "Results"
        return [
            f"{label}: {wrong}/{checked} graded model boxes do not match the final score"
        ]
    return []


def all_sports_results_issues(
    asr_html: str,
    sport: str = "",
    results_html: str = "",
) -> list[str]:
    """FAIL when /all-sports-results is missing, mis-math'd, or not the live season.

    Also fail when results-card checkmarks disagree with the posted final score.
    Tennis / UFC / Golf have no spread or totals on this page.
    """
    html = asr_html or ""
    sport_u = (sport or "").strip().upper()
    issues: list[str] = []
    if "All Sports Prediction Results" not in html and "All Sports Results" not in html:
        return ["All Sports Prediction Results page is missing its title"]
    if "Moneyline" not in html:
        issues.append("All Sports Results missing the Moneyline table")
    if sport_u not in _ASR_ML_ONLY:
        if not re.search(r"Spread vs book", html, flags=re.I):
            issues.append("All Sports Results missing Spread vs book")
        if not re.search(r"Over\s*/\s*Under vs book", html, flags=re.I):
            issues.append("All Sports Results missing Over / Under vs book")
    parsed = parse_all_sports_results(html)
    if sport_u in _ASR_DASHBOARD:
        row = parsed.get(sport_u)
        if not row or not row.get("ml"):
            issues.append(f"All Sports Results has no Moneyline row for {sport_u}")
        else:
            for name, (w, l, pct) in row["ml"].items():
                n = w + l
                if n < 5 or pct is None:
                    continue
                calc = round(100.0 * w / n, 1)
                if abs(calc - pct) > 1.0:
                    issues.append(
                        f"All Sports Results {sport_u} {name} shows {pct}% "
                        f"for {w}-{l} ({calc}%)"
                    )
            if sport_u not in _ASR_ML_ONLY:
                for market in ("spread", "ou"):
                    for name, (w, l, pct) in (row.get(market) or {}).items():
                        n = w + l
                        if n < 5 or pct is None:
                            continue
                        calc = round(100.0 * w / n, 1)
                        if abs(calc - pct) > 1.0:
                            label = "Spread" if market == "spread" else "Totals"
                            issues.append(
                                f"All Sports Results {sport_u} {label} {name} "
                                f"shows {pct}% for {w}-{l} ({calc}%)"
                            )
            live = _season_ml_from_results(results_html or "")
            for name, (aw, al, _p) in row["ml"].items():
                if name not in live:
                    continue
                lw, ll = live[name]
                an, ln = aw + al, lw + ll
                if an < 8 or ln < 8:
                    continue
                if an > ln * 2 or ln > an * 2:
                    issues.append(
                        f"All Sports Results {sport_u} {name} is {aw}-{al} "
                        f"({an} games) but /{sport_u.lower()}-results Season "
                        f"is {lw}-{ll} ({ln} games) — not the same slate"
                    )
                elif aw != lw or al != ll:
                    issues.append(
                        f"All Sports Results {sport_u} {name} is {aw}-{al}; "
                        f"Season board grades {lw}-{ll}"
                    )
    issues.extend(_card_grade_vs_score_issues(results_html or "", sport_u))
    return issues

_PERF_ALL_SPORTS = (
    "NBA",
    "NHL",
    "MLB",
    "NFL",
    "NCAAB",
    "NCAAF",
    "NCAAW",
    "WNBA",
    "CFL",
    "SOCCER",
    "TENNIS",
    "UFC",
    "GOLF",
)
_PERF_CORE_MODELS = (
    "Grinder2",
    "Takedown",
    "Edge",
    "XSharp",
    "Market Consensus",
)


def picks_recent_results_issues(html: str) -> list[str]:
    """FAIL when picks is missing Last Night / Last 7 / Last 30 above the explainer."""
    if react_shell(html):
        return []
    html = html or ""
    if "How These AI Picks Are Generated" not in html and "seo-picks-footer" not in html:
        if "data-pick-card" not in html and "pick-card" not in html:
            if "golf-board" not in html:
                return []
    issues: list[str] = []
    if 'id="picks-recent-results"' not in html or "picks-recent-grid" not in html:
        issues.append(
            "Picks page missing Last Night / Last 7 / Last 30 above "
            "How These AI Picks Are Generated"
        )
        return issues
    for label in ("Last Night", "Last 7 days", "Last 30 days"):
        if label not in html:
            issues.append(f"Picks recent-results strip missing {label}")
    markets = ("Moneyline", "Spread", "Totals")
    if re.search(r'data-league="(?:TENNIS|UFC)"', html) or "golf-board" in html:
        # Tennis, UFC, and golf grade moneyline picks only.
        markets = ("Moneyline",)
    for market in markets:
        if market not in html:
            issues.append(f"Picks recent-results strip missing {market} grades")
    for m in re.finditer(
        r"<h4 class=\"picks-recent-mkt\">(Spread|Totals)</h4>\s*"
        r"<table><tbody>([\s\S]*?)</tbody></table>",
        html,
        flags=re.I,
    ):
        body = m.group(2)
        pl = re.search(r"<th>Prediction Lab</th><td>([^<]+)</td>", body, flags=re.I)
        xs = re.search(r"<th>XSharp</th><td>([^<]+)</td>", body, flags=re.I)
        pl_v = (pl.group(1) if pl else "").strip()
        xs_v = (xs.group(1) if xs else "").strip()
        if xs_v and xs_v not in {"—", "-", "N/A"} and re.search(r"\d+-\d+", xs_v):
            if not pl_v or pl_v in {"—", "-", "N/A"} or not re.search(r"\d+-\d+", pl_v):
                issues.append(
                    f"Picks recent-results {m.group(1)} is missing Prediction Lab "
                    "while XSharp has a graded record"
                )
    return issues


def performance_page_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when /performance is thin, paywalled, or team cards omit models."""
    html = html or ""
    issues: list[str] = []
    if "/plans" in html and "Model Performance" not in html:
        return ["Model Performance redirected to plans / paywall"]
    if "Model Performance" not in html:
        return ["Model Performance page is missing its title"]
    if react_shell(html):
        return []
    missing = [s for s in _PERF_ALL_SPORTS if not re.search(rf'value="{s}"', html)]
    if missing:
        issues.append("Model Performance sport list missing " + ", ".join(missing))
    if re.search(r">\s*(?:45-49%|40-44%|<20%)\s*<", html):
        issues.append(
            "Model Performance still shows sub-50% confidence buckets "
            "(pick-side confidence is always 50%+)"
        )
    cards = re.findall(
        r'<div class="team-card">([\s\S]*?)</table>\s*</div>',
        html,
        flags=re.I,
    )
    sport_u = (sport or "").strip().upper()
    if sport_u and not cards:
        issues.append(f"Model Performance has no team cards for {sport_u}")
        return issues
    empty_core = 0
    checked = 0
    for card in cards[:40]:
        checked += 1
        present = []
        missing_m = []
        for name in _PERF_CORE_MODELS:
            m = re.search(
                rf"<td>\s*{re.escape(name)}\s*</td>\s*<td>([^<]+)</td>",
                card,
                flags=re.I,
            )
            rec = (m.group(1) if m else "").strip()
            if rec and rec not in {"—", "&mdash;", "-", "0"} and re.search(r"\d+-\d+", rec):
                present.append(name)
            else:
                missing_m.append(name)
        if len(present) <= 2 and len(missing_m) >= 3:
            empty_core += 1
    if checked and empty_core == checked:
        issues.append(
            "Team Model Performance only fills XSharp/Efficiency — "
            "Grinder2, Takedown, Edge, and Market Consensus are 0"
        )
    elif checked and empty_core > max(2, checked // 3):
        issues.append(
            f"Team Model Performance: {empty_core}/{checked} team cards "
            "are missing most model records"
        )
    return issues



def _pagespeed_tabs_ok(html: str) -> bool:
    """role=tab must sit inside a still-open role=tablist."""
    for match in re.finditer(r"\brole=[\"']tab[\"']", html, flags=re.I):
        window = html[max(0, match.start() - 5000) : match.start()]
        low = window.lower()
        open_at = max(low.rfind('role="tablist"'), low.rfind("role='tablist'"))
        if open_at < 0:
            return False
        if re.search(r"</(?:nav|div|ul)\s*>", window[open_at:], flags=re.I):
            return False
    return True


def pagespeed_insight_issues(html: str) -> list[str]:
    """Audits from the PageSpeed report for /nhl-results (Lighthouse 13, mobile).

    Scored misses in that report: tab parent, #00C076 contrast, no main
    landmark, and Agentic Browsing (the same tab parent). Also the insights
    named in the report: render-blocking chrome CSS, unused font preconnect,
    gtag.js in the first HTML, and the SEO tags that scored 100 when present.

    Lab Slow 4G numbers are not re-measured here. Budgets named on a pass
    are FCP ≤ 1.8s, LCP ≤ 2.5s, TBT ≤ 200ms, CLS ≤ 0.1, Speed Index ≤ 3.4s.
    The desktop golf report also fails full-size headshot files. CSP, HSTS,
    COOP, and Trusted Types are response headers and are checked separately.
    """
    html = html or ""
    if "<html" not in html.lower():
        return ["PageSpeed: response is not an HTML document"]
    issues: list[str] = []
    if not react_shell(html) and not re.search(r"<main\b", html, flags=re.I):
        issues.append("accessibility: document has no <main> landmark")
    if re.search(r"\brole=[\"']tab[\"']", html, flags=re.I) and not _pagespeed_tabs_ok(html):
        issues.append(
            "accessibility: role=tab is not inside role=tablist "
            "(Moneyline, Spread, Totals). Agentic Browsing fails on the same markup"
        )
    if re.search(r"#00[Cc]076", html):
        issues.append(
            "accessibility: #00C076 on white is about 2.4:1 (needs 4.5:1)"
        )
    blocking: list[str] = []
    for name in ("picks-nav-overrides.css", "research-theme.css"):
        for match in re.finditer(rf"<link\b[^>]*{re.escape(name)}[^>]*>", html, flags=re.I):
            tag = match.group(0).lower()
            if "stylesheet" in tag and "onload=" not in tag and "media=\"print\"" not in tag:
                blocking.append(name)
                break
    if blocking:
        issues.append("performance: render-blocking CSS " + ", ".join(blocking))
    has_preconnect = re.search(
        r"<link\b[^>]*(?:rel=[\"']preconnect[\"'][^>]*fonts\.(?:googleapis|gstatic)\.com|"
        r"fonts\.(?:googleapis|gstatic)\.com[^>]*rel=[\"']preconnect[\"'])",
        html,
        flags=re.I,
    )
    if has_preconnect and "fonts.googleapis.com/css" not in html:
        issues.append(
            "performance: unused preconnect to fonts.googleapis.com / fonts.gstatic.com"
        )
    has_google_tag = (
        "googletagmanager.com" in html
        or "G-R4XM0WKTGG" in html
        or "AW-183" in html
        or "gtag(" in html
    )
    if not has_google_tag:
        issues.append("performance: Google tag is missing from this page")
    if not re.search(r"<title>\s*[^<]{3,}\s*</title>", html, flags=re.I):
        issues.append("SEO: missing title")
    if not re.search(
        r"<meta\b[^>]*name=[\"']description[\"'][^>]*content=[\"'][^\"']+",
        html,
        flags=re.I,
    ):
        issues.append("SEO: missing meta description")
    if not re.search(r"<html\b[^>]*\blang=", html, flags=re.I):
        issues.append("SEO: html element is missing lang")
    if not react_shell(html) and "application/ld+json" not in html:
        issues.append("SEO: structured data missing")
    if not re.search(r"<link\b[^>]*rel=[\"']canonical[\"']", html, flags=re.I):
        issues.append("SEO: canonical link missing")
    return issues


# Sports that stamp Kalshi chips on pick cards (not Golf volume board / CFL).
KALSHI_PICK_CARD_SPORTS = frozenset({
    "NBA", "NHL", "NCAAB", "NCAAW", "NFL", "NCAAF",
    "SOCCER", "TENNIS", "UFC", "WNBA", "MLB",
})


def _parse_kalshi_pct(raw: str) -> float | None:
    text = re.sub(r"<[^>]+>", "", raw or "").strip()
    if not text or text in {"—", "–", "-", "N/A", "NA"}:
        return None
    m = re.match(r"^(\d+(?:\.\d+)?)\s*%?$", text)
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def _parse_kalshi_count(raw: str) -> int | None:
    text = re.sub(r"<[^>]+>", "", raw or "").strip()
    if not text or text in {"—", "–", "-", "N/A", "NA"}:
        return None
    digits = re.sub(r"[^\d]", "", text)
    if not digits:
        return None
    try:
        return int(digits)
    except ValueError:
        return None


def kalshi_card_number_issues(html: str, sport: str = "") -> list[str]:
    """FAIL when a Kalshi chip shows impossible percents / volumes.

    - Side % that are not a dash must be in 0..100
    - When both sides have %, they must sum to ~100 (±2)
    - Vol / Total Volume / Open Interest that are not a dash must be integers
    Does not invent chips when Kalshi has no market for a matchup.
    """
    if not html or "kalshi-chip" not in html:
        return []
    sport_u = (sport or "").strip().upper()
    if sport_u and sport_u not in KALSHI_PICK_CARD_SPORTS:
        return []
    issues: list[str] = []
    # Split on chip open tags — nested-div regex is unreliable for this markup.
    parts = re.split(r'(?=<div class="kalshi-chip\b)', html, flags=re.I)
    chips = [c[:3000] for c in parts[1:] if re.match(r'<div class="kalshi-chip\b', c, flags=re.I)]
    bad_pct = 0
    bad_sum = 0
    bad_vol = 0
    checked = 0
    for chip in chips:
        checked += 1
        pcts = re.findall(
            r'class="kalshi-side-pct[^"]*"[^>]*>([\s\S]*?)</div>',
            chip,
            flags=re.I,
        )
        nums: list[float] = []
        for raw in pcts[:2]:
            val = _parse_kalshi_pct(raw)
            text = re.sub(r"<[^>]+>", "", raw or "").strip()
            if text in {"—", "–", "-", "N/A", "NA", ""}:
                continue
            if val is None or val < 0 or val > 100:
                bad_pct += 1
            else:
                nums.append(val)
        if len(nums) == 2 and abs(nums[0] + nums[1] - 100.0) > 2.05:
            bad_sum += 1
        for raw in re.findall(
            r'(?:kalshi-side-vol|kalshi-stat-val)[^>]*>([\s\S]*?)</div>',
            chip,
            flags=re.I,
        ):
            text = re.sub(r"<[^>]+>", "", raw or "").strip()
            text = re.sub(r"^Vol:\s*", "", text, flags=re.I).strip()
            if text in {"—", "–", "-", "N/A", "NA", "", "contracts"}:
                continue
            if _parse_kalshi_count(text) is None:
                bad_vol += 1
    label = sport_u or "page"
    if bad_pct:
        issues.append(
            f"{label}: {bad_pct} Kalshi side % value(s) are not a number in 0–100"
        )
    if bad_sum:
        issues.append(
            f"{label}: {bad_sum} Kalshi chip(s) have side % that do not sum to ~100"
        )
    if bad_vol:
        issues.append(
            f"{label}: {bad_vol} Kalshi volume / open-interest value(s) are not numeric"
        )
    if checked == 0 and "kalshi-chip" in html:
        issues.append(f"{label}: Kalshi chip markup present but could not be parsed")
    return issues


def kalshi_picks_coverage_issues(html: str, sport: str = "") -> list[str]:
    """Issues when upcoming pick cards have zero Kalshi chips but the board has markets.

    Only fires when Kalshi currently lists open games for that sport and the
    picks page has upcoming cards with no kalshi-chip at all.
    """
    sport_u = (sport or "").strip().upper()
    if sport_u not in KALSHI_PICK_CARD_SPORTS:
        return []
    if not html or "data-pick-card" not in html:
        return []
    if "kalshi-chip" in html:
        return []
    # Off-season / empty slate: nothing to stamp.
    if "No predictions available" in html or "is in the off-season" in html:
        return []
    try:
        from kalshi_nba.board import get_board
        board = get_board(sport=sport_u)
        games = board.get("games") or []
    except Exception:
        return []
    if not games:
        return []
    upcoming = html.count("data-pick-card")
    if upcoming < 1:
        return []
    return [
        f"{sport_u}: {upcoming} pick card(s) but 0 Kalshi chips while Kalshi lists "
        f"{len(games)} open game market(s)"
    ]
