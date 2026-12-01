from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .domain import Fill
from .fees import taker_fee


def normalize_levels(levels: Iterable[dict[str, Any]], *, asks: bool) -> list[tuple[float, float]]:
    parsed = [(float(x["price"]), float(x["size"])) for x in levels if float(x["size"]) > 0]
    return sorted(parsed, key=lambda x: x[0], reverse=not asks)


def simulate_buy(asks: Iterable[tuple[float, float]], stake: float, fee_rate: float = 0.07) -> Fill:
    """Walk asks with a maximum all-in USDC stake, including taker fees."""
    if stake <= 0:
        raise ValueError("stake must be positive")
    remaining = stake
    total_shares = total_cost = total_fee = 0.0
    best = 0.0
    worst = 0.0
    for price, available_shares in sorted(asks, key=lambda x: x[0]):
        if not 0 < price < 1 or available_shares <= 0:
            continue
        per_share_fee = fee_rate * price * (1 - price)
        all_in_per_share = price + per_share_fee
        shares = min(available_shares, remaining / all_in_per_share)
        if shares <= 0:
            break
        if best == 0.0:
            best = price
        cost = shares * price
        fee = taker_fee(shares, price, fee_rate)
        if cost + fee > remaining + 1e-9:
            shares = max(0.0, (remaining - 0.000005) / all_in_per_share)
            cost = shares * price
            fee = taker_fee(shares, price, fee_rate)
        total_shares += shares
        total_cost += cost
        total_fee += fee
        remaining -= cost + fee
        worst = price
        if remaining <= 0.00001:
            break
    average = total_cost / total_shares if total_shares else 0.0
    return Fill(
        shares=total_shares,
        cost=total_cost,
        fee=total_fee,
        best_price=best,
        average_price=average,
        worst_price=worst,
        fully_filled=remaining <= max(0.00001, stake * 1e-6),
    )

