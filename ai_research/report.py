"""Template evidence reports — no LLM, no fake calibrated confidence."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _qualitative_confidence(evidence: dict[str, Any]) -> str:
    """Human-readable confidence label — NOT a calibrated probability."""
    gaps = []
    if evidence.get("missing_books"):
        gaps.append("missing sportsbook prices")
    if evidence.get("missing_kalshi"):
        gaps.append("no Kalshi market")
    if evidence.get("thin_sample"):
        gaps.append("thin graded sample")
    if evidence.get("split_models"):
        gaps.append("models split")

    agreement = evidence.get("agreement")
    if agreement == "unanimous" and not gaps:
        return "Strong model consensus (qualitative — not a calibrated probability)"
    if agreement in {"unanimous", "strong"} and len(gaps) <= 1:
        return "Moderate evidence with some gaps (qualitative — not a calibrated probability)"
    if gaps:
        return "Low / uncertain — " + "; ".join(gaps) + " (qualitative — not a calibrated probability)"
    return "Mixed evidence (qualitative — not a calibrated probability)"


def build_report(
    *,
    intent: str,
    title: str,
    sport: str | None,
    audit: list[dict[str, Any]],
    evidence: dict[str, Any],
) -> dict[str, Any]:
    games = evidence.get("games") or []
    findings = evidence.get("findings") or []
    performance = evidence.get("performance")
    sources = []
    for step in audit:
        if step.get("source"):
            sources.append({
                "tool": step.get("tool"),
                "source": step.get("source"),
                "at": step.get("at"),
                "ok": step.get("ok"),
            })

    narrative_parts = [
        f"Research intent: {intent}.",
        f"Generated at {datetime.now(timezone.utc).isoformat()} (UTC).",
    ]
    if findings:
        narrative_parts.append("Findings:")
        for f in findings[:12]:
            narrative_parts.append(f"- {f}")
    else:
        narrative_parts.append("No standout findings from the available saved data.")

    narrative_parts.append(
        "This report is produced by a tools-first research agent using saved "
        "PredictionLab projections and stored market data. It does not place bets, "
        "change models, or report AI-generated calibrated probabilities."
    )

    conf = _qualitative_confidence(evidence)

    return {
        "title": title,
        "intent": intent,
        "sport": sport or "",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "matchups": games,
        "data_sources": sources,
        "findings": findings,
        "model_agreement": evidence.get("agreement_summary"),
        "kalshi_vs_pl": evidence.get("kalshi_vs_pl"),
        "market_movement": evidence.get("market_movement"),
        "performance": performance,
        "site_checks": evidence.get("site_checks"),
        "site_checker": evidence.get("site_checker"),
        "confidence": conf,
        "confidence_note": (
            "Confidence here is a qualitative label based on data completeness and "
            "model agreement. It is not a statistically calibrated probability."
        ),
        "narrative": "\n".join(narrative_parts),
        "risks": evidence.get("risks") or [
            "Saved projections may be stale if the slate has not rebuilt.",
            "Sportsbook and Kalshi implied probabilities include market structure differences.",
            "Missing injuries or thin samples increase uncertainty.",
        ],
        "agent": {
            "mode": "tools_first",
            "llm": None,
            "can_modify_models": False,
            "can_place_bets": False,
        },
    }


def summarize(report: dict[str, Any]) -> str:
    findings = report.get("findings") or []
    if findings:
        return findings[0]
    games = report.get("matchups") or []
    if games:
        return f"Analyzed {len(games)} matchup(s)."
    return report.get("title") or "Research complete."
