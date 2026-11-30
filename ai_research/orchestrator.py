"""Intent → tool plan → execute → evidence report (no LLM)."""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any

from . import report as report_mod
from . import store
from . import tools

MAX_STEPS = 28
WALL_CLOCK_SEC = 120.0

INTENTS = (
    "today",
    "matchup",
    "agreement",
    "kalshi_vs_pl",
    "market_move",
    "performance",
    "site_checks",
    "site_checker",
    "history",
)


def parse_intent(message: str | None, explicit: str | None = None) -> tuple[str, dict[str, Any]]:
    """Map chat / button to an intent + args."""
    if explicit and explicit.strip() in INTENTS:
        intent = explicit.strip()
    else:
        text = (message or "").strip().lower()
        intent = "today"
        if re.search(r"\b(history|past report)\b", text):
            intent = "history"
        elif re.search(
            r"\b(site checker|full (site )?audit|qa audit|--quick|--full)\b",
            text,
        ):
            intent = "site_checker"
        elif re.search(r"\b(site check|checker|page error|find error|qa|broken page)\b", text):
            intent = "site_checks"
        elif re.search(r"\b(performance|accuracy|hit rate|underperform)\b", text):
            intent = "performance"
        elif re.search(r"\b(kalshi|prediction market)\b", text):
            intent = "kalshi_vs_pl"
        elif re.search(r"\b(movement|steam|line move|open(ing)?|clos(e|ing))\b", text):
            intent = "market_move"
        elif re.search(r"\b(agree|disagre|consensus|dissent)\b", text):
            intent = "agreement"
        elif re.search(r"\b(vs|@|matchup|game)\b", text) or " vs " in text:
            intent = "matchup"
        elif re.search(r"\b(today|slate|upcoming)\b", text):
            intent = "today"

    args: dict[str, Any] = {}
    raw = (message or "") + " " + str(explicit or "")
    sport_m = re.search(
        r"\b(NBA|NHL|NFL|MLB|NCAAB|NCAAF|NCAAW|WNBA|CFL|SOCCER|TENNIS|UFC)\b",
        raw,
        re.I,
    )
    if sport_m:
        args["sport"] = sport_m.group(1).upper()

    # Matchup: "Lakers vs Celtics" or "Away @ Home"
    mu = re.search(
        r"([A-Za-z0-9 .'-]{2,40})\s+(?:vs\.?|@|versus)\s+([A-Za-z0-9 .'-]{2,40})",
        message or "",
        re.I,
    )
    if mu:
        a, b = mu.group(1).strip(), mu.group(2).strip()
        if "@" in (message or "").lower() or " @" in (message or ""):
            args["away_team"] = a
            args["home_team"] = b
        else:
            # "A vs B" — treat first as away by convention
            args["away_team"] = a
            args["home_team"] = b

    gid = re.search(r"\bgame[_ ]?id[=:\s]+([A-Za-z0-9_-]+)", message or "", re.I)
    if gid:
        args["game_id"] = gid.group(1)

    return intent, args


def _audit_step(tool: str, args: dict, result: dict) -> dict:
    return {
        "tool": tool,
        "args": args,
        "source": result.get("source"),
        "ok": bool(result.get("ok")),
        "error": result.get("error"),
        "at": result.get("fetched_at") or datetime.now(timezone.utc).isoformat(),
    }


def _call(audit: list, name: str, **kwargs) -> dict:
    result = tools.run_tool(name, **kwargs)
    audit.append(_audit_step(name, kwargs, result))
    return result


def _find_matchup_game(sport: str | None, away: str, home: str) -> dict | None:
    up = tools.list_upcoming_games(sport=sport, days_ahead=5)
    if not up.get("ok"):
        return None
    an = re.sub(r"[^a-z0-9]", "", (away or "").lower())
    hn = re.sub(r"[^a-z0-9]", "", (home or "").lower())
    for g in up.get("data") or []:
        ga = re.sub(r"[^a-z0-9]", "", str(g.get("away_team") or "").lower())
        gh = re.sub(r"[^a-z0-9]", "", str(g.get("home_team") or "").lower())
        if (an and an in ga or ga in an) and (hn and hn in gh or gh in hn):
            return g
        if (an and an in gh) and (hn and hn in ga):
            # swapped
            return g
    return None


