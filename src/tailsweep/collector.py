from __future__ import annotations

import asyncio
import time

import httpx

from .config import Settings
from .discovery import GammaClient
from .domain import Market
from .reference import CoinbaseProxy, PolyBoltOfficialTwap, now_ms
from .storage import Store

CLOB_BOOKS_URL = "https://clob.polymarket.com/books"


async def _reference_callback(
    store: Store, ts_ms: int, source: str, value: float, official: bool
) -> None:
    await asyncio.to_thread(store.add_reference, ts_ms, source, value, official)


async def _poll_books(
    client: httpx.AsyncClient,
    store: Store,
    market: Market,
    interval_ms: int,
    stop: asyncio.Event,
) -> None:
    payload = [{"token_id": market.up_token}, {"token_id": market.down_token}]
    while not stop.is_set() and time.time() < market.end_ts + 5:
        started = time.monotonic()
        try:
            response = await client.post(CLOB_BOOKS_URL, json=payload)
            response.raise_for_status()
            await asyncio.to_thread(store.add_books, market, now_ms(), response.json())
        except (httpx.HTTPError, ValueError):
            await asyncio.sleep(1)
        elapsed = time.monotonic() - started
        await asyncio.sleep(max(0, interval_ms / 1000 - elapsed))


async def collect(settings: Settings, *, market_limit: int | None) -> None:
    store = Store(settings.db_path)
    stop_all = asyncio.Event()
    source = (
        PolyBoltOfficialTwap(settings)
        if settings.has_official_twap_credentials
        else CoinbaseProxy()
    )
    reference_task = asyncio.create_task(
        source.run(lambda *args: _reference_callback(store, *args), stop_all),
        name="reference-feed",
    )
    completed = 0
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            gamma = GammaClient(client)
            while market_limit is None or completed < market_limit:
                for slug in store.unresolved_slugs():
                    refreshed = await gamma.get_by_slug(slug)
                    if refreshed is not None:
                        store.upsert_market(refreshed, now_ms())
                market = await gamma.discover()
                # A partial first round has no trustworthy opening reference. Start
                # from the next full five-minute window instead.
                if time.time() > market.start_ts + 2:
                    next_slug = f"btc-updown-5m-{market.start_ts + 300}"
                    next_market = await gamma.get_by_slug(next_slug)
                    if next_market is None:
                        await asyncio.sleep(2)
                        continue
                    market = next_market
                wait = market.start_ts - time.time()
                if wait > 0:
                    print(f"next={market.event_slug} starts_in={wait:.1f}s", flush=True)
                    await asyncio.sleep(wait)
                store.upsert_market(market, now_ms())
                mode = "official" if settings.has_official_twap_credentials else "proxy"
                print(f"collecting={market.event_slug} reference={mode}", flush=True)
                market_stop = asyncio.Event()
                await _poll_books(client, store, market, settings.poll_interval_ms, market_stop)
                refreshed = await gamma.get_by_slug(market.event_slug)
                if refreshed is not None:
                    store.upsert_market(refreshed, now_ms())
                completed += 1
                print(f"completed={market.event_slug} counts={store.counts()}", flush=True)
                await asyncio.sleep(1)
    finally:
        stop_all.set()
        reference_task.cancel()
        await asyncio.gather(reference_task, return_exceptions=True)
        store.close()
