from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .domain import Market
from .orderbook import normalize_levels

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS markets (
    event_slug TEXT PRIMARY KEY,
    market_id TEXT NOT NULL,
    condition_id TEXT NOT NULL,
    start_ts INTEGER NOT NULL,
    end_ts INTEGER NOT NULL,
    up_token TEXT NOT NULL,
    down_token TEXT NOT NULL,
    description TEXT NOT NULL,
    resolved_outcome TEXT,
    updated_at_ms INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS reference_ticks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_ms INTEGER NOT NULL,
    source TEXT NOT NULL,
    value REAL NOT NULL,
    is_official INTEGER NOT NULL CHECK (is_official IN (0, 1)),
    UNIQUE(ts_ms, source)
);
CREATE INDEX IF NOT EXISTS idx_reference_ts ON reference_ticks(ts_ms);

CREATE TABLE IF NOT EXISTS book_ticks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_ms INTEGER NOT NULL,
    event_slug TEXT NOT NULL REFERENCES markets(event_slug),
    token_id TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('Up', 'Down')),
    best_bid REAL,
    best_ask REAL,
    bid_depth_1c REAL NOT NULL,
    ask_depth_1c REAL NOT NULL,
    bids_json TEXT NOT NULL,
    asks_json TEXT NOT NULL,
    book_hash TEXT,
    UNIQUE(ts_ms, token_id)
);
CREATE INDEX IF NOT EXISTS idx_books_market_time ON book_ticks(event_slug, ts_ms);
"""


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)

    def close(self) -> None:
        self._db.close()

    def upsert_market(self, market: Market, now_ms: int) -> None:
        with self._lock, self._db:
            self._db.execute(
                """
                INSERT INTO markets VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(event_slug) DO UPDATE SET
                    market_id=excluded.market_id,
                    condition_id=excluded.condition_id,
                    description=excluded.description,
                    resolved_outcome=COALESCE(excluded.resolved_outcome, markets.resolved_outcome),
                    updated_at_ms=excluded.updated_at_ms
                """,
                (
                    market.event_slug,
                    market.market_id,
                    market.condition_id,
                    market.start_ts,
                    market.end_ts,
                    market.up_token,
                    market.down_token,
                    market.description,
                    market.resolved_outcome,
                    now_ms,
                ),
            )

    def add_reference(self, ts_ms: int, source: str, value: float, is_official: bool) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT OR IGNORE INTO reference_ticks(ts_ms, source, value, is_official) VALUES (?, ?, ?, ?)",
                (ts_ms, source, value, int(is_official)),
            )

    def add_books(self, market: Market, received_ms: int, books: list[dict[str, Any]]) -> None:
        outcomes = market.token_outcomes()
        rows: list[tuple[Any, ...]] = []
        for raw in books:
            token = str(raw.get("asset_id") or "")
            if token not in outcomes:
                continue
            # Use local receipt time as the sampling time. The exchange timestamp can
            # remain unchanged while an unchanged book is still valid at a new cutoff.
            ts_ms = received_ms
            bids = normalize_levels(raw.get("bids") or [], asks=False)
            asks = normalize_levels(raw.get("asks") or [], asks=True)
            best_bid = bids[0][0] if bids else None
            best_ask = asks[0][0] if asks else None
            bid_depth = sum(
                size for price, size in bids if best_bid is not None and price >= best_bid - 0.01
            )
            ask_depth = sum(
                size for price, size in asks if best_ask is not None and price <= best_ask + 0.01
            )
            rows.append(
                (
                    ts_ms,
                    market.event_slug,
                    token,
                    outcomes[token],
                    best_bid,
                    best_ask,
                    bid_depth,
                    ask_depth,
                    json.dumps(bids, separators=(",", ":")),
                    json.dumps(asks, separators=(",", ":")),
                    raw.get("hash"),
                )
            )
        if rows:
            with self._lock, self._db:
                self._db.executemany(
                    """
                    INSERT OR IGNORE INTO book_ticks(
                        ts_ms,event_slug,token_id,outcome,best_bid,best_ask,
                        bid_depth_1c,ask_depth_1c,bids_json,asks_json,book_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    rows,
                )

    def counts(self) -> dict[str, int]:
        return {
            table: int(self._db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in ("markets", "reference_ticks", "book_ticks")
        }

    def unresolved_slugs(self) -> list[str]:
        rows = self._db.execute(
            "SELECT event_slug FROM markets WHERE resolved_outcome IS NULL ORDER BY start_ts"
        ).fetchall()
        return [str(row[0]) for row in rows]
