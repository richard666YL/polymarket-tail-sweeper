from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal


def taker_fee(shares: float, price: float, rate: float = 0.07) -> float:
    """Polymarket taker fee, rounded to 5 decimal places."""
    if shares < 0 or not 0 <= price <= 1 or rate < 0:
        raise ValueError("Invalid shares, price, or rate")
    fee = (
        Decimal(str(shares))
        * Decimal(str(rate))
        * Decimal(str(price))
        * (Decimal(1) - Decimal(str(price)))
    )
    return float(fee.quantize(Decimal("0.00001"), rounding=ROUND_HALF_UP))
