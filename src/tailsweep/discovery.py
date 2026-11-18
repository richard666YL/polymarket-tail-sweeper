from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Any

import httpx

from .domain import Market

GAMMA_URL = "https://gamma-api.polymarket.com"


def _json_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        decoded = json.loads(value)
        if isinstance(decoded, list):
            return decoded
    raise ValueError(f"Expected a JSON list, got {type(value).__name__}")


def _market_from_event(event: dict[str, Any]) -> Market:
    markets = event.get("markets") or []
    if not markets:
        raise ValueError("Gamma event has no markets")
    raw = markets[0]
    outcomes = [str(x) for x in _json_list(raw["outcomes"])]
    tokens = [str(x) for x in _json_list(raw["clobTokenIds"])]
    mapping = dict(zip(outcomes, tokens, strict=True))
    if "Up" not in mapping or "Down" not in mapping:
        raise ValueError(f"Expected Up/Down outcomes, got {outcomes}")

    slug = str(event.get("slug") or raw.get("slug"))
    try:
        start_ts = int(slug.rsplit("-", 1)[1])
    except (IndexError, ValueError) as exc:
        raise ValueError(f"Cannot read epoch from slug: {slug}") from exc
    end_ts = start_ts + 300

    resolved: str | None = None
    prices_raw = raw.get("outcomePrices")
    if prices_raw is not None:
        prices = [float(x) for x in _json_list(prices_raw)]
        if raw.get("closed") and prices:
            winner = max(range(len(prices)), key=prices.__getitem__)
            if prices[winner] >= 0.99:
                resolved = outcomes[winner]

    return Market(
        event_slug=slug,
        market_id=str(raw.get("id") or ""),
        condition_id=str(raw["conditionId"]),
        start_ts=start_ts,
        end_ts=end_ts,
        up_token=mapping["Up"],
        down_token=mapping["Down"],
        description=str(raw.get("description") or event.get("description") or ""),
        resolved_outcome=resolved,
    )


class GammaClient:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client

    async def _get_event(self, slug: str) -> Market | None:
        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=10)
        try:
            response = await client.get(f"{GAMMA_URL}/events", params={"slug": slug})
            response.raise_for_status()
            payload = response.json()
            if not payload:
                return None
            return _market_from_event(payload[0])
        finally:
            if owns_client:
                await client.aclose()

    async def get_by_slug(self, slug: str) -> Market | None:
        return await self._get_event(slug)

    async def discover(self, now_ts: int | None = None) -> Market:
        now_ts = now_ts or int(time.time())
        floor = now_ts - (now_ts % 300)
        candidates = [floor - 300, floor, floor + 300, floor + 600]
        found: list[Market] = []
        for epoch in candidates:
            market = await self._get_event(f"btc-updown-5m-{epoch}")
            if market is not None:
                found.append(market)
        active = [m for m in found if m.start_ts <= now_ts < m.end_ts]
        if active:
            return active[0]
        future = sorted((m for m in found if m.start_ts > now_ts), key=lambda m: m.start_ts)
        if future:
            return future[0]
        raise RuntimeError("No current or upcoming BTC 5-minute market found")


def format_market(market: Market) -> str:
    start = datetime.fromtimestamp(market.start_ts).astimezone().isoformat(timespec="seconds")
    end = datetime.fromtimestamp(market.end_ts).astimezone().isoformat(timespec="seconds")
    return (
        f"slug={market.event_slug}\n"
        f"window={start} -> {end}\n"
        f"condition_id={market.condition_id}\n"
        f"up_token={market.up_token}\n"
        f"down_token={market.down_token}\n"
        f"resolved={market.resolved_outcome or 'pending'}"
    )
