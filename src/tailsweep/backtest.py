from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .orderbook import simulate_buy


@dataclass(frozen=True)
class Result:
    slug: str
    cutoff: int
    source_kind: str
    side: str
    won: bool
    shares: float
    spent: float
    pnl: float
    average_price: float
    fully_filled: bool


def _latest_reference(db: sqlite3.Connection, target_ms: int, official: int) -> sqlite3.Row | None:
    return db.execute(
        """
        SELECT * FROM reference_ticks
        WHERE is_official=? AND ts_ms<=? AND ts_ms>=?
        ORDER BY ts_ms DESC LIMIT 1
        """,
        (official, target_ms, target_ms - 5_000),
    ).fetchone()


def _opening_reference(db: sqlite3.Connection, start_ms: int, official: int) -> sqlite3.Row | None:
    return db.execute(
        """
        SELECT * FROM reference_ticks
        WHERE is_official=? AND ts_ms BETWEEN ? AND ?
        ORDER BY ABS(ts_ms-?) LIMIT 1
        """,
        (official, start_ms - 2_000, start_ms + 5_000, start_ms),
    ).fetchone()


def run_backtest(path: Path, cutoffs: list[int], stake: float) -> list[Result]:
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    results: list[Result] = []
    try:
        markets = db.execute(
            "SELECT * FROM markets WHERE resolved_outcome IN ('Up','Down') ORDER BY start_ts"
        ).fetchall()
        for market in markets:
            for official in (1, 0):
                opening = _opening_reference(db, market["start_ts"] * 1000, official)
                if opening is None:
                    continue
                for cutoff in cutoffs:
                    target_ms = (market["end_ts"] - cutoff) * 1000
                    current = _latest_reference(db, target_ms, official)
                    if current is None:
                        continue
                    side = "Up" if current["value"] >= opening["value"] else "Down"
                    book = db.execute(
                        """
                        SELECT * FROM book_ticks
                        WHERE event_slug=? AND outcome=? AND ts_ms<=? AND ts_ms>=?
                        ORDER BY ts_ms DESC LIMIT 1
                        """,
                        (market["event_slug"], side, target_ms, target_ms - 2_000),
                    ).fetchone()
                    if book is None:
                        continue
                    fill = simulate_buy(json.loads(book["asks_json"]), stake)
                    if fill.shares <= 0:
                        continue
                    won = side == market["resolved_outcome"]
                    spent = fill.cost + fill.fee
                    pnl = (fill.shares if won else 0.0) - spent
                    results.append(
                        Result(
                            slug=market["event_slug"],
                            cutoff=cutoff,
                            source_kind="official" if official else "proxy",
                            side=side,
                            won=won,
                            shares=fill.shares,
                            spent=spent,
                            pnl=pnl,
                            average_price=fill.average_price,
                            fully_filled=fill.fully_filled,
                        )
                    )
    finally:
        db.close()
    return results


def format_report(results: list[Result]) -> str:
    if not results:
        return "No eligible resolved markets yet. Collect more markets and refresh their outcomes."
    lines = ["source  cutoff  trades  win_rate  pnl_usdc  roi"]
    keys = sorted({(r.source_kind, r.cutoff) for r in results})
    for source, cutoff in keys:
        rows = [r for r in results if r.source_kind == source and r.cutoff == cutoff]
        wins = sum(r.won for r in rows)
        pnl = sum(r.pnl for r in rows)
        spent = sum(r.spent for r in rows)
        lines.append(
            f"{source:<8} {cutoff:>4}s  {len(rows):>6}  {wins / len(rows):>8.1%}  "
            f"{pnl:>8.2f}  {pnl / spent:>7.1%}"
        )
    return "\n".join(lines)