def _enrich_game(audit: list, game: dict, *, want_move: bool = False) -> dict:
    gid = game["game_id"]
    sport = game["sport"]
    cmp_m = _call(audit, "compare_models", game_id=gid, sport=sport)
    cmp_k = _call(audit, "compare_pl_books_kalshi", game_id=gid, sport=sport)
    h2h = _call(
        audit,
        "get_h2h_last3",
        sport=sport,
        home_team=game["home_team"],
        away_team=game["away_team"],
        before=game.get("game_date"),
    )
    inj_h = _call(audit, "get_injuries", sport=sport, team=game["home_team"])
    inj_a = _call(audit, "get_injuries", sport=sport, team=game["away_team"])
    move = None
    if want_move:
        move = _call(audit, "get_price_history", game_id=gid, sport=sport)

    md = cmp_m.get("data") or {} if cmp_m.get("ok") else {}
    models = md.get("models") or []
    books = (cmp_k.get("data") or {}).get("books") if cmp_k.get("ok") else None
    kalshi = (cmp_k.get("data") or {}).get("kalshi") if cmp_k.get("ok") else None
    return {
        "sport": sport,
        "game_id": gid,
        "game_date": game.get("game_date"),
        "matchup": game.get("matchup") or f"{game.get('away_team')} @ {game.get('home_team')}",
        "home_team": game.get("home_team"),
        "away_team": game.get("away_team"),
        "models": models,
        "agreement": md.get("agreement"),
        "agreement_note": md.get("agreement_note"),
        "efficiency_outlier": md.get("efficiency_outlier"),
        "max_gap_pp": md.get("max_gap_pp"),
        "max_gap_pp_including_efficiency": md.get("max_gap_pp_including_efficiency"),
        "sportsbook_implied_home_pct": (cmp_k.get("data") or {}).get("sportsbook_implied_home_pct"),
        "kalshi_implied_home_pct": (cmp_k.get("data") or {}).get("kalshi_implied_home_pct"),
        "prediction_lab_sharp_consensus_home_pct": (cmp_k.get("data") or {}).get(
            "prediction_lab_sharp_consensus_home_pct"
        ),
        "gaps_pp": (cmp_k.get("data") or {}).get("gaps_pp"),
        "books": books,
        "kalshi": kalshi,
        "h2h": h2h.get("data") if h2h.get("ok") else None,
        "injuries_home": (inj_h.get("data") or [])[:8] if inj_h.get("ok") else [],
        "injuries_away": (inj_a.get("data") or [])[:8] if inj_a.get("ok") else [],
        "price_history": move.get("data") if move and move.get("ok") else None,
    }


