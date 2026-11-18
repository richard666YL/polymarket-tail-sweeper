from __future__ import annotations

import asyncio
import json
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

import websockets

from .config import Settings

ReferenceCallback = Callable[[int, str, float, bool], Awaitable[None]]


@dataclass
class RollingTwap:
    window_ms: int = 60_000

    def __post_init__(self) -> None:
        self._points: deque[tuple[int, float]] = deque()

    def update(self, ts_ms: int, price: float) -> float:
        self._points.append((ts_ms, price))
        cutoff = ts_ms - self.window_ms
        while len(self._points) >= 2 and self._points[1][0] <= cutoff:
            self._points.popleft()
        points = list(self._points)
        if not points:
            return price
        total = weighted = 0.0
        previous_price = points[0][1]
        previous_ts = cutoff
        for point_ts, point_price in points:
            segment_end = min(max(point_ts, cutoff), ts_ms)
            duration = max(0, segment_end - previous_ts)
            weighted += previous_price * duration
            total += duration
            previous_ts = segment_end
            previous_price = point_price
        duration = max(0, ts_ms - previous_ts)
        weighted += previous_price * duration
        total += duration
        return weighted / total if total else price


class CoinbaseProxy:
    """Public BTC-USD trades, used only as a non-settlement proxy in Canada."""

    url = "wss://ws-feed.exchange.coinbase.com"

    async def run(self, callback: ReferenceCallback, stop: asyncio.Event) -> None:
        twap = RollingTwap()
        last_saved = 0
        while not stop.is_set():
            try:
                async with websockets.connect(self.url, ping_interval=20, close_timeout=5) as ws:
                    await ws.send(
                        json.dumps(
                            {
                                "type": "subscribe",
                                "product_ids": ["BTC-USD"],
                                "channels": ["matches"],
                            }
                        )
                    )
                    async for raw in ws:
                        if stop.is_set():
                            return
                        data = json.loads(raw)
                        if data.get("type") != "match":
                            continue
                        ts_ms = int(datetime.fromisoformat(data["time"]).timestamp() * 1000)
                        value = twap.update(ts_ms, float(data["price"]))
                        if ts_ms - last_saved >= 250:
                            await callback(ts_ms, "coinbase_proxy_twap_60s", value, False)
                            last_saved = ts_ms
            except (OSError, websockets.WebSocketException, KeyError, ValueError):
                await asyncio.sleep(2)


class PolyBoltOfficialTwap:
    url = "wss://ws-live-v2.polymarket.com/ws"

    def __init__(self, settings: Settings) -> None:
        if not settings.has_official_twap_credentials:
            raise ValueError("Official TWAP credentials are incomplete")
        self.settings = settings

    async def run(self, callback: ReferenceCallback, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                async with websockets.connect(self.url, ping_interval=20, close_timeout=5) as ws:
                    await ws.send(
                        json.dumps(
                            {
                                "op": "auth",
                                "rid": "auth-1",
                                "auth": {
                                    "apiKey": self.settings.polymarket_api_key,
                                    "secret": self.settings.polymarket_api_secret,
                                    "passphrase": self.settings.polymarket_api_passphrase,
                                },
                                "chainlink_api_key": self.settings.chainlink_api_key,
                            }
                        )
                    )
                    while True:
                        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
                        if msg.get("op") == "authed":
                            break
                        if msg.get("op") == "error":
                            raise RuntimeError(f"PolyBolt auth failed: {msg.get('code')}")
                    await ws.send(
                        json.dumps(
                            {
                                "op": "subscribe",
                                "rid": "twap-1",
                                "subscriptions": [
                                    {
                                        "channel": "price.crypto.twap",
                                        "filter": {
                                            "symbol": "btcusd",
                                            "window_seconds": 60,
                                            "provider": "chainlink",
                                        },
                                    }
                                ],
                            }
                        )
                    )
                    async for raw in ws:
                        if stop.is_set():
                            return
                        msg = json.loads(raw)
                        if msg.get("op") == "error":
                            raise RuntimeError(f"PolyBolt stream error: {msg.get('code')}")
                        if msg.get("channel") != "price.crypto.twap":
                            continue
                        payload = msg.get("payload") or {}
                        if msg.get("snapshot"):
                            points = payload.get("data") or []
                            for point in points:
                                await callback(
                                    int(point["timestamp"]),
                                    "chainlink_twap_60s",
                                    float(point["value"]),
                                    True,
                                )
                        elif "value" in payload:
                            await callback(
                                int(payload.get("timestamp") or msg["ts"]),
                                "chainlink_twap_60s",
                                float(payload["value"]),
                                True,
                            )
            except (TimeoutError, OSError, websockets.WebSocketException):
                await asyncio.sleep(2)


def now_ms() -> int:
    return time.time_ns() // 1_000_000
