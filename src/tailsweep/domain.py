from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Market:
    event_slug: str
    market_id: str
    condition_id: str
    start_ts: int
    end_ts: int
    up_token: str
    down_token: str
    description: str
    resolved_outcome: str | None = None

    def token_outcomes(self) -> dict[str, str]:
        return {self.up_token: "Up", self.down_token: "Down"}


@dataclass(frozen=True)
class Fill:
    shares: float
    cost: float
    fee: float
    best_price: float
    average_price: float
    worst_price: float
    fully_filled: bool