def run_research(
    *,
    message: str = "",
    intent: str | None = None,
    sport: str | None = None,
    game_id: str | None = None,
    away_team: str | None = None,
    home_team: str | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Execute a multi-step research plan and persist the report."""
    t0 = time.time()
    parsed_intent, parsed_args = parse_intent(message, intent)
    sport = (sport or parsed_args.get("sport") or "").upper() or None
    game_id = game_id or parsed_args.get("game_id")
    away_team = away_team or parsed_args.get("away_team")
    home_team = home_team or parsed_args.get("home_team")

    run_id = run_id or store.new_run_id()
    audit: list[dict] = []
    evidence: dict[str, Any] = {
        "games": [],
        "findings": [],
        "risks": [],
        "missing_books": False,
        "missing_kalshi": False,
        "thin_sample": False,
        "split_models": False,
    }

    title = "AI Research Report"
    steps_left = MAX_STEPS

    def timed_out() -> bool:
        return (time.time() - t0) > WALL_CLOCK_SEC

    try:
        if parsed_intent == "history":
            hist = _call(audit, "get_research_history", limit=20)
            evidence["findings"] = [
                f"Prior run: {r.get('title')} ({r.get('created_at')})"
                for r in (hist.get("data") or [])[:10]
            ]
            title = "Research history"
            evidence["games"] = []

        elif parsed_intent in {"site_checks", "site_checker"}:
            # Prefer the real qa/site_checker.py (--quick daily default).
            mode = "quick"
            msg_l = (message or "").lower()
            if "--full" in msg_l or re.search(r"\bfull\b", msg_l):
                mode = "full"
            elif "ship" in msg_l:
                mode = "ship"
            elif "chrome" in msg_l:
                mode = "chrome"
            elif "pagespeed" in msg_l:
                mode = "pagespeed"
            title = f"Site checker ({mode})"
            checks = _call(audit, "run_site_checker", mode=mode)
            evidence["site_checker"] = checks.get("data")
            evidence["site_checks"] = checks.get("data")  # UI also reads site_checks
            if checks.get("ok") and checks.get("data"):
                d = checks["data"]
                evidence["findings"].append(
                    f"qa/site_checker.py {d.get('mode')}: {d.get('summary')} "
                    f"at {d.get('base_url')} ({d.get('duration_sec')}s)."
                )
                for fail in (d.get("failures") or [])[:40]:
                    evidence["findings"].append(
                        f"FAIL [{fail.get('auditor')}] {fail.get('label')}: "
                        f"{fail.get('message')}"
                    )
                for warn in (d.get("warnings") or [])[:15]:
                    evidence["findings"].append(
                        f"WARN [{warn.get('auditor')}] {warn.get('label')}: "
                        f"{warn.get('message')}"
                    )
                if not d.get("failures"):
                    evidence["findings"].append("No FAIL results from site_checker.")
            else:
                # Fallback light HTTP contract scan if checker import/run failed
                light = _call(audit, "run_site_checks", sport=sport)
                evidence["site_checks"] = light.get("data")
                evidence["findings"].append(
                    checks.get("error")
                    or "site_checker failed — tried light page scan instead."
                )
                if light.get("ok") and light.get("data"):
                    for err in (light["data"].get("errors") or [])[:20]:
                        evidence["findings"].append(
                            f"SITE {err.get('path')}: "
                            + "; ".join(err.get("issues") or [])
                        )

        elif parsed_intent == "performance":
            if not sport:
                sport = "NBA"
            perf = _call(
                audit,
                "model_performance_summary",
                sport=sport,
                market="moneyline",
                window_days=30,
            )
            evidence["performance"] = perf.get("data")
            if perf.get("ok") and perf.get("data"):
                d = perf["data"]
                evidence["thin_sample"] = any(
                    m.get("graded", 0) < 20 for m in (d.get("models") or [])
                )
                for m in d.get("models") or []:
                    if m.get("hit_rate_pct") is None:
                        continue
                    evidence["findings"].append(
                        f"{m['model']}: {m['wins']}-{m['losses']} "
                        f"({m['hit_rate_pct']}%) over {d['window_days']}d — {m['sample_note']}"
                    )
                for name in d.get("underperforming") or []:
                    evidence["findings"].append(
                        f"{name} is under 50% hit rate on a graded sample ≥20 "
                        f"(out-of-sample window {d['from']} → {d['to']})."
                    )
                evidence["findings"].append(d.get("caveat") or "")
            title = f"Model performance — {sport}"

        elif parsed_intent in {"today", "agreement", "kalshi_vs_pl", "market_move"}:
            if parsed_intent == "agreement":
                scan = _call(audit, "scan_model_disagreement", sport=sport, min_gap_pp=10.0, limit=8)
                seed = scan.get("data") or []
                title = "Model agreement / disagreement"
            elif parsed_intent == "kalshi_vs_pl":
                scan = _call(audit, "scan_value_gaps", sport=sport, min_gap_pp=3.0, limit=8)
                seed = scan.get("data") or []
                title = "Kalshi vs PredictionLab vs sportsbooks"
            elif parsed_intent == "market_move":
                up = _call(audit, "list_upcoming_games", sport=sport, days_ahead=2)
                seed = up.get("data") or []
                title = "Market movement analysis"
            else:
                # today: value gaps + disagreements
                gaps = _call(audit, "scan_value_gaps", sport=sport, min_gap_pp=4.0, limit=6)
                dissent = _call(audit, "scan_model_disagreement", sport=sport, min_gap_pp=12.0, limit=6)
                by_id = {}
                for row in (gaps.get("data") or []) + (dissent.get("data") or []):
                    by_id[row["game_id"]] = row
                seed = list(by_id.values())
                if not seed:
                    up = _call(audit, "list_upcoming_games", sport=sport, days_ahead=1)
                    seed = (up.get("data") or [])[:5]
                title = "Today's games research"
                # Attach latest daily site_checker summary if present (no long re-run).
                latest = _call(audit, "get_latest_site_checker_report")
                if latest.get("ok") and latest.get("data"):
                    evidence["site_checker"] = latest["data"]
                    evidence["site_checks"] = latest["data"]
                    d = latest["data"]
                    evidence["findings"].append(
                        f"Latest site_checker ({d.get('mode')}): {d.get('summary')}"
                    )
                    for fail in (d.get("failures") or [])[:8]:
                        evidence["findings"].append(
                            f"FAIL [{fail.get('auditor')}] {fail.get('label')}: "
                            f"{fail.get('message')}"
                        )

            for g in seed[:5]:
                if steps_left <= 0 or timed_out():
                    evidence["findings"].append("Stopped early (step or time budget).")
                    break
                # Normalize seed rows that may already be comparison payloads
                game = {
                    "sport": g.get("sport"),
                    "game_id": g.get("game_id"),
                    "game_date": g.get("game_date"),
                    "home_team": g.get("home_team") or (g.get("matchup") or "").split("@")[-1].strip(),
                    "away_team": g.get("away_team") or (g.get("matchup") or "").split("@")[0].strip(),
                    "matchup": g.get("matchup"),
                }
                if not game["game_id"] or not game["sport"]:
                    continue
                enriched = _enrich_game(audit, game, want_move=(parsed_intent == "market_move"))
                steps_left = MAX_STEPS - len(audit)
                evidence["games"].append(enriched)

                if enriched.get("agreement") in {"split", "lean"}:
                    evidence["split_models"] = True
                if enriched.get("sportsbook_implied_home_pct") is None:
                    evidence["missing_books"] = True
                if enriched.get("kalshi_implied_home_pct") is None:
                    evidence["missing_kalshi"] = True

                if enriched.get("agreement_note"):
                    evidence["findings"].append(
                        f"{enriched['matchup']}: {enriched['agreement_note']}"
                    )
                elif enriched.get("max_gap_pp") is not None:
                    evidence["findings"].append(
                        f"{enriched['matchup']}: core-model gap "
                        f"{enriched['max_gap_pp']} pp; majority lean "
                        f"{enriched.get('agreement')}."
                    )
                gaps_pp = enriched.get("gaps_pp") or {}
                if gaps_pp.get("pl_minus_book_pp") is not None:
                    evidence["findings"].append(
                        f"{enriched['matchup']}: Sharp Consensus vs sportsbook "
                        f"home implied = {gaps_pp['pl_minus_book_pp']:+.1f} pp."
                    )
                if gaps_pp.get("pl_minus_kalshi_pp") is not None:
                    evidence["findings"].append(
                        f"{enriched['matchup']}: Sharp Consensus vs Kalshi "
                        f"home implied = {gaps_pp['pl_minus_kalshi_pp']:+.1f} pp "
                        f"(separate markets; volume ≠ directional lean)."
                    )
                ph = enriched.get("price_history") or {}
                if ph.get("home_implied_move_pp") is not None:
                    evidence["findings"].append(
                        f"{enriched['matchup']}: sportsbook home implied moved "
                        f"{ph['home_implied_move_pp']:+.1f} pp from first to latest snapshot."
                    )

            evidence["agreement_summary"] = {
                "games_reviewed": len(evidence["games"]),
                "split_or_lean": sum(
                    1 for g in evidence["games"] if g.get("agreement") in {"split", "lean"}
                ),
                "unanimous": sum(
                    1 for g in evidence["games"] if g.get("agreement") == "unanimous"
                ),
            }
            evidence["kalshi_vs_pl"] = [
                {
                    "matchup": g["matchup"],
                    "pl": g.get("prediction_lab_sharp_consensus_home_pct"),
                    "book": g.get("sportsbook_implied_home_pct"),
                    "kalshi": g.get("kalshi_implied_home_pct"),
                    "gaps_pp": g.get("gaps_pp"),
                }
                for g in evidence["games"]
            ]
            if parsed_intent == "market_move":
                evidence["market_movement"] = [
                    {
                        "matchup": g["matchup"],
                        "move_pp": (g.get("price_history") or {}).get("home_implied_move_pp"),
                        "opening": (g.get("price_history") or {}).get("opening"),
                        "latest": (g.get("price_history") or {}).get("latest"),
                    }
                    for g in evidence["games"]
                ]

        else:  # matchup
            title = "Matchup research"
            game = None
            if game_id:
                proj = _call(audit, "get_model_projections", game_id=game_id, sport=sport)
                if proj.get("ok") and proj.get("data"):
                    d = proj["data"]
                    game = {
                        "sport": d["sport"],
                        "game_id": d["game_id"],
                        "game_date": d["game_date"],
                        "home_team": d["home_team"],
                        "away_team": d["away_team"],
                        "matchup": d["matchup"],
                    }
                    sport = d["sport"]
            if game is None and away_team and home_team:
                found = _find_matchup_game(sport, away_team, home_team)
                if found:
                    game = found
                    _call(audit, "list_upcoming_games", sport=sport, days_ahead=5)
            if game is None:
                evidence["findings"].append(
                    "Could not resolve matchup. Provide sport and 'Away @ Home' or game_id=…"
                )
            else:
                enriched = _enrich_game(audit, game, want_move=True)
                evidence["games"].append(enriched)
                title = f"Matchup — {enriched['matchup']}"
                if enriched.get("agreement") in {"split", "lean"}:
                    evidence["split_models"] = True
                if enriched.get("sportsbook_implied_home_pct") is None:
                    evidence["missing_books"] = True
                if enriched.get("kalshi_implied_home_pct") is None:
                    evidence["missing_kalshi"] = True
                evidence["findings"].append(
                    f"Agreement: {enriched.get('agreement')} "
                    f"(max gap {enriched.get('max_gap_pp')} pp)."
                )
                gaps_pp = enriched.get("gaps_pp") or {}
                for k, label in (
                    ("pl_minus_book_pp", "PL vs sportsbook"),
                    ("pl_minus_kalshi_pp", "PL vs Kalshi"),
                    ("book_minus_kalshi_pp", "sportsbook vs Kalshi"),
                ):
                    if gaps_pp.get(k) is not None:
                        evidence["findings"].append(f"{label}: {gaps_pp[k]:+.1f} pp home.")
                evidence["kalshi_vs_pl"] = [{
                    "matchup": enriched["matchup"],
                    "pl": enriched.get("prediction_lab_sharp_consensus_home_pct"),
                    "book": enriched.get("sportsbook_implied_home_pct"),
                    "kalshi": enriched.get("kalshi_implied_home_pct"),
                    "gaps_pp": gaps_pp,
                }]
                evidence["market_movement"] = [{
                    "matchup": enriched["matchup"],
                    "move_pp": (enriched.get("price_history") or {}).get("home_implied_move_pp"),
                }]
                evidence["agreement_summary"] = {
                    "agreement": enriched.get("agreement"),
                    "max_gap_pp": enriched.get("max_gap_pp"),
                }

        evidence["risks"] = [
            "Tools read saved data only — they do not re-train or alter production models.",
            "Kalshi volume/open interest are activity metrics, not directional signals.",
            "Qualitative confidence is not a calibrated probability.",
        ]
        if evidence.get("missing_books"):
            evidence["risks"].append("One or more games lack stored sportsbook moneylines.")
        if evidence.get("missing_kalshi"):
            evidence["risks"].append("Kalshi market missing for one or more matchups.")

        built = report_mod.build_report(
            intent=parsed_intent,
            title=title,
            sport=sport,
            audit=audit,
            evidence=evidence,
        )
        summary = report_mod.summarize(built)
        store.save_run(
            run_id,
            intent=parsed_intent,
            sport=sport,
            status="ok",
            title=title,
            summary=summary,
            report=built,
            audit=audit,
        )
        return {
            "ok": True,
            "run_id": run_id,
            "intent": parsed_intent,
            "report": built,
            "audit": audit,
            "elapsed_sec": round(time.time() - t0, 2),
        }
    except tools.ToolDenied as exc:
        store.save_run(
            run_id,
            intent=parsed_intent,
            sport=sport,
            status="denied",
            title="Denied",
            summary=str(exc),
            report={"error": str(exc)},
            audit=audit,
        )
        return {"ok": False, "run_id": run_id, "error": str(exc), "audit": audit}
    except Exception as exc:
        store.save_run(
            run_id,
            intent=parsed_intent,
            sport=sport,
            status="error",
            title="Error",
            summary=str(exc),
            report={"error": str(exc)},
            audit=audit,
        )
        return {"ok": False, "run_id": run_id, "error": str(exc), "audit": audit}
