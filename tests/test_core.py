from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tailsweep.backtest import run_backtest
from tailsweep.domain import Market
from tailsweep.fees import taker_fee
from tailsweep.orderbook import simulate_buy
from tailsweep.reference import RollingTwap
from tailsweep.storage import Store


class FeeTests(unittest.TestCase):
    def test_crypto_fee_matches_official_table(self) -> None:
        self.assertEqual(taker_fee(100, 0.50), 1.75)
        self.assertEqual(taker_fee(100, 0.30), 1.47)


class FillTests(unittest.TestCase):
    def test_walks_multiple_levels_and_stays_in_budget(self) -> None:
        fill = simulate_buy([(0.40, 10), (0.50, 100)], stake=10)
        self.assertGreater(fill.shares, 10)
        self.assertLessEqual(fill.cost + fill.fee, 10.00001)
        self.assertGreater(fill.average_price, 0.40)

    def test_marks_insufficient_depth(self) -> None:
        fill = simulate_buy([(0.40, 1)], stake=10)
        self.assertFalse(fill.fully_filled)


class TwapTests(unittest.TestCase):
    def test_time_weighting(self) -> None:
        twap = RollingTwap(window_ms=10_000)
        twap.update(0, 100)
        value = twap.update(5_000, 200)
        self.assertEqual(value, 100)
        value = twap.update(10_000, 200)
        self.assertEqual(value, 150)


class BacktestTests(unittest.TestCase):
    def test_resolved_market_runs_end_to_end(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.db"
            store = Store(path)
            market = Market(
                event_slug="btc-updown-5m-1000",
                market_id="1",
                condition_id="0x1",
                start_ts=1000,
                end_ts=1300,
                up_token="up",
                down_token="down",
                description="test",
                resolved_outcome="Up",
            )
            store.upsert_market(market, 1_000_000)
            store.add_reference(1_000_000, "chainlink_twap_60s", 100, True)
            store.add_reference(1_240_000, "chainlink_twap_60s", 101, True)
            store.add_books(
                market,
                1_240_000,
                [
                    {
                        "asset_id": "up",
                        "bids": [{"price": "0.69", "size": "100"}],
                        "asks": [{"price": "0.70", "size": "100"}],
                    }
                ],
            )
            store.close()

            results = run_backtest(path, [60], 25)
            self.assertEqual(len(results), 1)
            self.assertTrue(results[0].won)
            self.assertGreater(results[0].pnl, 0)


if __name__ == "__main__":
    unittest.main()
