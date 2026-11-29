"""American-odds stake math (flat unit). Reuses ladder helpers when available."""
from __future__ import annotations

try:
    from ladder_picks.money import (  # type: ignore
        american_to_decimal,
        fmt_american,
        fmt_money,
        parse_american,
        profit_cents as _profit_cents,
    )
except Exception:  # pragma: no cover
    from decimal import ROUND_HALF_UP, Decimal

    def parse_american(raw):
        if raw is None or isinstance(raw, bool):
            return None
        try:
            text = str(raw).strip().replace("\u2212", "-").replace(",", "")
            if not text or text.upper() in {"EVEN", "EV"}:
                return 100 if text else None
            val = float(text)
        except (TypeError, ValueError):
            return None
        if val != val or abs(val) < 100 or abs(val) > 100000 or val != int(val):
            return None
        return int(val)

    def american_to_decimal(american: int):
        a = Decimal(int(american))
        if a > 0:
            return Decimal(1) + a / Decimal(100)
        return Decimal(1) + Decimal(100) / (-a)

    def _profit_cents(stake_cents: int, american: int) -> int:
        stake = Decimal(int(stake_cents))
        gain = stake * (american_to_decimal(american) - Decimal(1))
        return int(gain.quantize(Decimal(1), rounding=ROUND_HALF_UP))

    def fmt_money(cents):
        if cents is None:
            return "—"
        sign = "-" if cents < 0 else ""
        cents = abs(int(cents))
        return f"{sign}${cents // 100:,}.{cents % 100:02d}"

    def fmt_american(american):
        if american is None:
            return "Unavailable"
        a = int(american)
        return f"+{a}" if a > 0 else str(a)


UNIT_STAKE_CENTS = 10000  # $100 flat unit


def settle_profit(result: str, american: int | None, stake_cents: int = UNIT_STAKE_CENTS) -> int | None:
    """Profit in cents for a settled unit; None when odds missing."""
    if result == "push":
        return 0
    if result == "pending" or american is None:
        return None
    if result == "win":
        return _profit_cents(stake_cents, int(american))
    if result == "loss":
        return -int(stake_cents)
    return None
