from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tailsweep.backtest import (
    Result,
    format_eligibility_report,
    format_latency_sweep,
    format_report,
    run_backtest,
    run_backtest_detailed,
    run_latency_sweep,
    summarize_results,
)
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
            store.add_books(
                market,
                1_240_250,
                [
                    {
                        "asset_id": "up",
                        "bids": [{"price": "0.79", "size": "100"}],
                        "asks": [{"price": "0.80", "size": "100"}],
                    }
                ],
            )
            missing_book_market = Market(
                event_slug="btc-updown-5m-1600",
                market_id="2",
                condition_id="0x2",
                start_ts=1600,
                end_ts=1900,
                up_token="up-2",
                down_token="down-2",
                description="missing book test",
                resolved_outcome="Up",
            )
            store.upsert_market(missing_book_market, 1_600_000)
            store.add_reference(1_600_000, "chainlink_twap_60s", 100, True)
            store.add_reference(1_840_000, "chainlink_twap_60s", 101, True)
            store.close()

            results = run_backtest(path, [60], 25)
            self.assertEqual(len(results), 1)
            self.assertTrue(results[0].won)
            self.assertGreater(results[0].pnl, 0)

            detailed = run_backtest_detailed(path, [60], 25)
            official = next(
                row for row in detailed.eligibility if row.source_kind == "official"
            )
            proxy = next(row for row in detailed.eligibility if row.source_kind == "proxy")
            self.assertEqual(official.candidate_markets, 2)
            self.assertEqual(official.eligible, 1)
            self.assertEqual(official.missing_book, 1)
            self.assertEqual(proxy.missing_opening_reference, 2)
            self.assertEqual(
                official.candidate_markets,
                official.eligible
                + official.missing_opening_reference
                + official.missing_cutoff_reference
                + official.missing_book
                + official.no_fill,
            )
            quality_report = format_eligibility_report(detailed.eligibility)
            self.assertIn("missing_book", quality_report)
            self.assertIn("partial_fills", quality_report)

            delayed = run_backtest_detailed(
                path, [60], 25, execution_latency_ms=200
            )
            self.assertEqual(len(delayed.results), 1)
            self.assertAlmostEqual(delayed.results[0].average_price, 0.80)
            self.assertEqual(delayed.results[0].execution_latency_ms, 200)

            sweep = run_latency_sweep(
                path,
                [60],
                25,
                [200, 0, 200],
                bootstrap_samples=100,
                bootstrap_block_size=2,
                seed=42,
            )
            repeated = run_latency_sweep(
                path,
                [60],
                25,
                [0, 200],
                bootstrap_samples=100,
                bootstrap_block_size=2,
                seed=42,
            )
            self.assertEqual(sweep, repeated)
            official_sweep = [row for row in sweep if row.source_kind == "official"]
            self.assertEqual([row.latency_ms for row in official_sweep], [0, 200])
            self.assertTrue(all(row.common_markets == 1 for row in official_sweep))
            self.assertTrue(all(row.eligible_at_latency == 1 for row in official_sweep))
            self.assertGreater(official_sweep[0].roi, official_sweep[1].roi)
            self.assertEqual(official_sweep[0].roi_delta, 0)
            self.assertLess(official_sweep[1].roi_delta, 0)
            self.assertAlmostEqual(
                official_sweep[1].roi_delta_ci_low, official_sweep[1].roi_delta
            )
            self.assertAlmostEqual(
                official_sweep[1].roi_delta_ci_high, official_sweep[1].roi_delta
            )
            sweep_report = format_latency_sweep(sweep)
            self.assertIn("common_roi", sweep_report)
            self.assertIn("delta_95%_ci", sweep_report)
            self.assertIn("Common support", sweep_report)
            self.assertIn("Exploratory warning", sweep_report)
            self.assertIn("samples=[100]", sweep_report)
            self.assertIn("block_sizes=[2]", sweep_report)

    def test_rejects_negative_execution_latency(self) -> None:
        with self.assertRaises(ValueError):
            run_backtest_detailed(Path("unused.db"), [60], 25, execution_latency_ms=-1)

    def test_rejects_empty_latency_sweep(self) -> None:
        with self.assertRaises(ValueError):
            run_latency_sweep(Path("unused.db"), [60], 25, [])

    def test_rejects_invalid_latency_bootstrap_configuration(self) -> None:
        with self.assertRaises(ValueError):
            run_latency_sweep(
                Path("unused.db"), [60], 25, [0, 200], bootstrap_samples=0
            )
        with self.assertRaises(ValueError):
            run_latency_sweep(
                Path("unused.db"),
                [60],
                25,
                [0, 200],
                bootstrap_block_size=0,
            )


class StatisticalReportTests(unittest.TestCase):
    @staticmethod
    def _result(slug: str, pnl: float, won: bool) -> Result:
        return Result(
            slug=slug,
            market_start_ts=0,
            cutoff=60,
            source_kind="official",
            side="Up",
            won=won,
            shares=25 + pnl,
            spent=25,
            pnl=pnl,
            average_price=0.5,
            fully_filled=True,
            execution_latency_ms=0,
        )

    def test_bootstrap_summary_is_reproducible_and_contains_point_estimate(self) -> None:
        results = [self._result("a", 10, True), self._result("b", -5, False)]
        first = summarize_results(results, bootstrap_samples=1_000, seed=42)[0]
        second = summarize_results(results, bootstrap_samples=1_000, seed=42)[0]

        self.assertEqual(first, second)
        self.assertAlmostEqual(first.roi, 0.10)
        self.assertLessEqual(first.roi_ci_low, first.roi)
        self.assertGreaterEqual(first.roi_ci_high, first.roi)

        blocked = summarize_results(
            results, bootstrap_samples=100, bootstrap_block_size=2, seed=42
        )[0]
        self.assertAlmostEqual(blocked.roi_ci_low, blocked.roi)
        self.assertAlmostEqual(blocked.roi_ci_high, blocked.roi)

    def test_report_labels_method_and_small_samples(self) -> None:
        report = format_report(
            [self._result("a", 10, True), self._result("b", -5, False)],
            bootstrap_samples=100,
            bootstrap_block_size=2,
            seed=42,
        )

        self.assertIn("roi_95%_ci", report)
        self.assertIn("Exploratory warning", report)
        self.assertIn("samples=100", report)
        self.assertIn("seed=42", report)
        self.assertIn("block_size=2", report)
        self.assertIn("latency_ms=[0]", report)

    def test_rejects_invalid_bootstrap_configuration(self) -> None:
        with self.assertRaises(ValueError):
            summarize_results([self._result("a", 1, True)], bootstrap_samples=0)
        with self.assertRaises(ValueError):
            summarize_results(
                [self._result("a", 1, True)], bootstrap_block_size=0
            )


if __name__ == "__main__":
    unittest.main()

