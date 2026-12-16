from __future__ import annotations

import csv
import hashlib
import json
import math
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory

from tailsweep.backtest import (
    Eligibility,
    Result,
    _paired_bootstrap_latency_harm_probabilities,
    format_direction_economic_benchmark,
    format_eligibility_report,
    format_latency_sweep,
    format_report,
    format_stake_sweep,
    format_walk_forward,
    run_backtest,
    run_backtest_detailed,
    run_direction_economic_benchmark,
    run_latency_sweep,
    run_stake_sweep,
    run_walk_forward,
    summarize_calibration_bins,
    summarize_directional_calibration,
    summarize_fee_stress,
    summarize_results,
    summarize_signal_benchmarks,
)
from tailsweep.domain import Market
from tailsweep.export import (
    analysis_fingerprint,
    database_sha256,
    detect_code_revision,
    latency_sweep_fingerprint,
    stake_sweep_fingerprint,
    verify_calibration_export,
    verify_latency_sweep_csv,
    verify_stake_sweep_csv,
    verify_walk_forward_manifest,
    write_calibration_chart,
    write_calibration_csv,
    write_latency_sweep_chart,
    write_latency_sweep_csv,
    write_stake_sweep_chart,
    write_stake_sweep_csv,
    write_walk_forward_export,
)
from tailsweep.fees import taker_fee
from tailsweep.orderbook import simulate_buy
from tailsweep.reference import RollingTwap
from tailsweep.storage import Store


class ContinuousIntegrationTests(unittest.TestCase):
    def test_research_protocol_discloses_ai_assistance_and_preregistration(self) -> None:
        root = Path(__file__).resolve().parents[1]
        readme = (root / "README.md").read_text(encoding="utf-8")
        protocol = (root / "RESEARCH_PROTOCOL.md").read_text(encoding="utf-8")

        self.assertIn("[RESEARCH_PROTOCOL.md](RESEARCH_PROTOCOL.md)", readme)
        self.assertIn("AI 工具协助", readme)
        self.assertIn("AI-assisted research", protocol)
        self.assertIn("database_sha256", protocol)
        self.assertIn("code_commit_sha", protocol)
        self.assertIn("practical_effect_hurdles", protocol)
        self.assertIn("must not be interpreted", protocol)
        self.assertIn("do not replace missing observations", protocol)

    def test_ci_pins_actions_and_runs_declared_quality_checks(self) -> None:
        workflow = (
            Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"
        ).read_text(encoding="utf-8")

        self.assertIn("push:", workflow)
        self.assertIn("pull_request:", workflow)
        self.assertIn("contents: read", workflow)
        self.assertIn('python-version: ["3.11", "3.12"]', workflow)
        self.assertIn(
            "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1",
            workflow,
        )
        self.assertIn(
            "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 "
            "# v7.1.0",
            workflow,
        )
        self.assertIn('python -m pip install -e ".[dev]"', workflow)
        self.assertIn("python -m pytest -q", workflow)
        self.assertIn("python -m ruff check .", workflow)
        self.assertIn("python -m compileall -q src tests", workflow)
        self.assertNotIn("secrets.", workflow)


class FeeTests(unittest.TestCase):
    def test_crypto_fee_matches_official_table(self) -> None:
        self.assertEqual(taker_fee(100, 0.50), 1.75)
        self.assertEqual(taker_fee(100, 0.30), 1.47)


class FillTests(unittest.TestCase):
    def test_walks_multiple_levels_and_stays_in_budget(self) -> None:
        fill = simulate_buy([(0.40, 10), (0.50, 100)], stake=10)
        self.assertGreater(fill.shares, 10)
        self.assertLessEqual(fill.cost + fill.fee, 10.00001)
        self.assertEqual(fill.best_price, 0.40)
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
            store.add_reference(1_001_000, "chainlink_twap_60s", 100, True)
            store.add_reference(1_238_000, "chainlink_twap_60s", 101, True)
            store.add_books(
                market,
                1_240_000,
                [
                    {
                        "asset_id": "up",
                        "bids": [{"price": "0.69", "size": "100"}],
                        "asks": [
                            {"price": "0.70", "size": "40"},
                            {"price": "0.80", "size": "50"},
                        ],
                    },
                    {
                        "asset_id": "down",
                        "bids": [{"price": "0.19", "size": "100"}],
                        "asks": [{"price": "0.20", "size": "100"}],
                    },
                ],
            )
            store.add_books(
                market,
                1_240_250,
                [
                    {
                        "asset_id": "up",
                        "bids": [{"price": "0.79", "size": "100"}],
                        "asks": [{"price": "0.80", "size": "10"}],
                    },
                    {
                        "asset_id": "down",
                        "bids": [{"price": "0.24", "size": "100"}],
                        "asks": [{"price": "0.25", "size": "100"}],
                    },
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
            unresolved_market = Market(
                event_slug="btc-updown-5m-1900",
                market_id="3",
                condition_id="0x3",
                start_ts=1900,
                end_ts=2200,
                up_token="up-3",
                down_token="down-3",
                description="unresolved coverage test",
                resolved_outcome=None,
            )
            store.upsert_market(unresolved_market, 1_900_000)
            store.close()

            results = run_backtest(path, [60], 25)
            self.assertEqual(len(results), 1)
            self.assertTrue(results[0].won)
            self.assertGreater(results[0].pnl, 0)
            self.assertEqual(results[0].slippage_bps, 0.0)
            self.assertAlmostEqual(results[0].fee_bps, 210.0, places=2)
            self.assertEqual(results[0].book_wait_ms, 0)
            self.assertEqual(results[0].reference_age_ms, 2_000)
            self.assertEqual(results[0].opening_reference_offset_ms, 1_000)

            detailed = run_backtest_detailed(path, [60], 25)
            official = next(
                row for row in detailed.eligibility if row.source_kind == "official"
            )
            proxy = next(row for row in detailed.eligibility if row.source_kind == "proxy")
            self.assertEqual(official.candidate_markets, 2)
            self.assertEqual(official.database_markets, 3)
            self.assertAlmostEqual(official.resolution_rate, 2 / 3)
            self.assertEqual(official.timeline_start_ts, 1_000)
            self.assertEqual(official.timeline_end_ts, 1_900)
            self.assertEqual(official.observed_time_slots, 3)
            self.assertEqual(official.expected_time_slots, 4)
            self.assertEqual(official.missing_time_slots, 1)
            self.assertEqual(official.longest_missing_run_slots, 1)
            self.assertEqual(official.irregular_time_slots, 0)
            self.assertEqual(official.timeline_coverage_rate, 0.75)
            self.assertEqual(official.eligible, 1)
            self.assertEqual(official.eligible_rate, 0.5)
            self.assertEqual(official.excluded_opening_offset, 0)
            self.assertEqual(official.excluded_reference_age, 0)
            self.assertEqual(official.partial_fill_rate, 0.0)
            self.assertAlmostEqual(official.mean_stake_utilization, 1.0, places=6)
            self.assertEqual(official.missing_book, 1)
            self.assertEqual(proxy.missing_opening_reference, 2)
            self.assertEqual(proxy.eligible_rate, 0.0)
            self.assertIsNone(proxy.partial_fill_rate)
            self.assertIsNone(proxy.mean_stake_utilization)
            self.assertEqual(
                official.candidate_markets,
                official.eligible
                + official.missing_opening_reference
                + official.excluded_opening_offset
                + official.missing_cutoff_reference
                + official.excluded_reference_age
                + official.missing_book
                + official.no_fill,
            )

            economic = run_direction_economic_benchmark(
                path,
                [60],
                25,
                signal_results=detailed.results,
                bootstrap_samples=100,
                bootstrap_block_size=2,
                seed=42,
                minimum_roi_improvement=0.005,
            )
            economic_official = next(
                row for row in economic if row.source_kind == "official"
            )
            self.assertEqual(economic_official.signal_eligible, 1)
            self.assertEqual(economic_official.always_up_eligible, 1)
            self.assertEqual(economic_official.always_down_eligible, 1)
            self.assertEqual(economic_official.common_markets, 1)
            self.assertEqual(economic_official.signal_retention_rate, 1.0)
            self.assertEqual(economic_official.signal_eligible_up_choice_rate, 1.0)
            self.assertEqual(economic_official.common_signal_up_choice_rate, 1.0)
            self.assertEqual(economic_official.signal_up_choice_shift, 0.0)
            self.assertEqual(economic_official.signal_eligible_outcome_up_rate, 1.0)
            self.assertEqual(economic_official.common_outcome_up_rate, 1.0)
            self.assertEqual(economic_official.outcome_up_rate_shift, 0.0)
            self.assertEqual(
                economic_official.signal_roi, economic_official.always_up_roi
            )
            self.assertEqual(economic_official.roi_delta_vs_up, 0.0)
            self.assertEqual(economic_official.minimum_roi_improvement, 0.005)
            self.assertEqual(economic_official.up_hurdle_exceedance_rate, 0.0)
            self.assertGreater(economic_official.roi_delta_vs_down, 0.0)
            self.assertEqual(economic_official.down_hurdle_exceedance_rate, 1.0)
            self.assertEqual(economic_official.roi_delta_vs_best_fixed, 0.0)
            self.assertEqual(economic_official.roi_delta_vs_best_fixed_ci_low, 0.0)
            self.assertEqual(economic_official.roi_delta_vs_best_fixed_ci_high, 0.0)
            self.assertEqual(economic_official.both_hurdle_exceedance_rate, 0.0)
            self.assertAlmostEqual(
                economic_official.roi_delta_vs_down_ci_low,
                economic_official.roi_delta_vs_down,
            )
            self.assertAlmostEqual(
                economic_official.roi_delta_vs_down_ci_high,
                economic_official.roi_delta_vs_down,
            )
            economic_proxy = next(
                row for row in economic if row.source_kind == "proxy"
            )
            self.assertEqual(economic_proxy.common_markets, 0)
            self.assertIsNone(economic_proxy.signal_roi)
            economic_report = format_direction_economic_benchmark(economic)
            self.assertIn("economic_direction", economic_report)
            self.assertIn("Common support", economic_report)
            self.assertIn("observed asks, depth, slippage", economic_report)
            self.assertIn("Degenerate bootstrap warning", economic_report)
            self.assertIn("p_clear_up", economic_report)
            self.assertIn("delta_vs_best_95%_ci", economic_report)
            self.assertIn("p_clear_both", economic_report)
            self.assertIn("inside every shared bootstrap draw", economic_report)
            self.assertIn("support_selection", economic_report)
            self.assertIn("descriptive missingness diagnostics", economic_report)
            self.assertIn("hurdle_bps=50.0", economic_report)
            self.assertIn("not a p-value", economic_report)
            quality_report = format_eligibility_report(detailed.eligibility)
            self.assertIn("missing_book", quality_report)
            self.assertIn("partial_fills", quality_report)
            self.assertIn("eligible_rate", quality_report)
            self.assertIn("resolved_rate", quality_report)
            self.assertIn("partial_rate", quality_report)
            self.assertIn("mean_stake_use", quality_report)
            self.assertIn("timeline", quality_report)
            self.assertIn("missing_slots", quality_report)
            self.assertIn("longest_gap", quality_report)
            self.assertIn("irregular_slots", quality_report)
            self.assertIn("3/4=75.0%", quality_report)
            self.assertIn("collection outages", quality_report)
            self.assertIn("66.7%", quality_report)
            self.assertIn("50.0%", quality_report)

            empty_quality_report = format_eligibility_report(
                [
                    Eligibility(
                        source_kind="official",
                        cutoff=60,
                        database_markets=0,
                        candidate_markets=0,
                        resolution_rate=None,
                        eligible=0,
                        eligible_rate=None,
                        missing_opening_reference=0,
                        excluded_opening_offset=0,
                        missing_cutoff_reference=0,
                        excluded_reference_age=0,
                        missing_book=0,
                        no_fill=0,
                        partial_fills=0,
                        partial_fill_rate=None,
                        mean_stake_utilization=None,
                    )
                ]
            )
            self.assertIn("n/a", empty_quality_report)

            partial_quality_report = format_eligibility_report(
                [
                    Eligibility(
                        source_kind="official",
                        cutoff=60,
                        database_markets=2,
                        candidate_markets=2,
                        resolution_rate=1.0,
                        eligible=2,
                        eligible_rate=1.0,
                        missing_opening_reference=0,
                        excluded_opening_offset=0,
                        missing_cutoff_reference=0,
                        excluded_reference_age=0,
                        missing_book=0,
                        no_fill=0,
                        partial_fills=1,
                        partial_fill_rate=0.5,
                        mean_stake_utilization=0.75,
                    )
                ]
            )
            self.assertIn("50.0%", partial_quality_report)
            self.assertIn("75.0%", partial_quality_report)

            aligned = run_backtest_detailed(
                path, [60], 25, max_opening_offset_ms=0
            )
            aligned_official = next(
                row
                for row in aligned.eligibility
                if row.source_kind == "official"
            )
            self.assertEqual(aligned.results, [])
            self.assertEqual(aligned_official.excluded_opening_offset, 1)
            self.assertEqual(aligned_official.missing_book, 1)
            self.assertIn("excluded_open", format_eligibility_report(aligned.eligibility))

            fresh = run_backtest_detailed(
                path, [60], 25, max_reference_age_ms=1_000
            )
            fresh_official = next(
                row for row in fresh.eligibility if row.source_kind == "official"
            )
            self.assertEqual(fresh.results, [])
            self.assertEqual(fresh_official.excluded_reference_age, 1)
            self.assertEqual(fresh_official.missing_book, 1)
            self.assertIn("excluded_ref", format_eligibility_report(fresh.eligibility))

            delayed = run_backtest_detailed(
                path, [60], 25, execution_latency_ms=200
            )
            self.assertEqual(len(delayed.results), 1)
            self.assertAlmostEqual(delayed.results[0].average_price, 0.80)
            self.assertEqual(delayed.results[0].execution_latency_ms, 200)
            self.assertEqual(delayed.results[0].book_wait_ms, 50)

            sweep = run_latency_sweep(
                path,
                [60],
                25,
                [200, 0, 200],
                bootstrap_samples=100,
                bootstrap_block_size=2,
                seed=42,
                minimum_roi_degradation=0.005,
                minimum_entry_cost_increase_bps=100.0,
                minimum_stake_utilization_decline=0.1,
            )
            repeated = run_latency_sweep(
                path,
                [60],
                25,
                [0, 200],
                bootstrap_samples=100,
                bootstrap_block_size=2,
                seed=42,
                minimum_roi_degradation=0.005,
                minimum_entry_cost_increase_bps=100.0,
                minimum_stake_utilization_decline=0.1,
            )
            self.assertEqual(sweep, repeated)
            official_sweep = [row for row in sweep if row.source_kind == "official"]
            self.assertEqual([row.latency_ms for row in official_sweep], [0, 200])
            self.assertTrue(all(row.common_markets == 1 for row in official_sweep))
            self.assertTrue(all(row.eligible_at_latency == 1 for row in official_sweep))
            self.assertTrue(
                all(row.common_retention_rate == 1.0 for row in official_sweep)
            )
            self.assertAlmostEqual(
                official_sweep[0].mean_stake_utilization, 1.0, places=6
            )
            self.assertLess(official_sweep[1].mean_stake_utilization, 0.5)
            self.assertEqual(official_sweep[0].stake_utilization_delta, 0.0)
            self.assertLess(official_sweep[1].stake_utilization_delta, 0.0)
            self.assertEqual(
                official_sweep[0].minimum_stake_utilization_decline, 0.1
            )
            self.assertEqual(
                official_sweep[0].stake_utilization_decline_probability, 0.0
            )
            self.assertEqual(
                official_sweep[1].stake_utilization_decline_probability, 1.0
            )
            for row in official_sweep:
                self.assertAlmostEqual(
                    row.stake_utilization_delta_ci_low,
                    row.stake_utilization_delta,
                )
                self.assertAlmostEqual(
                    row.stake_utilization_delta_ci_high,
                    row.stake_utilization_delta,
                )
            proxy_sweep = [row for row in sweep if row.source_kind == "proxy"]
            self.assertTrue(
                all(row.common_retention_rate is None for row in proxy_sweep)
            )
            self.assertGreater(official_sweep[0].roi, official_sweep[1].roi)
            self.assertIsNotNone(official_sweep[0].entry_cost_per_share)
            self.assertIsNotNone(official_sweep[1].entry_cost_per_share)
            self.assertEqual(official_sweep[0].entry_cost_delta_bps, 0.0)
            self.assertGreater(official_sweep[1].entry_cost_delta_bps, 0.0)
            self.assertEqual(
                official_sweep[0].minimum_entry_cost_increase_bps, 100.0
            )
            self.assertEqual(
                official_sweep[0].entry_cost_increase_probability, 0.0
            )
            self.assertEqual(
                official_sweep[1].entry_cost_increase_probability, 1.0
            )
            for row in official_sweep:
                self.assertAlmostEqual(
                    row.entry_cost_delta_ci_low,
                    row.entry_cost_delta_bps,
                )
                self.assertAlmostEqual(
                    row.entry_cost_delta_ci_high,
                    row.entry_cost_delta_bps,
                )
            self.assertEqual(official_sweep[0].roi_delta, 0)
            self.assertLess(official_sweep[1].roi_delta, 0)
            self.assertEqual(official_sweep[0].minimum_roi_degradation, 0.005)
            self.assertEqual(official_sweep[0].degradation_probability, 0.0)
            self.assertEqual(official_sweep[1].degradation_probability, 1.0)
            self.assertEqual(official_sweep[0].joint_harm_probability, 0.0)
            self.assertEqual(official_sweep[1].joint_harm_probability, 1.0)
            for row in official_sweep:
                self.assertLessEqual(
                    row.joint_harm_probability,
                    min(
                        row.stake_utilization_decline_probability,
                        row.entry_cost_increase_probability,
                        row.degradation_probability,
                    ),
                )
            self.assertAlmostEqual(
                official_sweep[1].roi_delta_ci_low, official_sweep[1].roi_delta
            )
            self.assertAlmostEqual(
                official_sweep[1].roi_delta_ci_high, official_sweep[1].roi_delta
            )
            sweep_report = format_latency_sweep(sweep)
            self.assertIn("common_roi", sweep_report)
            self.assertIn("retained", sweep_report)
            self.assertIn("100.0%", sweep_report)
            self.assertIn("retained=common/eligible", sweep_report)
            self.assertIn("delta_95%_ci", sweep_report)
            self.assertIn("entry_cost", sweep_report)
            self.assertIn("stake_use", sweep_report)
            self.assertIn("use_delta_95%_ci", sweep_report)
            self.assertIn("p_use_down", sweep_report)
            self.assertIn("Execution depth", sweep_report)
            self.assertIn("entry_delta_bps", sweep_report)
            self.assertIn("entry_delta_95%_ci", sweep_report)
            self.assertIn("p_cost_up", sweep_report)
            self.assertIn("Execution cost", sweep_report)
            self.assertIn("p_degrade", sweep_report)
            self.assertIn("p_joint", sweep_report)
            self.assertIn("Joint practical harm", sweep_report)
            self.assertIn("Common support", sweep_report)
            self.assertIn("Exploratory warning", sweep_report)
            self.assertIn("Degenerate bootstrap warning", sweep_report)
            self.assertIn("samples=[100]", sweep_report)
            self.assertIn("block_sizes=[2]", sweep_report)
            self.assertIn("degradation_hurdle_bps=[50.0]", sweep_report)
            self.assertIn(
                "entry_cost_increase_hurdle_bps=[100.0]", sweep_report
            )
            self.assertIn(
                "stake_utilization_decline_hurdle_pp=[10.0]", sweep_report
            )
            latency_chart = Path(directory) / "latency_sweep.svg"
            repeated_latency_chart = Path(directory) / "latency_sweep_repeated.svg"
            latency_csv = Path(directory) / "latency_sweep.csv"
            repeated_latency_csv = Path(directory) / "latency_sweep_repeated.csv"
            latency_fingerprint_kwargs = {
                "software_version": "0.test",
                "code_revision": "a" * 40,
                "database_digest": database_sha256(path),
                "requested_cutoffs": [60],
                "requested_latencies_ms": [0, 200],
                "stake": 25,
                "max_opening_offset_ms": None,
                "max_reference_age_ms": None,
                "bootstrap_samples": 100,
                "bootstrap_block_size": 2,
                "seed": 42,
                "minimum_roi_degradation": 0.005,
                "minimum_entry_cost_increase_bps": 100.0,
                "minimum_stake_utilization_decline": 0.1,
            }
            latency_fingerprint = latency_sweep_fingerprint(
                sweep, **latency_fingerprint_kwargs
            )
            reordered_latency_fingerprint = latency_sweep_fingerprint(
                list(reversed(sweep)), **latency_fingerprint_kwargs
            )
            changed_latency_fingerprint = latency_sweep_fingerprint(
                sweep,
                **(latency_fingerprint_kwargs | {"stake": 26}),
            )
            self.assertEqual(latency_fingerprint, reordered_latency_fingerprint)
            self.assertNotEqual(
                latency_fingerprint, changed_latency_fingerprint
            )
            write_latency_sweep_csv(
                sweep, latency_csv, **latency_fingerprint_kwargs
            )
            write_latency_sweep_csv(
                list(reversed(repeated)),
                repeated_latency_csv,
                **latency_fingerprint_kwargs,
            )
            self.assertEqual(
                latency_csv.read_bytes(), repeated_latency_csv.read_bytes()
            )
            with latency_csv.open(encoding="utf-8", newline="") as handle:
                latency_reader = csv.DictReader(handle)
                latency_fieldnames = latency_reader.fieldnames
                latency_export_rows = list(latency_reader)
            self.assertEqual(len(latency_export_rows), len(sweep))
            self.assertTrue(
                all(
                    row["analysis_fingerprint"] == latency_fingerprint
                    for row in latency_export_rows
                )
            )
            self.assertEqual(latency_export_rows[0]["schema_version"], "4")
            self.assertEqual(
                latency_export_rows[0]["requested_latencies_ms"], "[0,200]"
            )
            self.assertIn("entry_cost_delta_ci_low", latency_export_rows[0])
            self.assertIn("mean_stake_utilization", latency_export_rows[0])
            self.assertIn("stake_utilization_delta_ci_low", latency_export_rows[0])
            self.assertIn(
                "stake_utilization_decline_probability", latency_export_rows[0]
            )
            self.assertIn("joint_harm_probability", latency_export_rows[0])
            self.assertIn("degradation_probability", latency_export_rows[0])
            self.assertNotIn("slug", latency_export_rows[0])
            verified_latency_fingerprint, latency_database_verified = (
                verify_latency_sweep_csv(latency_csv)
            )
            self.assertEqual(verified_latency_fingerprint, latency_fingerprint)
            self.assertFalse(latency_database_verified)
            verified_latency_fingerprint, latency_database_verified = (
                verify_latency_sweep_csv(latency_csv, database_path=path)
            )
            self.assertEqual(verified_latency_fingerprint, latency_fingerprint)
            self.assertTrue(latency_database_verified)
            self.assertIsNotNone(latency_fieldnames)

            v4_latency_fields = {"joint_harm_probability"}
            v3_latency_fields = {
                "minimum_stake_utilization_decline",
                "stake_utilization_decline_probability",
            }
            v2_latency_fields = {
                "mean_stake_utilization",
                "stake_utilization_delta",
                "stake_utilization_delta_ci_low",
                "stake_utilization_delta_ci_high",
            }

            legacy_v3_csv = Path(directory) / "latency_sweep_v3.csv"
            legacy_v3_fingerprint = latency_sweep_fingerprint(
                sweep, **latency_fingerprint_kwargs, schema_version=3
            )
            legacy_v3_fieldnames = [
                field for field in latency_fieldnames if field not in v4_latency_fields
            ]
            legacy_v3_rows = []
            for exported_row in latency_export_rows:
                legacy_row = {
                    field: value
                    for field, value in exported_row.items()
                    if field not in v4_latency_fields
                }
                legacy_row["schema_version"] = "3"
                legacy_row["analysis_fingerprint"] = legacy_v3_fingerprint
                legacy_v3_rows.append(legacy_row)
            with legacy_v3_csv.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=legacy_v3_fieldnames,
                    lineterminator="\n",
                )
                writer.writeheader()
                writer.writerows(legacy_v3_rows)
            verified_legacy_v3_fingerprint, _ = verify_latency_sweep_csv(
                legacy_v3_csv
            )
            self.assertEqual(
                verified_legacy_v3_fingerprint, legacy_v3_fingerprint
            )

            legacy_v2_csv = Path(directory) / "latency_sweep_v2.csv"
            legacy_v2_fingerprint = latency_sweep_fingerprint(
                sweep, **latency_fingerprint_kwargs, schema_version=2
            )
            legacy_v2_fieldnames = [
                field
                for field in latency_fieldnames
                if field not in v3_latency_fields | v4_latency_fields
            ]
            legacy_v2_rows = []
            for exported_row in latency_export_rows:
                legacy_row = {
                    field: value
                    for field, value in exported_row.items()
                    if field not in v3_latency_fields | v4_latency_fields
                }
                legacy_row["schema_version"] = "2"
                legacy_row["analysis_fingerprint"] = legacy_v2_fingerprint
                legacy_v2_rows.append(legacy_row)
            with legacy_v2_csv.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=legacy_v2_fieldnames,
                    lineterminator="\n",
                )
                writer.writeheader()
                writer.writerows(legacy_v2_rows)
            verified_legacy_v2_fingerprint, _ = verify_latency_sweep_csv(
                legacy_v2_csv
            )
            self.assertEqual(
                verified_legacy_v2_fingerprint, legacy_v2_fingerprint
            )

            legacy_latency_csv = Path(directory) / "latency_sweep_v1.csv"
            legacy_latency_fingerprint = latency_sweep_fingerprint(
                sweep, **latency_fingerprint_kwargs, schema_version=1
            )
            legacy_latency_fieldnames = [
                field
                for field in latency_fieldnames
                if field not in v2_latency_fields | v3_latency_fields | v4_latency_fields
            ]
            legacy_latency_rows = []
            for exported_row in latency_export_rows:
                legacy_row = {
                    field: value
                    for field, value in exported_row.items()
                    if field not in v2_latency_fields | v3_latency_fields | v4_latency_fields
                }
                legacy_row["schema_version"] = "1"
                legacy_row["analysis_fingerprint"] = legacy_latency_fingerprint
                legacy_latency_rows.append(legacy_row)
            with legacy_latency_csv.open(
                "w", encoding="utf-8", newline=""
            ) as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=legacy_latency_fieldnames,
                    lineterminator="\n",
                )
                writer.writeheader()
                writer.writerows(legacy_latency_rows)
            verified_legacy_fingerprint, _ = verify_latency_sweep_csv(
                legacy_latency_csv
            )
            self.assertEqual(
                verified_legacy_fingerprint, legacy_latency_fingerprint
            )

            tampered_latency_csv = Path(directory) / "latency_sweep_tampered.csv"
            tampered_latency_rows = [row.copy() for row in latency_export_rows]
            tampered_latency_rows[0]["pnl"] = "999"
            with tampered_latency_csv.open(
                "w", encoding="utf-8", newline=""
            ) as handle:
                writer = csv.DictWriter(
                    handle, fieldnames=latency_fieldnames, lineterminator="\n"
                )
                writer.writeheader()
                writer.writerows(tampered_latency_rows)
            with self.assertRaisesRegex(ValueError, "analysis_fingerprint mismatch"):
                verify_latency_sweep_csv(tampered_latency_csv)

            mismatched_database = Path(directory) / "mismatched.db"
            mismatched_database.write_bytes(b"different snapshot")
            with self.assertRaisesRegex(ValueError, "database_sha256 mismatch"):
                verify_latency_sweep_csv(
                    latency_csv, database_path=mismatched_database
                )
            write_latency_sweep_chart(
                sweep,
                latency_chart,
                analysis_fingerprint=latency_fingerprint,
            )
            write_latency_sweep_chart(
                repeated,
                repeated_latency_chart,
                analysis_fingerprint=latency_fingerprint,
            )
            self.assertEqual(
                latency_chart.read_bytes(), repeated_latency_chart.read_bytes()
            )
            latency_chart_text = latency_chart.read_text(encoding="utf-8")
            ET.fromstring(latency_chart_text)
            self.assertIn("Execution-latency sensitivity", latency_chart_text)
            self.assertIn(
                f'data-analysis-fingerprint="{latency_fingerprint}"',
                latency_chart_text,
            )
            self.assertIn("Execution latency (ms)", latency_chart_text)
            self.assertIn("ROI delta vs baseline (bps)", latency_chart_text)
            self.assertIn("p_cost_up", latency_chart_text)
            self.assertIn("p_use_down", latency_chart_text)
            self.assertIn("p_degrade", latency_chart_text)
            self.assertIn("p_joint", latency_chart_text)
            self.assertIn('data-source-kind="official"', latency_chart_text)
            self.assertIn('data-latency-ms="200"', latency_chart_text)
            self.assertIn('data-common-markets="1"', latency_chart_text)
            self.assertIn("data-stake-use=", latency_chart_text)
            self.assertIn("data-stake-use-delta=", latency_chart_text)
            self.assertIn("data-stake-use-delta-ci-low=", latency_chart_text)
            self.assertIn(
                'data-stake-use-decline-hurdle-pp="10"', latency_chart_text
            )
            self.assertIn(
                "data-stake-use-decline-probability=", latency_chart_text
            )
            self.assertIn("data-entry-cost-delta-bps=", latency_chart_text)
            self.assertIn(
                "data-entry-cost-increase-probability=", latency_chart_text
            )
            self.assertIn(
                "data-roi-degradation-probability=", latency_chart_text
            )
            self.assertIn("data-joint-harm-probability=", latency_chart_text)
            self.assertIn('data-bootstrap-samples="100"', latency_chart_text)
            self.assertNotIn("btc-updown-5m-1000", latency_chart_text)
            with self.assertRaisesRegex(ValueError, "analysis_fingerprint"):
                write_latency_sweep_chart(
                    sweep,
                    latency_chart,
                    analysis_fingerprint="invalid",
                )

            aligned_sweep = run_latency_sweep(
                path,
                [60],
                25,
                [0, 200],
                bootstrap_samples=100,
                max_opening_offset_ms=0,
            )
            self.assertTrue(
                all(row.common_markets == 0 for row in aligned_sweep)
            )

            fresh_sweep = run_latency_sweep(
                path,
                [60],
                25,
                [0, 200],
                bootstrap_samples=100,
                max_reference_age_ms=1_000,
            )
            self.assertTrue(all(row.common_markets == 0 for row in fresh_sweep))
            empty_latency_chart = Path(directory) / "empty_latency_sweep.svg"
            write_latency_sweep_chart(fresh_sweep, empty_latency_chart)
            empty_latency_chart_text = empty_latency_chart.read_text(
                encoding="utf-8"
            )
            ET.fromstring(empty_latency_chart_text)
            self.assertIn(
                "No paired latency effects available", empty_latency_chart_text
            )
            self.assertIn(
                "No result values were imputed.", empty_latency_chart_text
            )
            self.assertNotIn("<polyline", empty_latency_chart_text)

            stake_sweep = run_stake_sweep(
                path,
                [60],
                [100, 25, 100],
                bootstrap_samples=100,
                seed=42,
                minimum_roi_degradation=0.005,
                minimum_all_in_cost_increase_bps=10.0,
                minimum_stake_utilization_decline=0.1,
            )
            official_stakes = [
                row for row in stake_sweep if row.source_kind == "official"
            ]
            self.assertEqual([row.stake for row in official_stakes], [25, 100])
            self.assertTrue(all(row.common_markets == 1 for row in official_stakes))
            self.assertTrue(
                all(row.common_retention_rate == 1.0 for row in official_stakes)
            )
            self.assertEqual(official_stakes[0].full_fill_rate, 1.0)
            self.assertEqual(official_stakes[1].full_fill_rate, 0.0)
            for row in official_stakes:
                self.assertAlmostEqual(row.full_fill_rate_ci_low, row.full_fill_rate)
                self.assertAlmostEqual(row.full_fill_rate_ci_high, row.full_fill_rate)
            self.assertAlmostEqual(
                official_stakes[0].mean_stake_utilization, 1.0, places=5
            )
            self.assertLess(official_stakes[1].mean_stake_utilization, 0.75)
            self.assertEqual(official_stakes[0].stake_utilization_delta, 0.0)
            self.assertLess(official_stakes[1].stake_utilization_delta, 0.0)
            for row in official_stakes:
                self.assertAlmostEqual(
                    row.stake_utilization_delta_ci_low,
                    row.stake_utilization_delta,
                )
                self.assertAlmostEqual(
                    row.stake_utilization_delta_ci_high,
                    row.stake_utilization_delta,
                )
                self.assertEqual(row.minimum_stake_utilization_decline, 0.1)
            self.assertEqual(
                official_stakes[0].stake_utilization_decline_probability, 0.0
            )
            self.assertEqual(
                official_stakes[1].stake_utilization_decline_probability, 1.0
            )
            self.assertIsNotNone(official_stakes[0].all_in_cost_bps)
            self.assertIsNotNone(official_stakes[1].all_in_cost_bps)
            self.assertGreaterEqual(official_stakes[0].all_in_cost_bps, 0)
            self.assertGreaterEqual(official_stakes[1].all_in_cost_bps, 0)
            self.assertEqual(official_stakes[0].all_in_cost_delta_bps, 0.0)
            self.assertIsNotNone(official_stakes[1].all_in_cost_delta_bps)
            for row in official_stakes:
                self.assertAlmostEqual(
                    row.all_in_cost_delta_ci_low, row.all_in_cost_delta_bps
                )
                self.assertAlmostEqual(
                    row.all_in_cost_delta_ci_high, row.all_in_cost_delta_bps
                )
                self.assertEqual(row.minimum_all_in_cost_increase_bps, 10.0)
                self.assertEqual(
                    row.all_in_cost_increase_probability,
                    float(row.all_in_cost_delta_bps > 10.0),
                )
            self.assertEqual(official_stakes[0].roi_delta, 0.0)
            self.assertEqual(official_stakes[0].degradation_probability, 0.0)
            self.assertLess(official_stakes[1].roi_delta, 0.0)
            self.assertEqual(official_stakes[1].degradation_probability, 1.0)
            self.assertAlmostEqual(
                official_stakes[1].roi_delta_ci_low,
                official_stakes[1].roi_delta,
            )
            self.assertAlmostEqual(
                official_stakes[1].roi_delta_ci_high,
                official_stakes[1].roi_delta,
            )
            stake_report = format_stake_sweep(stake_sweep)
            self.assertIn("full_fill", stake_report)
            self.assertIn("full_fill_95%_ci", stake_report)
            self.assertIn("stake_use", stake_report)
            self.assertIn("use_delta", stake_report)
            self.assertIn("use_delta_95%_ci", stake_report)
            self.assertIn("p_use_down", stake_report)
            self.assertIn("all_in_bps", stake_report)
            self.assertIn("all_in_delta", stake_report)
            self.assertIn("all_in_delta_95%_ci", stake_report)
            self.assertIn("p_cost_up", stake_report)
            self.assertIn("Common support", stake_report)
            self.assertIn("Exploratory warning", stake_report)
            self.assertIn("delta_95%_ci", stake_report)
            self.assertIn("Degenerate bootstrap warning", stake_report)
            self.assertIn("samples=[100]", stake_report)
            self.assertIn("p_degrade", stake_report)
            self.assertIn("degradation_hurdle_bps=[50.0]", stake_report)
            self.assertIn("all_in_increase_hurdle_bps=[10.0]", stake_report)
            self.assertIn("utilization_decline_hurdle_pp=[10.0]", stake_report)

            stake_csv = Path(directory) / "stake_sweep.csv"
            repeated_csv = Path(directory) / "stake_sweep_repeated.csv"
            changed_csv = Path(directory) / "stake_sweep_changed.csv"
            stake_chart = Path(directory) / "stake_sweep.svg"
            repeated_chart = Path(directory) / "stake_sweep_repeated.svg"
            export_kwargs = {
                "software_version": "0.test",
                "code_revision": "a" * 40,
                "database_digest": database_sha256(path),
                "requested_cutoffs": [60],
                "requested_stakes": [100, 25, 100],
                "execution_latency_ms": 0,
                "max_opening_offset_ms": None,
                "max_reference_age_ms": None,
            }
            write_stake_sweep_csv(
                stake_sweep, stake_csv, **export_kwargs
            )
            write_stake_sweep_csv(
                stake_sweep, repeated_csv, **export_kwargs
            )
            self.assertEqual(stake_csv.read_bytes(), repeated_csv.read_bytes())
            fingerprint = stake_sweep_fingerprint(
                stake_sweep, **export_kwargs
            )
            changed_kwargs = export_kwargs | {"execution_latency_ms": 1}
            changed_fingerprint = stake_sweep_fingerprint(
                stake_sweep, **changed_kwargs
            )
            write_stake_sweep_csv(
                stake_sweep, changed_csv, **changed_kwargs
            )
            self.assertRegex(fingerprint, r"^[0-9a-f]{64}$")
            self.assertNotEqual(fingerprint, changed_fingerprint)
            self.assertNotEqual(stake_csv.read_bytes(), changed_csv.read_bytes())
            with stake_csv.open(encoding="utf-8", newline="") as handle:
                exported_rows = list(csv.DictReader(handle))
            self.assertEqual(len(exported_rows), len(stake_sweep))
            self.assertEqual(exported_rows[0]["schema_version"], "7")
            self.assertIn("stake_utilization_delta", exported_rows[0])
            self.assertIn("stake_utilization_delta_ci_low", exported_rows[0])
            self.assertIn("stake_utilization_delta_ci_high", exported_rows[0])
            self.assertIn("minimum_stake_utilization_decline", exported_rows[0])
            self.assertIn("stake_utilization_decline_probability", exported_rows[0])
            self.assertIn("full_fill_rate_ci_low", exported_rows[0])
            self.assertIn("full_fill_rate_ci_high", exported_rows[0])
            self.assertIn("all_in_cost_bps", exported_rows[0])
            self.assertIn("all_in_cost_delta_bps", exported_rows[0])
            self.assertIn("all_in_cost_delta_ci_low", exported_rows[0])
            self.assertIn("all_in_cost_delta_ci_high", exported_rows[0])
            self.assertIn("minimum_all_in_cost_increase_bps", exported_rows[0])
            self.assertIn("all_in_cost_increase_probability", exported_rows[0])
            self.assertTrue(
                all(
                    row["analysis_fingerprint"] == fingerprint
                    for row in exported_rows
                )
            )
            self.assertEqual(exported_rows[0]["software_version"], "0.test")
            self.assertEqual(exported_rows[0]["requested_stakes"], "[25,100]")
            self.assertNotIn("slug", exported_rows[0])

            write_stake_sweep_chart(
                stake_sweep, stake_chart, analysis_fingerprint=fingerprint
            )
            write_stake_sweep_chart(
                stake_sweep, repeated_chart, analysis_fingerprint=fingerprint
            )
            self.assertEqual(stake_chart.read_bytes(), repeated_chart.read_bytes())
            chart_text = stake_chart.read_text(encoding="utf-8")
            ET.fromstring(chart_text)
            self.assertIn("Paper-stake sensitivity", chart_text)
            self.assertIn(f'data-analysis-fingerprint="{fingerprint}"', chart_text)
            self.assertIn('data-source-kind="official"', chart_text)
            self.assertIn('data-cutoff="60"', chart_text)
            self.assertIn('data-stake="100"', chart_text)
            self.assertIn("95% CI", chart_text)
            self.assertIn("p_degrade", chart_text)
            self.assertIn("all-in cost", chart_text)
            self.assertIn("all-in cost delta", chart_text)
            self.assertIn("full-fill 95% CI", chart_text)
            self.assertIn("use-delta 95% CI", chart_text)
            self.assertIn("p_use_down", chart_text)
            self.assertIn("p_cost_up", chart_text)
            self.assertIn("data-all-in-bps=", chart_text)
            self.assertIn("data-all-in-delta-bps=", chart_text)
            self.assertIn("data-all-in-increase-hurdle-bps=", chart_text)
            self.assertIn("data-all-in-increase-probability=", chart_text)
            self.assertIn("data-full-fill-ci-low=", chart_text)
            self.assertIn("data-full-fill-ci-high=", chart_text)
            self.assertIn("data-stake-use-delta=", chart_text)
            self.assertIn("data-stake-use-delta-ci-low=", chart_text)
            self.assertIn("data-stake-use-delta-ci-high=", chart_text)
            self.assertIn("data-stake-use-decline-hurdle-pp=", chart_text)
            self.assertIn("data-stake-use-decline-probability=", chart_text)
            self.assertNotIn("btc-updown-5m-1000", chart_text)

            verified_fingerprint, database_verified = verify_stake_sweep_csv(
                stake_csv, database_path=path
            )
            self.assertEqual(verified_fingerprint, fingerprint)
            self.assertTrue(database_verified)

            v7_only_fields = {
                "minimum_stake_utilization_decline",
                "stake_utilization_decline_probability",
            }
            v6_only_fields = {
                "stake_utilization_delta",
                "stake_utilization_delta_ci_low",
                "stake_utilization_delta_ci_high",
            }
            v5_only_fields = {
                "full_fill_rate_ci_low",
                "full_fill_rate_ci_high",
            }
            v4_only_fields = {
                "minimum_all_in_cost_increase_bps",
                "all_in_cost_increase_probability",
            }
            v3_only_fields = {
                "all_in_cost_delta_bps",
                "all_in_cost_delta_ci_low",
                "all_in_cost_delta_ci_high",
            }
            v6_csv = Path(directory) / "stake_sweep_v6.csv"
            v6_fields = [
                field for field in exported_rows[0] if field not in v7_only_fields
            ]
            v6_fingerprint = stake_sweep_fingerprint(
                stake_sweep, **export_kwargs, schema_version=6
            )
            v6_rows = []
            for exported_row in exported_rows:
                v6_row = {field: exported_row[field] for field in v6_fields}
                v6_row["schema_version"] = "6"
                v6_row["analysis_fingerprint"] = v6_fingerprint
                v6_rows.append(v6_row)
            with v6_csv.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=v6_fields)
                writer.writeheader()
                writer.writerows(v6_rows)
            verified_v6_fingerprint, _ = verify_stake_sweep_csv(v6_csv)
            self.assertEqual(verified_v6_fingerprint, v6_fingerprint)

            v5_csv = Path(directory) / "stake_sweep_v5.csv"
            v5_fields = [
                field
                for field in exported_rows[0]
                if field not in v7_only_fields and field not in v6_only_fields
            ]
            v5_fingerprint = stake_sweep_fingerprint(
                stake_sweep, **export_kwargs, schema_version=5
            )
            v5_rows = []
            for exported_row in exported_rows:
                v5_row = {field: exported_row[field] for field in v5_fields}
                v5_row["schema_version"] = "5"
                v5_row["analysis_fingerprint"] = v5_fingerprint
                v5_rows.append(v5_row)
            with v5_csv.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=v5_fields)
                writer.writeheader()
                writer.writerows(v5_rows)
            verified_v5_fingerprint, _ = verify_stake_sweep_csv(v5_csv)
            self.assertEqual(verified_v5_fingerprint, v5_fingerprint)

            v4_csv = Path(directory) / "stake_sweep_v4.csv"
            v4_fields = [
                field
                for field in exported_rows[0]
                if field not in v7_only_fields
                and field not in v6_only_fields
                and field not in v5_only_fields
            ]
            v4_fingerprint = stake_sweep_fingerprint(
                stake_sweep, **export_kwargs, schema_version=4
            )
            v4_rows = []
            for exported_row in exported_rows:
                v4_row = {field: exported_row[field] for field in v4_fields}
                v4_row["schema_version"] = "4"
                v4_row["analysis_fingerprint"] = v4_fingerprint
                v4_rows.append(v4_row)
            with v4_csv.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=v4_fields)
                writer.writeheader()
                writer.writerows(v4_rows)
            verified_v4_fingerprint, _ = verify_stake_sweep_csv(v4_csv)
            self.assertEqual(verified_v4_fingerprint, v4_fingerprint)

            v3_csv = Path(directory) / "stake_sweep_v3.csv"
            v3_fields = [
                field
                for field in exported_rows[0]
                if field not in v7_only_fields
                and field not in v6_only_fields
                and field not in v5_only_fields
                and field not in v4_only_fields
            ]
            v3_fingerprint = stake_sweep_fingerprint(
                stake_sweep, **export_kwargs, schema_version=3
            )
            v3_rows = []
            for exported_row in exported_rows:
                v3_row = {field: exported_row[field] for field in v3_fields}
                v3_row["schema_version"] = "3"
                v3_row["analysis_fingerprint"] = v3_fingerprint
                v3_rows.append(v3_row)
            with v3_csv.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=v3_fields)
                writer.writeheader()
                writer.writerows(v3_rows)
            verified_v3_fingerprint, _ = verify_stake_sweep_csv(v3_csv)
            self.assertEqual(verified_v3_fingerprint, v3_fingerprint)

            v2_csv = Path(directory) / "stake_sweep_v2.csv"
            v2_fields = [
                field
                for field in exported_rows[0]
                if field not in v7_only_fields
                and field not in v6_only_fields
                and field not in v5_only_fields
                and field not in v4_only_fields
                and field not in v3_only_fields
            ]
            v2_fingerprint = stake_sweep_fingerprint(
                stake_sweep, **export_kwargs, schema_version=2
            )
            v2_rows = []
            for exported_row in exported_rows:
                v2_row = {field: exported_row[field] for field in v2_fields}
                v2_row["schema_version"] = "2"
                v2_row["analysis_fingerprint"] = v2_fingerprint
                v2_rows.append(v2_row)
            with v2_csv.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=v2_fields)
                writer.writeheader()
                writer.writerows(v2_rows)
            verified_v2_fingerprint, _ = verify_stake_sweep_csv(v2_csv)
            self.assertEqual(verified_v2_fingerprint, v2_fingerprint)

            legacy_csv = Path(directory) / "stake_sweep_v1.csv"
            legacy_fields = [
                field
                for field in exported_rows[0]
                if field != "all_in_cost_bps"
                and field not in v7_only_fields
                and field not in v6_only_fields
                and field not in v5_only_fields
                and field not in v4_only_fields
                and field not in v3_only_fields
            ]
            legacy_fingerprint = stake_sweep_fingerprint(
                stake_sweep, **export_kwargs, schema_version=1
            )
            legacy_rows = []
            for exported_row in exported_rows:
                legacy_row = {
                    field: exported_row[field] for field in legacy_fields
                }
                legacy_row["schema_version"] = "1"
                legacy_row["analysis_fingerprint"] = legacy_fingerprint
                legacy_rows.append(legacy_row)
            with legacy_csv.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=legacy_fields)
                writer.writeheader()
                writer.writerows(legacy_rows)
            verified_legacy_fingerprint, _ = verify_stake_sweep_csv(legacy_csv)
            self.assertEqual(verified_legacy_fingerprint, legacy_fingerprint)

            wrong_database = Path(directory) / "wrong.db"
            wrong_database.write_bytes(b"different research snapshot")
            with self.assertRaisesRegex(ValueError, "database_sha256 mismatch"):
                verify_stake_sweep_csv(stake_csv, database_path=wrong_database)

            exported_rows[0]["pnl"] = str(float(exported_rows[0]["pnl"]) + 1.0)
            tampered_csv = Path(directory) / "stake_sweep_tampered.csv"
            with tampered_csv.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(exported_rows[0]))
                writer.writeheader()
                writer.writerows(exported_rows)
            with self.assertRaisesRegex(ValueError, "analysis_fingerprint mismatch"):
                verify_stake_sweep_csv(tampered_csv)

    def test_direction_benchmark_reports_common_support_selection_shift(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "selection.db"
            store = Store(path)
            for index, outcome in enumerate(("Up", "Down")):
                start = 1_000 + index * 600
                market = Market(
                    event_slug=f"selection-{index}",
                    market_id=str(index),
                    condition_id=f"0x{index}",
                    start_ts=start,
                    end_ts=start + 300,
                    up_token=f"up-{index}",
                    down_token=f"down-{index}",
                    description="selection diagnostic",
                    resolved_outcome=outcome,
                )
                store.upsert_market(market, start * 1_000)
                store.add_reference(
                    start * 1_000, "chainlink_twap_60s", 100, True
                )
                store.add_reference(
                    (start + 240) * 1_000, "chainlink_twap_60s", 101, True
                )
                books = [
                    {
                        "asset_id": f"up-{index}",
                        "bids": [{"price": "0.59", "size": "100"}],
                        "asks": [{"price": "0.60", "size": "100"}],
                    }
                ]
                if index == 0:
                    books.append(
                        {
                            "asset_id": "down-0",
                            "bids": [{"price": "0.39", "size": "100"}],
                            "asks": [{"price": "0.40", "size": "100"}],
                        }
                    )
                store.add_books(market, (start + 240) * 1_000, books)
            store.close()

            row = next(
                row
                for row in run_direction_economic_benchmark(
                    path, [60], 25, bootstrap_samples=100, seed=42
                )
                if row.source_kind == "official"
            )
            self.assertEqual(row.signal_eligible, 2)
            self.assertEqual(row.common_markets, 1)
            self.assertEqual(row.signal_retention_rate, 0.5)
            self.assertEqual(row.signal_eligible_up_choice_rate, 1.0)
            self.assertEqual(row.common_signal_up_choice_rate, 1.0)
            self.assertEqual(row.signal_up_choice_shift, 0.0)
            self.assertEqual(row.signal_eligible_outcome_up_rate, 0.5)
            self.assertEqual(row.common_outcome_up_rate, 1.0)
            self.assertEqual(row.outcome_up_rate_shift, 0.5)

    def test_rejects_negative_execution_latency(self) -> None:
        with self.assertRaises(ValueError):
            run_backtest_detailed(Path("unused.db"), [60], 25, execution_latency_ms=-1)
        with self.assertRaises(ValueError):
            run_backtest_detailed(Path("unused.db"), [60], 25, max_reference_age_ms=-1)
        with self.assertRaises(ValueError):
            run_backtest_detailed(
                Path("unused.db"), [60], 25, side_override="Left"
            )
        with self.assertRaises(ValueError):
            run_direction_economic_benchmark(
                Path("unused.db"), [60], 25, bootstrap_samples=0
            )
        with self.assertRaises(ValueError):
            run_direction_economic_benchmark(
                Path("unused.db"),
                [60],
                25,
                minimum_roi_improvement=float("nan"),
            )
        with self.assertRaises(ValueError):
            run_direction_economic_benchmark(
                Path("unused.db"), [60], 25, minimum_roi_improvement=-0.01
            )

    def test_rejects_empty_latency_sweep(self) -> None:
        with self.assertRaises(ValueError):
            run_latency_sweep(Path("unused.db"), [60], 25, [])

    def test_rejects_invalid_stake_sweep(self) -> None:
        with self.assertRaises(ValueError):
            run_stake_sweep(Path("unused.db"), [60], [])
        with self.assertRaises(ValueError):
            run_stake_sweep(Path("unused.db"), [60], [25, -1])
        with self.assertRaises(ValueError):
            run_stake_sweep(Path("unused.db"), [60], [float("nan")])
        with self.assertRaises(ValueError):
            run_stake_sweep(
                Path("unused.db"), [60], [25], bootstrap_samples=0
            )
        with self.assertRaises(ValueError):
            run_stake_sweep(
                Path("unused.db"), [60], [25], bootstrap_block_size=0
            )
        with self.assertRaises(ValueError):
            run_stake_sweep(
                Path("unused.db"),
                [60],
                [25],
                minimum_roi_degradation=-0.01,
            )
        with self.assertRaises(ValueError):
            run_stake_sweep(
                Path("unused.db"),
                [60],
                [25],
                minimum_all_in_cost_increase_bps=-1,
            )
        with self.assertRaises(ValueError):
            run_stake_sweep(
                Path("unused.db"),
                [60],
                [25],
                minimum_stake_utilization_decline=1.01,
            )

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
        with self.assertRaises(ValueError):
            run_latency_sweep(
                Path("unused.db"),
                [60],
                25,
                [0, 200],
                minimum_roi_degradation=-0.01,
            )
        with self.assertRaises(ValueError):
            run_latency_sweep(
                Path("unused.db"),
                [60],
                25,
                [0, 200],
                minimum_entry_cost_increase_bps=-1,
            )
        with self.assertRaises(ValueError):
            run_latency_sweep(
                Path("unused.db"),
                [60],
                25,
                [0, 200],
                minimum_stake_utilization_decline=1.01,
            )


class StatisticalReportTests(unittest.TestCase):
    @staticmethod
    def _result(
        slug: str,
        pnl: float,
        won: bool,
        *,
        shares: float | None = None,
        spent: float = 25,
        slippage_bps: float = 0.0,
        fee_bps: float = 0.0,
        book_wait_ms: int = 0,
        reference_age_ms: int = 0,
        opening_reference_offset_ms: int = 0,
        average_price: float = 0.5,
        side: str = "Up",
    ) -> Result:
        return Result(
            slug=slug,
            market_start_ts=0,
            cutoff=60,
            source_kind="official",
            side=side,
            won=won,
            shares=25 + pnl if shares is None else shares,
            spent=spent,
            pnl=pnl,
            average_price=average_price,
            slippage_bps=slippage_bps,
            fee_bps=fee_bps,
            fully_filled=True,
            execution_latency_ms=0,
            book_wait_ms=book_wait_ms,
            reference_age_ms=reference_age_ms,
            opening_reference_offset_ms=opening_reference_offset_ms,
        )

    def test_bootstrap_summary_is_reproducible_and_contains_point_estimate(self) -> None:
        results = [self._result("a", 10, True), self._result("b", -5, False)]
        first = summarize_results(results, bootstrap_samples=1_000, seed=42)[0]
        second = summarize_results(results, bootstrap_samples=1_000, seed=42)[0]

        self.assertEqual(first, second)
        self.assertAlmostEqual(first.roi, 0.10)
        self.assertLessEqual(first.roi_ci_low, first.roi)
        self.assertGreaterEqual(first.roi_ci_high, first.roi)

        slippage_summary = summarize_results(
            [
                self._result(
                    "a", 1, True, shares=10, slippage_bps=10, fee_bps=100
                ),
                self._result(
                    "b", 1, True, shares=30, slippage_bps=30, fee_bps=300
                ),
            ],
            bootstrap_samples=100,
            seed=42,
        )[0]
        self.assertEqual(slippage_summary.share_weighted_slippage_bps, 25.0)
        self.assertEqual(slippage_summary.cost_weighted_fee_bps, 250.0)

        all_in_summary = summarize_results(
            [
                self._result(
                    "a",
                    1,
                    True,
                    shares=20,
                    average_price=0.5,
                    slippage_bps=100,
                    fee_bps=200,
                )
            ],
            bootstrap_samples=100,
            seed=42,
        )[0]
        self.assertAlmostEqual(all_in_summary.all_in_cost_bps, 302.0)
        self.assertAlmostEqual(all_in_summary.all_in_cost_ci_low, 302.0)
        self.assertAlmostEqual(all_in_summary.all_in_cost_ci_high, 302.0)

        fee_summary = summarize_results(
            [
                self._result(
                    "a",
                    9.9,
                    True,
                    shares=20,
                    spent=10.1,
                    average_price=0.5,
                    fee_bps=100,
                ),
                self._result(
                    "b",
                    -10.1,
                    False,
                    shares=20,
                    spent=10.1,
                    average_price=0.5,
                    fee_bps=100,
                ),
            ],
            bootstrap_samples=100,
            seed=42,
        )[0]
        self.assertAlmostEqual(fee_summary.fees_paid, 0.2)
        self.assertAlmostEqual(fee_summary.fee_free_roi, 0.0)
        self.assertAlmostEqual(
            fee_summary.fee_roi_drag,
            -fee_summary.roi,
        )
        self.assertLessEqual(
            fee_summary.fee_roi_drag_ci_low,
            fee_summary.fee_roi_drag,
        )
        self.assertGreaterEqual(
            fee_summary.fee_roi_drag_ci_high,
            fee_summary.fee_roi_drag,
        )

        repeated_fee_summary = summarize_results(
            [
                self._result(
                    "a",
                    9.9,
                    True,
                    shares=20,
                    spent=10.1,
                    average_price=0.5,
                    fee_bps=100,
                ),
                self._result(
                    "b",
                    -10.1,
                    False,
                    shares=20,
                    spent=10.1,
                    average_price=0.5,
                    fee_bps=100,
                ),
            ],
            bootstrap_samples=100,
            seed=42,
        )[0]
        self.assertEqual(
            (
                fee_summary.fee_roi_drag_ci_low,
                fee_summary.fee_roi_drag_ci_high,
            ),
            (
                repeated_fee_summary.fee_roi_drag_ci_low,
                repeated_fee_summary.fee_roi_drag_ci_high,
            ),
        )

        fee_stress = summarize_fee_stress(
            [
                self._result(
                    "a",
                    9.9,
                    True,
                    shares=20,
                    spent=10.1,
                    average_price=0.5,
                    fee_bps=100,
                ),
                self._result(
                    "b",
                    -10.1,
                    False,
                    shares=20,
                    spent=10.1,
                    average_price=0.5,
                    fee_bps=100,
                ),
            ],
            bootstrap_samples=100,
            seed=42,
        )
        self.assertEqual(
            [row.fee_multiplier for row in fee_stress],
            [0.0, 0.5, 1.0, 2.0],
        )
        self.assertAlmostEqual(fee_stress[0].roi, 0.0)
        self.assertAlmostEqual(fee_stress[2].fees_paid, 0.2)
        self.assertAlmostEqual(fee_stress[2].spent, fee_summary.spent)
        self.assertAlmostEqual(fee_stress[2].pnl, fee_summary.pnl)
        self.assertAlmostEqual(fee_stress[2].roi, fee_summary.roi)
        self.assertAlmostEqual(fee_stress[3].fees_paid, 0.4)
        for row in fee_stress:
            self.assertLessEqual(row.roi_ci_low, row.roi)
            self.assertGreaterEqual(row.roi_ci_high, row.roi)

        with self.assertRaisesRegex(ValueError, "finite non-negative"):
            summarize_fee_stress(results, fee_multipliers=(-1.0,))
        with self.assertRaisesRegex(ValueError, "bootstrap_samples"):
            summarize_fee_stress(results, bootstrap_samples=0)

        hurdle_summary = summarize_results(
            [
                self._result("a", 6, True, shares=10, spent=4),
                self._result("b", -12, False, shares=30, spent=12),
            ],
            bootstrap_samples=100,
            seed=42,
        )[0]
        self.assertEqual(hurdle_summary.share_weighted_hit_rate, 0.25)
        self.assertEqual(hurdle_summary.break_even_hit_rate, 0.40)
        self.assertAlmostEqual(
            hurdle_summary.share_weighted_hit_rate
            - hurdle_summary.break_even_hit_rate,
            hurdle_summary.pnl / 40,
        )

        calibration_summary = summarize_results(
            [
                self._result("a", 1, True, average_price=0.8),
                self._result("b", -1, False, average_price=0.6),
            ],
            bootstrap_samples=100,
            seed=42,
        )[0]
        self.assertAlmostEqual(calibration_summary.mean_implied_probability, 0.7)
        self.assertAlmostEqual(calibration_summary.calibration_gap, -0.2)
        self.assertAlmostEqual(calibration_summary.brier_score, 0.2)
        self.assertAlmostEqual(calibration_summary.brier_skill_vs_50, 0.2)
        expected_log_loss = (-math.log(0.8) - math.log(0.4)) / 2
        self.assertAlmostEqual(calibration_summary.log_loss, expected_log_loss)
        self.assertAlmostEqual(
            calibration_summary.log_loss_skill_vs_50,
            1 - expected_log_loss / math.log(2),
        )
        self.assertAlmostEqual(
            calibration_summary.expected_calibration_error,
            0.4,
        )
        self.assertAlmostEqual(
            calibration_summary.maximum_calibration_error,
            0.6,
        )
        self.assertLessEqual(
            calibration_summary.expected_calibration_error_ci_low,
            calibration_summary.expected_calibration_error,
        )
        self.assertGreaterEqual(
            calibration_summary.expected_calibration_error_ci_high,
            calibration_summary.expected_calibration_error,
        )
        self.assertLessEqual(
            calibration_summary.brier_ci_low,
            calibration_summary.brier_score,
        )
        self.assertGreaterEqual(
            calibration_summary.brier_ci_high,
            calibration_summary.brier_score,
        )
        self.assertLessEqual(
            calibration_summary.log_loss_ci_low,
            calibration_summary.log_loss,
        )
        self.assertGreaterEqual(
            calibration_summary.log_loss_ci_high,
            calibration_summary.log_loss,
        )
        self.assertLessEqual(
            calibration_summary.calibration_gap_ci_low,
            calibration_summary.calibration_gap,
        )
        self.assertGreaterEqual(
            calibration_summary.calibration_gap_ci_high,
            calibration_summary.calibration_gap,
        )

        calibration_bins = summarize_calibration_bins(
            [
                self._result(
                    "a",
                    -1,
                    False,
                    shares=10,
                    average_price=0.61,
                    slippage_bps=10,
                    fee_bps=100,
                ),
                self._result(
                    "b",
                    1,
                    True,
                    shares=30,
                    average_price=0.69,
                    slippage_bps=30,
                    fee_bps=300,
                ),
            ]
        )
        self.assertEqual(len(calibration_bins), 1)
        self.assertEqual(calibration_bins[0].bin_index, 6)
        self.assertEqual(calibration_bins[0].trades, 2)
        self.assertAlmostEqual(calibration_bins[0].mean_implied_probability, 0.65)
        self.assertAlmostEqual(calibration_bins[0].realized_hit_rate, 0.5)
        self.assertAlmostEqual(
            calibration_bins[0].realized_hit_rate_ci_low, 0.09453120573423068
        )
        self.assertAlmostEqual(
            calibration_bins[0].realized_hit_rate_ci_high, 0.9054687942657693
        )
        self.assertAlmostEqual(calibration_bins[0].calibration_gap, -0.15)
        self.assertAlmostEqual(
            calibration_bins[0].share_weighted_slippage_bps,
            25.0,
        )
        self.assertAlmostEqual(
            calibration_bins[0].cost_weighted_fee_bps,
            (100 * 0.61 * 10 + 300 * 0.69 * 30)
            / (0.61 * 10 + 0.69 * 30),
        )
        best_ask_notional = 0.61 / 1.001 * 10 + 0.69 / 1.003 * 30
        nominal_cost = 0.61 * 10 + 0.69 * 30
        fees = 0.01 * 0.61 * 10 + 0.03 * 0.69 * 30
        self.assertAlmostEqual(
            calibration_bins[0].all_in_cost_bps,
            ((nominal_cost + fees) / best_ask_notional - 1) * 10_000,
        )
        with self.assertRaises(ValueError):
            summarize_calibration_bins([], bin_count=0)

        directional = summarize_directional_calibration(
            [
                self._result("up", 1, True, average_price=0.8, side="Up"),
                self._result(
                    "down", -1, False, average_price=0.6, side="Down"
                ),
            ],
            bootstrap_samples=100,
            seed=42,
        )
        self.assertEqual([row.side for row in directional], ["Down", "Up"])
        self.assertAlmostEqual(directional[0].calibration_gap, -0.6)
        self.assertAlmostEqual(directional[1].calibration_gap, 0.2)
        self.assertAlmostEqual(directional[0].brier_score, 0.36)
        self.assertAlmostEqual(directional[1].brier_score, 0.04)
        self.assertAlmostEqual(directional[0].log_loss, -math.log(0.4))
        self.assertAlmostEqual(directional[1].log_loss, -math.log(0.8))
        self.assertAlmostEqual(
            directional[0].log_loss_skill_vs_50,
            1 + math.log(0.4) / math.log(2),
        )
        self.assertEqual(directional[0].log_loss_ci_low, directional[0].log_loss)
        self.assertEqual(directional[0].log_loss_ci_high, directional[0].log_loss)

        benchmarks = summarize_signal_benchmarks(
            [
                self._result("a", 1, True, side="Up"),
                self._result("b", 1, True, side="Down"),
                self._result("c", 1, True, side="Down"),
                self._result("d", -1, False, side="Up"),
            ],
            bootstrap_samples=100,
            seed=42,
        )[0]
        self.assertEqual(benchmarks.trades, 4)
        self.assertEqual(benchmarks.signal_up_rate, 0.5)
        self.assertEqual(benchmarks.outcome_up_rate, 0.25)
        self.assertEqual(benchmarks.signal_hit_rate, 0.75)
        self.assertEqual(benchmarks.delta_vs_always_up, 0.5)
        self.assertEqual(benchmarks.delta_vs_always_down, 0.0)
        self.assertLessEqual(
            benchmarks.delta_vs_always_up_ci_low,
            benchmarks.delta_vs_always_up,
        )
        self.assertGreaterEqual(
            benchmarks.delta_vs_always_up_ci_high,
            benchmarks.delta_vs_always_up,
        )

        with TemporaryDirectory() as directory:
            first_chart = Path(directory) / "calibration.svg"
            repeated_chart = Path(directory) / "calibration_repeated.svg"
            write_calibration_chart(calibration_bins, first_chart)
            write_calibration_chart(calibration_bins, repeated_chart)
            self.assertEqual(first_chart.read_bytes(), repeated_chart.read_bytes())
            chart_text = first_chart.read_text(encoding="utf-8")
            ET.fromstring(chart_text)
            self.assertIn("Execution-price reliability", chart_text)
            self.assertIn("Mean execution-implied probability", chart_text)
            self.assertIn("Realized hit rate", chart_text)
            self.assertIn('data-bin-index="6"', chart_text)
            self.assertIn('data-trades="2"', chart_text)
            self.assertIn('data-hit-ci-low="0.0945312057342"', chart_text)
            self.assertIn('data-hit-ci-high="0.905468794266"', chart_text)
            self.assertIn("Wilson 95% interval", chart_text)
            self.assertIn("Brier", chart_text)
            self.assertIn("all-in cost", chart_text)
            self.assertIn("data-all-in-bps=", chart_text)
            self.assertNotIn("slug=", chart_text)

        wait_summary = summarize_results(
            [
                self._result("a", 1, True, book_wait_ms=0),
                self._result("b", 1, True, book_wait_ms=100),
                self._result("c", 1, True, book_wait_ms=300),
                self._result("d", 1, True, book_wait_ms=900),
            ],
            bootstrap_samples=100,
            seed=42,
        )[0]
        self.assertEqual(wait_summary.median_book_wait_ms, 200)
        self.assertAlmostEqual(wait_summary.p95_book_wait_ms, 810)

        age_summary = summarize_results(
            [
                self._result("a", 1, True, reference_age_ms=0),
                self._result("b", 1, True, reference_age_ms=1_000),
                self._result("c", 1, True, reference_age_ms=3_000),
                self._result("d", 1, True, reference_age_ms=5_000),
            ],
            bootstrap_samples=100,
            seed=42,
        )[0]
        self.assertEqual(age_summary.median_reference_age_ms, 2_000)
        self.assertAlmostEqual(age_summary.p95_reference_age_ms, 4_700)

        opening_summary = summarize_results(
            [
                self._result("a", 1, True, opening_reference_offset_ms=-1_000),
                self._result("b", 1, True, opening_reference_offset_ms=0),
                self._result("c", 1, True, opening_reference_offset_ms=1_000),
                self._result("d", 1, True, opening_reference_offset_ms=5_000),
            ],
            bootstrap_samples=100,
            seed=42,
        )[0]
        self.assertEqual(opening_summary.median_opening_reference_offset_ms, 500)
        self.assertEqual(opening_summary.post_start_opening_rate, 0.5)

        blocked = summarize_results(
            results, bootstrap_samples=100, bootstrap_block_size=2, seed=42
        )[0]
        self.assertAlmostEqual(blocked.roi_ci_low, blocked.roi)
        self.assertAlmostEqual(blocked.roi_ci_high, blocked.roi)

    def test_latency_harm_support_uses_one_shared_resample_stream(self) -> None:
        baseline = [
            self._result("a", 5, True, shares=45, spent=25),
            self._result("b", -5, False, shares=40, spent=25),
            self._result("c", 10, True, shares=50, spent=25),
            self._result("d", -10, False, shares=35, spent=25),
        ]
        current = [
            self._result("a", 1, True, shares=20, spent=10),
            self._result("b", -4, False, shares=50, spent=20),
            self._result("c", 8, True, shares=30, spent=25),
            self._result("d", -7, False, shares=15, spent=15),
        ]
        probabilities = _paired_bootstrap_latency_harm_probabilities(
            current,
            baseline,
            stake=25,
            samples=1_000,
            block_size=1,
            seed="shared-support",
            minimum_stake_utilization_decline=0.1,
            minimum_entry_cost_increase_bps=100,
            minimum_roi_degradation=0.01,
        )
        self.assertEqual(
            probabilities,
            _paired_bootstrap_latency_harm_probabilities(
                current,
                baseline,
                stake=25,
                samples=1_000,
                block_size=1,
                seed="shared-support",
                minimum_stake_utilization_decline=0.1,
                minimum_entry_cost_increase_bps=100,
                minimum_roi_degradation=0.01,
            ),
        )
        *marginal_probabilities, joint_probability = probabilities
        self.assertGreater(joint_probability, 0)
        self.assertLess(joint_probability, 1)
        self.assertLessEqual(joint_probability, min(marginal_probabilities))

    def test_report_labels_method_and_small_samples(self) -> None:
        report = format_report(
            [self._result("a", 10, True), self._result("b", -5, False)],
            bootstrap_samples=100,
            bootstrap_block_size=2,
            seed=42,
        )

        self.assertIn("roi_95%_ci", report)
        self.assertIn("slippage_bps", report)
        self.assertIn("fee_bps", report)
        self.assertIn("all_in_bps", report)
        self.assertIn("all_in_95%_ci", report)
        self.assertIn("fee_usdc", report)
        self.assertIn("no_fee_roi", report)
        self.assertIn("fee_drag", report)
        self.assertIn("fee_stress", report)
        self.assertIn("2.0x", report)
        self.assertIn("1x reproduces realized", report)
        self.assertIn("identical moving-block resamples", report)
        self.assertIn("identical fills", report)
        self.assertIn("Price-bin execution costs", report)
        self.assertIn("share_hit", report)
        self.assertIn("break_even", report)
        self.assertIn("mean_fill_p", report)
        self.assertIn("gap_hit_minus_p", report)
        self.assertIn("brier", report)
        self.assertIn("brier_95%_ci", report)
        self.assertIn("skill_vs_50", report)
        self.assertIn("logloss_95%_ci", report)
        self.assertIn("log_skill_50", report)
        self.assertIn("binary cross-entropy", report)
        self.assertIn("ece_10bin", report)
        self.assertIn("ece_95%_ci", report)
        self.assertIn("mce_10bin", report)
        self.assertIn("market-count-weighted mean absolute", report)
        self.assertIn("directional_calibration", report)
        self.assertIn("Directional-calibration warning", report)
        self.assertIn("selected Up and Down contracts", report)
        self.assertIn("plus log loss and its 50% skill score", report)
        self.assertIn("signal_benchmark", report)
        self.assertIn("delta_vs_up_95%_ci", report)
        self.assertIn("both fixed directions must be reported together", report)
        self.assertIn("paired market-by-market", report)
        self.assertIn("reliability_bins", report)
        self.assertIn("hit_95%_ci", report)
        self.assertIn("[0.50,0.60)", report)
        self.assertIn("empty bins are omitted", report)
        self.assertIn("market-weighted mean execution price", report)
        self.assertIn("wait_p50", report)
        self.assertIn("wait_p95", report)
        self.assertIn("ref_p50", report)
        self.assertIn("ref_p95", report)
        self.assertIn("open_p50", report)
        self.assertIn("open_post", report)
        self.assertIn("excludes taker fees", report)
        self.assertIn("reported separately from slippage", report)
        self.assertIn("weights realized outcomes by filled shares", report)
        self.assertIn("first observed book", report)
        self.assertIn("latest available TWAP", report)
        self.assertIn("selected opening reference", report)
        self.assertIn("Exploratory warning", report)
        self.assertIn("samples=100", report)
        self.assertIn("seed=42", report)
        self.assertIn("block_size=2", report)
        self.assertIn("latency_ms=[0]", report)
        self.assertIn("Degenerate bootstrap warning", report)

    def test_calibration_csv_is_deterministic_and_complete(self) -> None:
        rows = summarize_calibration_bins(
            [
                self._result(
                    "high",
                    1,
                    True,
                    shares=30,
                    average_price=0.69,
                    slippage_bps=30,
                    fee_bps=300,
                ),
                self._result(
                    "low",
                    -1,
                    False,
                    shares=10,
                    average_price=0.21,
                    slippage_bps=10,
                    fee_bps=100,
                ),
            ]
        )
        with TemporaryDirectory() as directory:
            first = Path(directory) / "calibration.csv"
            repeated = Path(directory) / "calibration_repeated.csv"
            database = Path(directory) / "research.db"
            database.write_bytes(b"calibration research snapshot")
            database_digest = hashlib.sha256(database.read_bytes()).hexdigest()
            export_kwargs = {
                "software_version": "0.95.0",
                "code_revision": "a" * 40,
                "database_digest": database_digest,
                "requested_cutoffs": [60, 10, 60],
                "stake": 25.0,
                "execution_latency_ms": 250,
                "max_opening_offset_ms": 1_000,
                "max_reference_age_ms": None,
            }
            write_calibration_csv(
                list(reversed(rows)), first, **export_kwargs
            )
            write_calibration_csv(rows, repeated, **export_kwargs)

            self.assertEqual(first.read_bytes(), repeated.read_bytes())
            first_manifest = first.with_suffix(first.suffix + ".manifest.json")
            repeated_manifest = repeated.with_suffix(
                repeated.suffix + ".manifest.json"
            )
            self.assertEqual(
                first_manifest.read_bytes(), repeated_manifest.read_bytes()
            )
            manifest = json.loads(first_manifest.read_text(encoding="utf-8"))
            first_digest = hashlib.sha256(first.read_bytes()).hexdigest()
            with first.open(newline="", encoding="utf-8") as handle:
                exported = list(csv.DictReader(handle))

            empty = Path(directory) / "empty.csv"
            write_calibration_csv([], empty, **export_kwargs)
            empty_manifest = json.loads(
                empty.with_suffix(empty.suffix + ".manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            empty_digest = hashlib.sha256(empty.read_bytes()).hexdigest()

            verified_rows, database_verified = verify_calibration_export(
                first, database_path=database
            )
            self.assertEqual(verified_rows, 2)
            self.assertTrue(database_verified)
            empty_rows, empty_database_verified = verify_calibration_export(empty)
            self.assertEqual(empty_rows, 0)
            self.assertFalse(empty_database_verified)

            legacy_csv = Path(directory) / "legacy.csv"
            legacy_fields = [
                field
                for field in exported[0]
                if field
                not in {
                    "realized_hit_rate_ci_low",
                    "realized_hit_rate_ci_high",
                    "all_in_cost_bps",
                }
            ]
            legacy_rows = []
            for exported_row in exported:
                legacy_row = {
                    field: exported_row[field] for field in legacy_fields
                }
                legacy_row["schema_version"] = "1"
                legacy_rows.append(legacy_row)
            with legacy_csv.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=legacy_fields)
                writer.writeheader()
                writer.writerows(legacy_rows)
            legacy_manifest = manifest | {
                "artifact": manifest["artifact"]
                | {"sha256": hashlib.sha256(legacy_csv.read_bytes()).hexdigest()}
            }
            legacy_csv.with_suffix(
                legacy_csv.suffix + ".manifest.json"
            ).write_text(
                json.dumps(legacy_manifest, sort_keys=True), encoding="utf-8"
            )
            legacy_count, _ = verify_calibration_export(legacy_csv)
            self.assertEqual(legacy_count, 2)

            legacy_v2_csv = Path(directory) / "legacy_v2.csv"
            legacy_v2_fields = [
                field for field in exported[0] if field != "all_in_cost_bps"
            ]
            legacy_v2_rows = []
            for exported_row in exported:
                legacy_v2_row = {
                    field: exported_row[field] for field in legacy_v2_fields
                }
                legacy_v2_row["schema_version"] = "2"
                legacy_v2_rows.append(legacy_v2_row)
            with legacy_v2_csv.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=legacy_v2_fields)
                writer.writeheader()
                writer.writerows(legacy_v2_rows)
            legacy_v2_manifest = manifest | {
                "artifact": manifest["artifact"]
                | {
                    "sha256": hashlib.sha256(
                        legacy_v2_csv.read_bytes()
                    ).hexdigest()
                }
            }
            legacy_v2_csv.with_suffix(
                legacy_v2_csv.suffix + ".manifest.json"
            ).write_text(
                json.dumps(legacy_v2_manifest, sort_keys=True), encoding="utf-8"
            )
            legacy_v2_count, _ = verify_calibration_export(legacy_v2_csv)
            self.assertEqual(legacy_v2_count, 2)

            wrong_database = Path(directory) / "wrong.db"
            wrong_database.write_bytes(b"different snapshot")
            with self.assertRaisesRegex(ValueError, "database_sha256 mismatch"):
                verify_calibration_export(first, database_path=wrong_database)

            tampered_csv = Path(directory) / "tampered.csv"
            tampered_csv.write_bytes(first.read_bytes() + b"tampered\n")
            tampered_csv.with_suffix(
                tampered_csv.suffix + ".manifest.json"
            ).write_bytes(first_manifest.read_bytes())
            with self.assertRaisesRegex(ValueError, "CSV SHA-256 mismatch"):
                verify_calibration_export(tampered_csv)

            wrong_count_csv = Path(directory) / "wrong_count.csv"
            wrong_count_csv.write_bytes(first.read_bytes())
            wrong_count_manifest = manifest | {
                "artifact": manifest["artifact"] | {"rows": 3}
            }
            wrong_count_csv.with_suffix(
                wrong_count_csv.suffix + ".manifest.json"
            ).write_text(
                json.dumps(wrong_count_manifest, sort_keys=True), encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "row count mismatch"):
                verify_calibration_export(wrong_count_csv)

            semantic_csv = Path(directory) / "semantic_tamper.csv"
            semantic_rows = [dict(row) for row in exported]
            semantic_rows[0]["calibration_gap"] = "0"
            with semantic_csv.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(
                    handle, fieldnames=list(semantic_rows[0])
                )
                writer.writeheader()
                writer.writerows(semantic_rows)
            semantic_manifest = manifest | {
                "artifact": manifest["artifact"]
                | {"sha256": hashlib.sha256(semantic_csv.read_bytes()).hexdigest()}
            }
            semantic_csv.with_suffix(
                semantic_csv.suffix + ".manifest.json"
            ).write_text(
                json.dumps(semantic_manifest, sort_keys=True), encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "calibration_gap is inconsistent"):
                verify_calibration_export(semantic_csv)

            cost_tamper_csv = Path(directory) / "cost_tamper.csv"
            cost_tamper_rows = [dict(row) for row in exported]
            cost_tamper_rows[0]["all_in_cost_bps"] = "-1"
            with cost_tamper_csv.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(
                    handle, fieldnames=list(cost_tamper_rows[0])
                )
                writer.writeheader()
                writer.writerows(cost_tamper_rows)
            cost_tamper_manifest = manifest | {
                "artifact": manifest["artifact"]
                | {
                    "sha256": hashlib.sha256(
                        cost_tamper_csv.read_bytes()
                    ).hexdigest()
                }
            }
            cost_tamper_csv.with_suffix(
                cost_tamper_csv.suffix + ".manifest.json"
            ).write_text(
                json.dumps(cost_tamper_manifest, sort_keys=True), encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "execution cost"):
                verify_calibration_export(cost_tamper_csv)

        self.assertEqual(len(exported), 2)
        self.assertEqual(exported[0]["schema_version"], "3")
        self.assertEqual(exported[0]["software_version"], "0.95.0")
        self.assertEqual(exported[0]["code_revision"], "a" * 40)
        self.assertEqual(exported[0]["database_sha256"], database_digest)
        self.assertEqual(exported[0]["requested_cutoffs"], "[10,60]")
        self.assertEqual(exported[0]["stake"], "25")
        self.assertEqual(exported[0]["execution_latency_ms"], "250")
        self.assertEqual(exported[0]["max_opening_offset_ms"], "1000")
        self.assertEqual(exported[0]["max_reference_age_ms"], "")
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(
            manifest["artifact"],
            {
                "format": "calibration_csv",
                "rows": 2,
                "sha256": first_digest,
            },
        )
        self.assertEqual(manifest["software_version"], "0.95.0")
        self.assertEqual(manifest["code_revision"], "a" * 40)
        self.assertEqual(manifest["database_sha256"], database_digest)
        self.assertEqual(
            manifest["parameters"],
            {
                "requested_cutoffs": [10, 60],
                "stake": 25.0,
                "execution_latency_ms": 250,
                "max_opening_offset_ms": 1_000,
                "max_reference_age_ms": None,
            },
        )
        self.assertEqual([int(row["bin_index"]) for row in exported], [2, 6])
        self.assertIn("realized_hit_rate_ci_low", exported[0])
        self.assertIn("realized_hit_rate_ci_high", exported[0])
        self.assertEqual(exported[0]["trades"], "1")
        self.assertIn("share_weighted_slippage_bps", exported[0])
        self.assertIn("cost_weighted_fee_bps", exported[0])
        self.assertIn("all_in_cost_bps", exported[0])
        self.assertEqual(float(exported[0]["share_weighted_slippage_bps"]), 10.0)
        self.assertAlmostEqual(
            float(exported[1]["cost_weighted_fee_bps"]),
            300.0,
        )
        self.assertAlmostEqual(float(exported[0]["all_in_cost_bps"]), 110.1)
        self.assertEqual(empty_manifest["artifact"]["rows"], 0)
        self.assertEqual(empty_manifest["artifact"]["sha256"], empty_digest)
        with self.assertRaisesRegex(ValueError, "database_digest"):
            write_calibration_csv(
                rows,
                Path("unused.csv"),
                **{**export_kwargs, "database_digest": "invalid"},
            )

    def test_rejects_invalid_bootstrap_configuration(self) -> None:
        with self.assertRaises(ValueError):
            summarize_results([self._result("a", 1, True)], bootstrap_samples=0)
        with self.assertRaises(ValueError):
            summarize_results(
                [self._result("a", 1, True)], bootstrap_block_size=0
            )


class WalkForwardTests(unittest.TestCase):
    @staticmethod
    def _result(start_ts: int, cutoff: int, pnl: float) -> Result:
        return Result(
            slug=f"market-{start_ts}",
            market_start_ts=start_ts,
            cutoff=cutoff,
            source_kind="official",
            side="Up",
            won=pnl > 0,
            shares=25 + pnl,
            spent=25,
            pnl=pnl,
            average_price=0.5,
            slippage_bps=0.0,
            fee_bps=0.0,
            fully_filled=True,
            execution_latency_ms=0,
            book_wait_ms=0,
            reference_age_ms=0,
            opening_reference_offset_ms=0,
        )

    def test_selects_cutoff_on_past_and_scores_future_fold(self) -> None:
        results: list[Result] = []
        for index in range(6):
            start_ts = 1_000 + index * 300
            results.append(self._result(start_ts, 10, 5 if index < 4 else -5))
            results.append(self._result(start_ts, 60, 1))

        run = run_walk_forward(
            results,
            [60, 10],
            train_size=4,
            test_size=2,
            bootstrap_samples=100,
            bootstrap_block_size=2,
            bootstrap_block_sizes=[1, 2],
            benchmark_cutoff=60,
            minimum_roi_improvement=0.01,
            seed=42,
        )
        repeated = run_walk_forward(
            results,
            [10, 60],
            train_size=4,
            test_size=2,
            bootstrap_samples=100,
            bootstrap_block_size=2,
            bootstrap_block_sizes=[2, 1],
            benchmark_cutoff=60,
            minimum_roi_improvement=0.01,
            seed=42,
        )
        self.assertEqual(run, repeated)
        self.assertEqual(run.evaluation_start, 4)
        self.assertEqual(run.train_size_sensitivity, [])

        self.assertEqual(len(run.folds), 1)
        fold = run.folds[0]
        self.assertEqual(fold.selected_cutoff, 10)
        self.assertAlmostEqual(fold.train_roi, 0.20)
        self.assertEqual(fold.runner_up_cutoff, 60)
        self.assertAlmostEqual(fold.runner_up_train_roi, 0.04)
        self.assertAlmostEqual(fold.selection_margin, 0.16)
        self.assertAlmostEqual(fold.test_roi, -0.20)
        self.assertLess(fold.train_end_ts, fold.test_start_ts)
        self.assertEqual(run.coverage[0].common_markets, 6)
        self.assertEqual(run.coverage[0].any_cutoff_markets, 6)
        self.assertEqual(run.coverage[0].excluded_incomplete, 0)
        self.assertEqual(run.coverage[0].required_cutoffs, 2)
        self.assertEqual(run.coverage[0].complete_case_rate, 1.0)
        self.assertEqual(run.coverage[0].timeline_start_ts, 1_000)
        self.assertEqual(run.coverage[0].timeline_end_ts, 2_500)
        self.assertEqual(run.coverage[0].observed_time_slots, 6)
        self.assertEqual(run.coverage[0].expected_time_slots, 6)
        self.assertEqual(run.coverage[0].missing_time_slots, 0)
        self.assertEqual(run.coverage[0].longest_missing_run_slots, 0)
        self.assertEqual(run.coverage[0].irregular_time_slots, 0)
        self.assertEqual(run.coverage[0].timeline_coverage_rate, 1.0)
        self.assertEqual(run.coverage[1].common_markets, 0)
        self.assertIsNone(run.coverage[1].complete_case_rate)
        self.assertIsNone(run.coverage[1].timeline_coverage_rate)
        self.assertEqual(len(run.summaries), 1)
        summary = run.summaries[0]
        self.assertAlmostEqual(summary.roi, -0.20)
        self.assertAlmostEqual(summary.roi_ci_low, -0.20)
        self.assertAlmostEqual(summary.roi_ci_high, -0.20)
        self.assertAlmostEqual(summary.max_drawdown, 10.0)
        self.assertEqual(summary.drawdown_peak_fold, 0)
        self.assertEqual(summary.drawdown_trough_fold, 1)
        self.assertEqual(summary.drawdown_duration_folds, 1)
        self.assertIsNone(summary.drawdown_recovery_fold)
        self.assertEqual([row.block_size for row in run.robustness], [1, 2])
        self.assertTrue(all(row.roi == summary.roi for row in run.robustness))
        stability = run.selection_stability[0]
        self.assertEqual(stability.folds, 1)
        self.assertEqual(stability.unique_cutoffs, 1)
        self.assertEqual(stability.switches, 0)
        self.assertEqual(stability.switch_opportunities, 0)
        self.assertIsNone(stability.switch_rate)
        self.assertEqual(stability.longest_run, 1)
        self.assertEqual(
            [row.bootstrap_block_size for row in run.benchmarks], [1, 2]
        )
        benchmark = run.benchmarks[1]
        self.assertAlmostEqual(benchmark.adaptive_roi, -0.20)
        self.assertAlmostEqual(benchmark.benchmark_roi, 0.04)
        self.assertAlmostEqual(benchmark.roi_delta, -0.24)
        self.assertAlmostEqual(benchmark.roi_delta_ci_low, -0.24)
        self.assertAlmostEqual(benchmark.roi_delta_ci_high, -0.24)
        self.assertTrue(
            all(row.minimum_roi_improvement == 0.01 for row in run.benchmarks)
        )
        self.assertAlmostEqual(benchmark.excess_over_hurdle, -0.25)
        self.assertAlmostEqual(benchmark.excess_ci_low, -0.25)
        self.assertAlmostEqual(benchmark.excess_ci_high, -0.25)
        self.assertEqual(benchmark.hurdle_status, "below_hurdle")
        self.assertEqual(fold.benchmark_cutoff, 60)
        self.assertAlmostEqual(fold.benchmark_test_roi, 0.04)

        report = format_walk_forward(run)
        self.assertIn("OOS summary official", report)
        self.assertIn("roi_95%_ci", report)
        self.assertIn("selected_cutoffs={10s:1, 60s:0}", report)
        self.assertIn("block_size=2", report)
        self.assertIn("Exploratory warning", report)
        self.assertIn("complete-case support", report)
        self.assertIn("OOS block-size robustness", report)
        self.assertIn("only the circular moving-block", report)
        self.assertIn("OOS paired benchmark", report)
        self.assertIn("same OOS markets", report)
        self.assertIn("every predeclared block size", report)
        self.assertIn("below_hurdle", report)
        self.assertIn("not an estimated trading cost", report)
        self.assertIn("Selection stability official", report)
        self.assertIn("switch_rate=n/a", report)
        self.assertIn("Selection margin note", report)
        self.assertIn("16.0%", report)
        self.assertIn(
            "max_drawdown=10.00 (peak->trough=0->1, duration=1 folds, "
            "recovery=unrecovered)",
            report,
        )

    def test_reports_insufficient_history_without_fabricating_folds(self) -> None:
        results = [self._result(1_000 + index * 300, 60, 1) for index in range(6)]
        run = run_walk_forward(results, [60], train_size=5, test_size=2)

        self.assertEqual(run.folds, [])
        self.assertEqual(run.summaries, [])
        self.assertIn("No eligible walk-forward folds", format_walk_forward(run))

    def test_reports_complete_case_coverage_attrition(self) -> None:
        results: list[Result] = []
        for index in range(6):
            start_ts = 1_000 + index * 300
            results.append(self._result(start_ts, 10, 1))
            if index < 5:
                results.append(self._result(start_ts, 60, 1))

        run = run_walk_forward(
            results,
            [10, 60],
            train_size=4,
            test_size=1,
            bootstrap_samples=100,
            seed=42,
        )

        coverage = run.coverage[0]
        self.assertEqual(coverage.required_cutoffs, 2)
        self.assertEqual(coverage.any_cutoff_markets, 6)
        self.assertEqual(coverage.common_markets, 5)
        self.assertEqual(coverage.excluded_incomplete, 1)
        self.assertAlmostEqual(coverage.complete_case_rate, 5 / 6)
        report = format_walk_forward(run)
        self.assertIn("official=5/6 complete (83.3%)", report)
        self.assertIn("excluded=1, required_cutoffs=2", report)

    def test_reports_timeline_gaps_hidden_by_complete_case_rate(self) -> None:
        results: list[Result] = []
        for index in (0, 1, 4, 5, 7):
            start_ts = 1_000 + index * 300
            results.append(self._result(start_ts, 10, 1))
            results.append(self._result(start_ts, 60, 1))

        run = run_walk_forward(
            results,
            [10, 60],
            train_size=3,
            test_size=1,
            bootstrap_samples=100,
            seed=42,
        )

        coverage = run.coverage[0]
        self.assertEqual(coverage.complete_case_rate, 1.0)
        self.assertEqual(coverage.observed_time_slots, 5)
        self.assertEqual(coverage.expected_time_slots, 8)
        self.assertEqual(coverage.missing_time_slots, 3)
        self.assertEqual(coverage.longest_missing_run_slots, 2)
        self.assertEqual(coverage.irregular_time_slots, 0)
        self.assertAlmostEqual(coverage.timeline_coverage_rate, 5 / 8)
        report = format_walk_forward(run)
        self.assertIn("timeline=5/8 covered (62.5%)", report)
        self.assertIn("missing_slots=3, longest_gap=2, irregular_slots=0", report)

    def test_reports_timestamps_outside_the_five_minute_grid(self) -> None:
        results: list[Result] = []
        for start_ts in (1_000, 1_300, 1_650, 1_900, 2_200):
            results.append(self._result(start_ts, 60, 1))

        run = run_walk_forward(
            results,
            [60],
            train_size=3,
            test_size=1,
            bootstrap_samples=100,
            seed=42,
        )

        coverage = run.coverage[0]
        self.assertEqual(coverage.observed_time_slots, 5)
        self.assertEqual(coverage.expected_time_slots, 5)
        self.assertEqual(coverage.missing_time_slots, 1)
        self.assertEqual(coverage.longest_missing_run_slots, 1)
        self.assertEqual(coverage.irregular_time_slots, 1)
        self.assertAlmostEqual(coverage.timeline_coverage_rate, 4 / 5)
        report = format_walk_forward(run)
        self.assertIn("timeline=4/5 covered (80.0%)", report)
        self.assertIn("missing_slots=1, longest_gap=1, irregular_slots=1", report)

    def test_timeline_grid_ignores_an_irregular_first_timestamp(self) -> None:
        results: list[Result] = []
        for start_ts in (1_050, 1_300, 1_600, 1_900):
            results.append(self._result(start_ts, 60, 1))

        run = run_walk_forward(
            results,
            [60],
            train_size=2,
            test_size=1,
            bootstrap_samples=100,
            seed=42,
        )

        coverage = run.coverage[0]
        self.assertEqual(coverage.timeline_start_ts, 1_300)
        self.assertEqual(coverage.timeline_end_ts, 1_900)
        self.assertEqual(coverage.observed_time_slots, 4)
        self.assertEqual(coverage.expected_time_slots, 3)
        self.assertEqual(coverage.missing_time_slots, 0)
        self.assertEqual(coverage.longest_missing_run_slots, 0)
        self.assertEqual(coverage.irregular_time_slots, 1)
        self.assertEqual(coverage.timeline_coverage_rate, 1.0)

    def test_benchmark_can_be_outside_adaptive_candidates(self) -> None:
        results: list[Result] = []
        for index in range(6):
            start_ts = 1_000 + index * 300
            results.append(self._result(start_ts, 10, 5 if index < 4 else -5))
            results.append(self._result(start_ts, 60, 1))

        run = run_walk_forward(
            results,
            [10],
            train_size=4,
            test_size=2,
            bootstrap_samples=100,
            benchmark_cutoff=60,
            seed=42,
        )

        self.assertEqual(run.candidate_cutoffs, (10,))
        self.assertEqual(run.coverage[0].common_markets, 6)
        self.assertEqual(run.benchmarks[0].benchmark_cutoff, 60)
        self.assertAlmostEqual(run.benchmarks[0].roi_delta, -0.24)
        self.assertIsNone(run.folds[0].runner_up_cutoff)
        self.assertIsNone(run.folds[0].runner_up_train_roi)
        self.assertIsNone(run.folds[0].selection_margin)

    def test_selection_margin_records_deterministic_training_tie(self) -> None:
        results: list[Result] = []
        for index in range(4):
            start_ts = 1_000 + index * 300
            results.append(self._result(start_ts, 10, 1))
            results.append(self._result(start_ts, 60, 1))

        run = run_walk_forward(
            results,
            [60, 10],
            train_size=2,
            test_size=1,
            bootstrap_samples=100,
            seed=42,
        )

        fold = run.folds[0]
        self.assertEqual(fold.selected_cutoff, 10)
        self.assertEqual(fold.runner_up_cutoff, 60)
        self.assertAlmostEqual(fold.runner_up_train_roi, fold.train_roi)
        self.assertEqual(fold.selection_margin, 0.0)
        self.assertEqual(run.summaries[0].selection_margin_roi_pairs, 2)
        self.assertIsNone(run.summaries[0].selection_margin_roi_spearman)
        self.assertEqual(run.summaries[0].selection_margin_roi_loo_valid, 0)
        self.assertIsNone(run.summaries[0].selection_margin_roi_loo_min)
        self.assertIsNone(
            run.summaries[0].selection_margin_roi_loo_min_omitted_fold
        )
        self.assertIsNone(run.summaries[0].selection_margin_roi_loo_max)
        self.assertIsNone(
            run.summaries[0].selection_margin_roi_loo_max_omitted_fold
        )
        self.assertEqual(
            run.summaries[0].selection_margin_roi_loo_direction,
            "indeterminate",
        )
        self.assertIn(
            "selection_margin_oos_spearman=n/a (pairs=2)",
            format_walk_forward(run),
        )
        self.assertIn(
            "selection_margin_loo_range=n/a "
            "(valid=0/2, omitted_folds=n/a, direction=indeterminate)",
            format_walk_forward(run),
        )

    def test_selection_margin_spearman_tracks_monotonic_oos_ranks(self) -> None:
        results: list[Result] = []
        for index, pnl in enumerate([1, 2, 3, 4, 5, 6]):
            start_ts = 1_000 + index * 300
            results.append(self._result(start_ts, 10, pnl))
            results.append(self._result(start_ts, 60, 0))

        run = run_walk_forward(
            results,
            [10, 60],
            train_size=2,
            test_size=1,
            bootstrap_samples=100,
            seed=42,
        )

        summary = run.summaries[0]
        self.assertEqual(summary.selection_margin_roi_pairs, 4)
        self.assertAlmostEqual(summary.selection_margin_roi_spearman, 1.0)
        self.assertEqual(summary.selection_margin_roi_loo_valid, 4)
        self.assertAlmostEqual(summary.selection_margin_roi_loo_min, 1.0)
        self.assertEqual(summary.selection_margin_roi_loo_min_omitted_fold, 1)
        self.assertAlmostEqual(summary.selection_margin_roi_loo_max, 1.0)
        self.assertEqual(summary.selection_margin_roi_loo_max_omitted_fold, 1)
        self.assertEqual(
            summary.selection_margin_roi_loo_direction, "stable_positive"
        )
        self.assertIn(
            "selection_margin_oos_spearman=1.000 (pairs=4)",
            format_walk_forward(run),
        )
        self.assertIn(
            "selection_margin_loo_range=[1.000, 1.000] "
            "(valid=4/4, omitted_folds=min:F1,max:F1, "
            "direction=stable_positive)",
            format_walk_forward(run),
        )
        self.assertEqual(
            format_walk_forward(run).count(
                "LOO influence official min: omitted_fold=F1"
            ),
            1,
        )
        self.assertEqual(
            format_walk_forward(run).count(
                "LOO influence official max: omitted_fold=F1"
            ),
            1,
        )
        self.assertIn("not a confidence interval", format_walk_forward(run))
        self.assertIn("not a significance test", format_walk_forward(run))
        with TemporaryDirectory() as directory:
            _, _, chart = write_walk_forward_export(
                run,
                Path(directory),
                software_version="0.48.0",
                database_digest="0" * 64,
                parameters={"cutoffs": [10, 60]},
            )
            chart_text = chart.read_text(encoding="utf-8")
            ET.fromstring(chart_text)
            self.assertIn("Selection margin vs next-fold OOS ROI", chart_text)
            self.assertEqual(chart_text.count('data-margin-roi-pair="true"'), 4)
            self.assertIn('data-fold="1"', chart_text)
            self.assertIn('data-selection-margin="0.06"', chart_text)
            self.assertIn('data-fold-roi="0.12"', chart_text)
            self.assertIn("official rho=1.000 (n=4)", chart_text)
            self.assertIn(
                "LOO=[1.000,1.000] (4/4; min/max omit=F1/F1; "
                "direction=stable_positive)",
                chart_text,
            )
            self.assertIn(
                'r="9" fill="none" stroke="#B71C1C" stroke-width="2" '
                'stroke-dasharray="4 2" data-loo-influence="min" '
                'data-loo-rho="1" data-fold="1"',
                chart_text,
            )
            self.assertIn(
                'r="12" fill="none" stroke="#1B5E20" stroke-width="2" '
                'stroke-dasharray="1 2" data-loo-influence="max" '
                'data-loo-rho="1" data-fold="1"',
                chart_text,
            )
            self.assertIn("LOO min omit", chart_text)
            self.assertIn("LOO max omit", chart_text)
            self.assertIn("F1</text>", chart_text)
            self.assertIn(
                "selection margin 6.00%, next-fold OOS ROI 12.00%",
                chart_text,
            )

    def test_selection_margin_loo_extrema_trace_omitted_folds(self) -> None:
        results: list[Result] = []
        for index, pnl in enumerate([1, 2, 3, 5, 6, 4]):
            start_ts = 1_000 + index * 300
            results.append(self._result(start_ts, 10, pnl))
            results.append(self._result(start_ts, 60, 0))

        run = run_walk_forward(
            results,
            [10, 60],
            train_size=2,
            test_size=1,
            bootstrap_samples=100,
            seed=42,
        )

        summary = run.summaries[0]
        self.assertAlmostEqual(summary.selection_margin_roi_spearman, 0.4)
        self.assertEqual(summary.selection_margin_roi_loo_valid, 4)
        self.assertAlmostEqual(summary.selection_margin_roi_loo_min, -0.5)
        self.assertEqual(summary.selection_margin_roi_loo_min_omitted_fold, 1)
        self.assertAlmostEqual(summary.selection_margin_roi_loo_max, 1.0)
        self.assertEqual(summary.selection_margin_roi_loo_max_omitted_fold, 4)
        self.assertEqual(
            summary.selection_margin_roi_loo_direction, "sign_sensitive"
        )
        self.assertAlmostEqual(summary.selection_margin_roi_loo_max_abs_shift, 0.9)
        self.assertEqual(
            summary.selection_margin_roi_loo_max_abs_shift_omitted_fold, 1
        )
        self.assertEqual(
            [(row.omitted_fold, row.loo_rho) for row in run.loo_estimates],
            [(1, -0.5), (2, 0.5), (3, 0.5), (4, 1.0)],
        )
        report = format_walk_forward(run)
        self.assertIn(
            "LOO path official: F1=-0.500 [min], F2=0.500, F3=0.500, "
            "F4=1.000 [max].",
            report,
        )
        self.assertIn(
            "selection_margin_loo_range=[-0.500, 1.000] "
            "(valid=4/4, omitted_folds=min:F1,max:F4, "
            "direction=sign_sensitive)",
            report,
        )
        self.assertIn(
            "selection_margin_loo_max_abs_shift=0.900 (omit=F1)", report
        )
        self.assertIn("measures sensitivity, not statistical significance", report)
        self.assertIn(
            "LOO influence official min: omitted_fold=F1, loo_rho=-0.500, "
            "selection_margin=6.0%, oos_roi=12.0%, test_markets=1, "
            "test_spent=25.00, test_window_utc=1970-01-01T00:26:40Z to "
            "1970-01-01T00:26:40Z.",
            report,
        )
        self.assertIn(
            "LOO influence official max: omitted_fold=F4, loo_rho=1.000, "
            "selection_margin=22.0%, oos_roi=16.0%, test_markets=1, "
            "test_spent=25.00, test_window_utc=1970-01-01T00:41:40Z to "
            "1970-01-01T00:41:40Z.",
            report,
        )
        with TemporaryDirectory() as directory:
            _, _, chart = write_walk_forward_export(
                run,
                Path(directory),
                software_version="0.48.0",
                database_digest="0" * 64,
                parameters={"cutoffs": [10, 60]},
            )
            chart_text = chart.read_text(encoding="utf-8")
            ET.fromstring(chart_text)
            self.assertIn(
                'data-loo-influence="min" data-loo-rho="-0.5" data-fold="1"',
                chart_text,
            )
            self.assertIn(
                'data-loo-influence="max" data-loo-rho="1" data-fold="4"',
                chart_text,
            )
            self.assertIn(
                "Omitting official fold 1 gives min leave-one-fold-out "
                "Spearman rho -0.500",
                chart_text,
            )
            self.assertIn(
                "Omitting official fold 4 gives max leave-one-fold-out "
                "Spearman rho 1.000",
                chart_text,
            )
            influence_path = Path(directory) / "walk_forward_influence.csv"
            with influence_path.open(encoding="utf-8", newline="") as handle:
                influence_rows = list(csv.DictReader(handle))
            self.assertEqual(
                influence_rows,
                [
                    {
                        "source_kind": "official",
                        "role": "min",
                        "loo_direction": "sign_sensitive",
                        "omitted_fold": "1",
                        "loo_rho": "-0.5",
                        "selection_margin": "0.06",
                        "test_roi": "0.12",
                        "test_markets": "1",
                        "test_spent": "25",
                        "test_start_ts": "1600",
                        "test_end_ts": "1600",
                        "test_start_utc": "1970-01-01T00:26:40Z",
                        "test_end_utc": "1970-01-01T00:26:40Z",
                    },
                    {
                        "source_kind": "official",
                        "role": "max",
                        "loo_direction": "sign_sensitive",
                        "omitted_fold": "4",
                        "loo_rho": "1.0",
                        "selection_margin": "0.22",
                        "test_roi": "0.16",
                        "test_markets": "1",
                        "test_spent": "25",
                        "test_start_ts": "2500",
                        "test_end_ts": "2500",
                        "test_start_utc": "1970-01-01T00:41:40Z",
                        "test_end_utc": "1970-01-01T00:41:40Z",
                    },
                ],
            )
            loo_path = Path(directory) / "walk_forward_loo.csv"
            with loo_path.open(encoding="utf-8", newline="") as handle:
                loo_rows = list(csv.DictReader(handle))
            self.assertEqual(
                [
                    (
                        row["omitted_fold"],
                        row["full_rho"],
                        row["loo_rho"],
                        row["absolute_shift"],
                        row["is_max_absolute_shift"],
                        row["is_min"],
                        row["is_max"],
                        row["loo_direction"],
                    )
                    for row in loo_rows
                ],
                [
                    ("1", "0.4", "-0.5", "0.9", "True", "True", "False", "sign_sensitive"),
                    ("2", "0.4", "0.5", "0.1", "False", "False", "False", "sign_sensitive"),
                    ("3", "0.4", "0.5", "0.1", "False", "False", "False", "sign_sensitive"),
                    ("4", "0.4", "1", "0.6", "False", "False", "True", "sign_sensitive"),
                ],
            )
            self.assertEqual(loo_rows[0]["selection_margin"], "0.06")
            self.assertEqual(loo_rows[0]["test_roi"], "0.12")
            self.assertEqual(loo_rows[0]["test_start_utc"], "1970-01-01T00:26:40Z")
            self.assertEqual(loo_rows[3]["test_end_utc"], "1970-01-01T00:41:40Z")

    def test_selection_margin_loo_direction_can_be_stably_negative(self) -> None:
        results: list[Result] = []
        for index, pnl in enumerate([1, 2, 5, 6, 3, 4]):
            start_ts = 1_000 + index * 300
            results.append(self._result(start_ts, 10, pnl))
            results.append(self._result(start_ts, 60, 0))

        run = run_walk_forward(
            results,
            [10, 60],
            train_size=2,
            test_size=1,
            bootstrap_samples=100,
            seed=42,
        )

        summary = run.summaries[0]
        self.assertAlmostEqual(summary.selection_margin_roi_spearman, -0.8)
        self.assertAlmostEqual(summary.selection_margin_roi_loo_min, -1.0)
        self.assertAlmostEqual(summary.selection_margin_roi_loo_max, -0.5)
        self.assertEqual(
            summary.selection_margin_roi_loo_direction, "stable_negative"
        )
        report = format_walk_forward(run)
        self.assertIn("direction=stable_negative", report)
        self.assertIn("do not measure significance", report)

    def test_train_size_sensitivity_aligns_out_of_sample_folds(self) -> None:
        results: list[Result] = []
        for index in range(10):
            start_ts = 1_000 + index * 300
            results.append(self._result(start_ts, 10, 2 if index % 2 == 0 else -1))
            results.append(self._result(start_ts, 60, 0))

        run = run_walk_forward(
            results,
            [10, 60],
            train_size=4,
            test_size=2,
            bootstrap_samples=100,
            train_size_sensitivity=[2, 4],
            seed=42,
        )

        official_rows = [
            row
            for row in run.train_size_sensitivity
            if row.source_kind == "official"
        ]
        self.assertEqual([row.train_size for row in official_rows], [2, 4])
        self.assertTrue(all(row.evaluation_start == 4 for row in official_rows))
        self.assertTrue(all(row.folds == 3 for row in official_rows))
        self.assertTrue(all(row.test_markets == 6 for row in official_rows))
        self.assertTrue(all(row.test_start_ts == 2_200 for row in official_rows))
        self.assertTrue(all(row.test_end_ts == 3_700 for row in official_rows))
        report = format_walk_forward(run)
        self.assertIn("Training-window sensitivity", report)
        self.assertIn("same maximum training history", report)

    def test_walk_forward_reports_fold_level_max_drawdown(self) -> None:
        pnl_path = [0, 0, 10, -5, -10, 20]
        results = [
            self._result(1_000 + index * 300, 60, pnl)
            for index, pnl in enumerate(pnl_path)
        ]

        run = run_walk_forward(
            results,
            [60],
            train_size=2,
            test_size=1,
            bootstrap_samples=100,
            seed=42,
        )

        summary = run.summaries[0]
        self.assertAlmostEqual(summary.pnl, 15.0)
        self.assertEqual(summary.positive_folds, 2)
        self.assertEqual(summary.positive_fold_rate, 0.5)
        self.assertAlmostEqual(summary.median_fold_roi, 0.1)
        self.assertAlmostEqual(summary.fold_roi_mad, 0.4)
        self.assertEqual(summary.selection_margin_roi_pairs, 0)
        self.assertIsNone(summary.selection_margin_roi_spearman)
        self.assertEqual(summary.selection_margin_roi_loo_valid, 0)
        self.assertIsNone(summary.selection_margin_roi_loo_min)
        self.assertIsNone(summary.selection_margin_roi_loo_min_omitted_fold)
        self.assertIsNone(summary.selection_margin_roi_loo_max)
        self.assertIsNone(summary.selection_margin_roi_loo_max_omitted_fold)
        self.assertIsNone(summary.selection_margin_roi_loo_max_abs_shift)
        self.assertIsNone(
            summary.selection_margin_roi_loo_max_abs_shift_omitted_fold
        )
        self.assertEqual(summary.selection_margin_roi_loo_direction, "indeterminate")
        self.assertEqual(summary.worst_fold, 3)
        self.assertAlmostEqual(summary.worst_fold_roi, -0.4)
        self.assertAlmostEqual(summary.max_drawdown, 15.0)
        self.assertEqual(summary.drawdown_peak_fold, 1)
        self.assertEqual(summary.drawdown_trough_fold, 3)
        self.assertEqual(summary.drawdown_duration_folds, 3)
        self.assertEqual(summary.drawdown_recovery_fold, 4)
        self.assertIn(
            "max_drawdown=15.00 (peak->trough=1->3, duration=3 folds, recovery=4)",
            format_walk_forward(run),
        )
        self.assertIn("positive_folds=2/4 (50.0%)", format_walk_forward(run))
        self.assertIn("median_fold_roi=10.0%", format_walk_forward(run))
        self.assertIn("fold_roi_mad=40.0%", format_walk_forward(run))
        self.assertIn(
            "selection_margin_oos_spearman=n/a (pairs=0)",
            format_walk_forward(run),
        )
        self.assertIn(
            "LOO influence official: n/a "
            "(no valid leave-one-fold-out re-estimates).",
            format_walk_forward(run),
        )
        self.assertIn(
            "LOO path official: n/a "
            "(no valid leave-one-fold-out re-estimates).",
            format_walk_forward(run),
        )
        self.assertIn("worst_fold=3 (-40.0%)", format_walk_forward(run))
        self.assertIn("not a significance test", format_walk_forward(run))
        with TemporaryDirectory() as directory:
            _, _, chart = write_walk_forward_export(
                run,
                Path(directory),
                software_version="0.48.0",
                database_digest="0" * 64,
                parameters={"cutoffs": [60]},
            )
            chart_text = chart.read_text(encoding="utf-8")
            ET.fromstring(chart_text)
            self.assertIn('data-drawdown="peak"', chart_text)
            self.assertIn('data-drawdown="trough"', chart_text)
            self.assertIn('data-drawdown="recovery"', chart_text)
            self.assertIn("maximum drawdown recovery: fold 4", chart_text)
            self.assertIn('data-worst-fold="true"', chart_text)
            self.assertIn("worst OOS test fold: fold 3", chart_text)
            self.assertIn("fold ROI -40.00%", chart_text)
            self.assertEqual(chart_text.count('data-fold-roi="'), 4)
            self.assertIn('data-fold-roi="-0.4"', chart_text)
            self.assertIn("Fold OOS ROI", chart_text)
            self.assertNotIn("data-benchmark-roi", chart_text)
            self.assertNotIn("data-roi-pair", chart_text)
            self.assertIn("test window 1970-01-01T", chart_text)
            self.assertIn("data-test-start-ts", chart_text)
            self.assertIn("data-test-end-ts", chart_text)
            self.assertIn('data-test-markets="1"', chart_text)
            self.assertIn('data-test-spent="25"', chart_text)
            self.assertIn("test markets 1, spent 25.00 USDC", chart_text)
            self.assertIn('data-train-roi="0"', chart_text)
            self.assertIn('data-runner-up-cutoff="n/a"', chart_text)
            self.assertIn('data-runner-up-train-roi="n/a"', chart_text)
            self.assertIn('data-selection-margin="n/a"', chart_text)
            self.assertIn("runner-up n/a, selection margin n/a", chart_text)
            self.assertIn("No paired selection margins available", chart_text)
            self.assertNotIn('data-margin-roi-pair="true"', chart_text)
            self.assertIn("official rho=n/a (n=0)", chart_text)
            self.assertIn(
                "LOO=n/a (0/0; min/max omit=n/a; direction=indeterminate)",
                chart_text,
            )
            self.assertNotIn("data-loo-influence", chart_text)

    def test_worst_fold_tie_uses_earliest_oos_fold(self) -> None:
        results = [
            self._result(1_000 + index * 300, 60, pnl)
            for index, pnl in enumerate([0, 0, -5, -5])
        ]

        run = run_walk_forward(
            results,
            [60],
            train_size=2,
            test_size=1,
            bootstrap_samples=100,
            seed=42,
        )

        self.assertEqual(run.summaries[0].worst_fold, 1)
        self.assertAlmostEqual(run.summaries[0].worst_fold_roi, -0.2)

    def test_benchmark_requires_economic_hurdle_with_statistical_support(self) -> None:
        results: list[Result] = []
        for index in range(6):
            start_ts = 1_000 + index * 300
            results.append(self._result(start_ts, 10, 1))
            results.append(self._result(start_ts, 60, 0))

        run = run_walk_forward(
            results,
            [10],
            train_size=4,
            test_size=2,
            bootstrap_samples=100,
            benchmark_cutoff=60,
            minimum_roi_improvement=0.02,
            seed=42,
        )

        benchmark = run.benchmarks[0]
        self.assertAlmostEqual(benchmark.roi_delta, 0.04)
        self.assertAlmostEqual(benchmark.minimum_roi_improvement, 0.02)
        self.assertAlmostEqual(benchmark.excess_over_hurdle, 0.02)
        self.assertAlmostEqual(benchmark.excess_ci_low, 0.02)
        self.assertAlmostEqual(benchmark.excess_ci_high, 0.02)
        self.assertEqual(benchmark.bootstrap_hurdle_exceedance_rate, 1.0)
        self.assertEqual(benchmark.hurdle_status, "above_hurdle")
        self.assertIn("bootstrap_support", format_walk_forward(run))
        self.assertIn("neither a p-value nor a posterior probability", format_walk_forward(run))
        self.assertEqual(run.summaries[0].max_drawdown, 0.0)
        self.assertIsNone(run.summaries[0].drawdown_peak_fold)
        self.assertIsNone(run.summaries[0].drawdown_trough_fold)
        self.assertEqual(run.summaries[0].drawdown_duration_folds, 0)
        self.assertIsNone(run.summaries[0].drawdown_recovery_fold)

    def test_selection_stability_preserves_temporal_order(self) -> None:
        results: list[Result] = []
        adaptive_path = [5, 5, -5, -5, 5, 5]
        for index, adaptive_pnl in enumerate(adaptive_path):
            start_ts = 1_000 + index * 300
            results.append(self._result(start_ts, 10, adaptive_pnl))
            results.append(self._result(start_ts, 60, 0))

        run = run_walk_forward(
            results,
            [10, 60],
            train_size=2,
            test_size=1,
            bootstrap_samples=100,
            seed=42,
        )

        self.assertEqual([row.selected_cutoff for row in run.folds], [10, 10, 60, 10])
        stability = run.selection_stability[0]
        self.assertEqual(stability.folds, 4)
        self.assertEqual(stability.unique_cutoffs, 2)
        self.assertEqual(stability.switches, 2)
        self.assertEqual(stability.switch_opportunities, 3)
        self.assertAlmostEqual(stability.switch_rate, 2 / 3)
        self.assertEqual(stability.longest_run, 2)
        self.assertIn("switches=2/3", format_walk_forward(run))

    def test_block_size_robustness_changes_only_uncertainty(self) -> None:
        pnl_path = [1, 1, 1, 1, 10, 10, 10, -2, -2, -2, -2, -2]
        results = [
            self._result(1_000 + index * 300, 60, pnl)
            for index, pnl in enumerate(pnl_path)
        ]
        run = run_walk_forward(
            results,
            [60],
            train_size=4,
            test_size=2,
            bootstrap_samples=2_000,
            bootstrap_block_size=1,
            bootstrap_block_sizes=[1, 4],
            seed=7,
        )

        independent, blocked = run.robustness
        self.assertEqual(independent.test_markets, 8)
        self.assertEqual(independent.bootstrap_blocks_per_draw, 8)
        self.assertEqual(blocked.bootstrap_blocks_per_draw, 2)
        self.assertFalse(independent.bootstrap_degenerate)
        self.assertFalse(blocked.bootstrap_degenerate)
        self.assertEqual(independent.roi, blocked.roi)
        self.assertNotEqual(
            (independent.roi_ci_low, independent.roi_ci_high),
            (blocked.roi_ci_low, blocked.roi_ci_high),
        )

    def test_warns_when_bootstrap_block_spans_entire_oos_sample(self) -> None:
        results = [
            self._result(1_000 + index * 300, 60, pnl)
            for index, pnl in enumerate([1, 1, 1, 1, 5, -5])
        ]
        run = run_walk_forward(
            results,
            [60],
            train_size=4,
            test_size=2,
            bootstrap_samples=100,
            bootstrap_block_size=2,
            seed=42,
        )

        robustness = run.robustness[0]
        self.assertEqual(robustness.test_markets, 2)
        self.assertEqual(robustness.bootstrap_blocks_per_draw, 1)
        self.assertTrue(robustness.bootstrap_degenerate)
        report = format_walk_forward(run)
        self.assertIn("blocks/draw=1", report)
        self.assertIn("cannot estimate sampling uncertainty", report)

    def test_benchmark_delta_uses_same_block_size_robustness(self) -> None:
        adaptive_path = [1, 1, 1, 1, 10, 10, 10, -2, -2, -2, -2, -2]
        results: list[Result] = []
        for index, adaptive_pnl in enumerate(adaptive_path):
            start_ts = 1_000 + index * 300
            results.append(self._result(start_ts, 10, adaptive_pnl))
            results.append(self._result(start_ts, 60, 0))
        run = run_walk_forward(
            results,
            [10],
            train_size=4,
            test_size=2,
            bootstrap_samples=2_000,
            bootstrap_block_size=1,
            bootstrap_block_sizes=[1, 4],
            benchmark_cutoff=60,
            seed=7,
        )

        independent, blocked = run.benchmarks
        self.assertEqual(independent.roi_delta, blocked.roi_delta)
        self.assertNotEqual(
            (independent.roi_delta_ci_low, independent.roi_delta_ci_high),
            (blocked.roi_delta_ci_low, blocked.roi_delta_ci_high),
        )

    def test_benchmark_bootstrap_support_is_reproducible_and_non_binary(self) -> None:
        results: list[Result] = []
        adaptive_path = [1, 1, 1, 1, 1, -1]
        for index, adaptive_pnl in enumerate(adaptive_path):
            start_ts = 1_000 + index * 300
            results.append(self._result(start_ts, 10, adaptive_pnl))
            results.append(self._result(start_ts, 60, 0))

        first = run_walk_forward(
            results,
            [10],
            train_size=4,
            test_size=2,
            bootstrap_samples=1_000,
            benchmark_cutoff=60,
            minimum_roi_improvement=0.01,
            seed=42,
        )
        second = run_walk_forward(
            results,
            [10],
            train_size=4,
            test_size=2,
            bootstrap_samples=1_000,
            benchmark_cutoff=60,
            minimum_roi_improvement=0.01,
            seed=42,
        )

        support = first.benchmarks[0].bootstrap_hurdle_exceedance_rate
        self.assertEqual(
            support,
            second.benchmarks[0].bootstrap_hurdle_exceedance_rate,
        )
        self.assertGreater(support, 0.20)
        self.assertLess(support, 0.30)

    def test_export_chart_preserves_empty_result(self) -> None:
        run = run_walk_forward([], [60], train_size=5, test_size=2)
        with TemporaryDirectory() as directory:
            _, _, chart = write_walk_forward_export(
                run,
                Path(directory),
                software_version="0.48.0",
                database_digest="0" * 64,
                parameters={"cutoffs": [60]},
            )
            chart_text = chart.read_text(encoding="utf-8")
            ET.fromstring(chart_text)
            self.assertIn("No eligible walk-forward folds", chart_text)
            self.assertNotIn("<polyline", chart_text)
            self.assertNotIn("<circle", chart_text)
            self.assertNotIn("data-drawdown", chart_text)
            self.assertNotIn("data-worst-fold", chart_text)
            self.assertNotIn("data-fold-roi", chart_text)
            self.assertNotIn("data-benchmark-roi", chart_text)
            self.assertNotIn("data-test-start-ts", chart_text)
            self.assertNotIn("data-test-end-ts", chart_text)
            self.assertNotIn("data-test-markets", chart_text)
            self.assertNotIn("data-test-spent", chart_text)
            self.assertNotIn("data-train-roi", chart_text)
            self.assertNotIn("data-selection-margin", chart_text)

    def test_analysis_fingerprint_is_canonical_and_configuration_sensitive(self) -> None:
        first = analysis_fingerprint(
            software_version="0.48.0",
            database_digest="a" * 64,
            parameters={"seed": 42, "cutoffs": [10, 60]},
            candidate_cutoffs=(10, 60),
        )
        reordered = analysis_fingerprint(
            software_version="0.48.0",
            database_digest="a" * 64,
            parameters={"cutoffs": [10, 60], "seed": 42},
            candidate_cutoffs=(10, 60),
        )
        changed_parameter = analysis_fingerprint(
            software_version="0.48.0",
            database_digest="a" * 64,
            parameters={"seed": 43, "cutoffs": [10, 60]},
            candidate_cutoffs=(10, 60),
        )
        changed_database = analysis_fingerprint(
            software_version="0.48.0",
            database_digest="b" * 64,
            parameters={"seed": 42, "cutoffs": [10, 60]},
            candidate_cutoffs=(10, 60),
        )
        changed_revision = analysis_fingerprint(
            software_version="0.48.0",
            database_digest="a" * 64,
            parameters={"seed": 42, "cutoffs": [10, 60]},
            candidate_cutoffs=(10, 60),
            code_revision="c" * 40,
        )
        changed_artifact = analysis_fingerprint(
            software_version="0.48.0",
            database_digest="a" * 64,
            parameters={"seed": 42, "cutoffs": [10, 60]},
            candidate_cutoffs=(10, 60),
            artifacts={"result.csv": "d" * 64},
        )

        self.assertEqual(first, reordered)
        self.assertNotEqual(first, changed_parameter)
        self.assertNotEqual(first, changed_database)
        self.assertNotEqual(first, changed_revision)
        self.assertNotEqual(first, changed_artifact)
        self.assertEqual(len(first), 64)
        self.assertTrue(all(character in "0123456789abcdef" for character in first))

    def test_code_revision_marks_uncommitted_work_without_exposing_paths(self) -> None:
        revision = detect_code_revision(Path(__file__).resolve().parents[1])

        self.assertIsNotNone(revision)
        commit = revision.removesuffix("-dirty")
        self.assertEqual(len(commit), 40)
        self.assertTrue(all(character in "0123456789abcdef" for character in commit))

    def test_manifest_verifier_detects_tampering_and_database_mismatch(self) -> None:
        run = run_walk_forward([], [60], train_size=5, test_size=2)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "snapshot.db"
            database.write_bytes(b"fixed research snapshot")
            manifest_path, folds_path, _ = write_walk_forward_export(
                run,
                root / "export",
                software_version="0.48.0",
                database_digest=database_sha256(database),
                parameters={"cutoffs": [60], "seed": 42},
                code_revision="e" * 40,
            )

            fingerprint, database_verified = verify_walk_forward_manifest(
                manifest_path
            )
            verified_fingerprint, database_verified_with_snapshot = (
                verify_walk_forward_manifest(
                    manifest_path,
                    database_path=database,
                )
            )
            self.assertEqual(fingerprint, verified_fingerprint)
            self.assertFalse(database_verified)
            self.assertTrue(database_verified_with_snapshot)

            wrong_database = root / "wrong.db"
            wrong_database.write_bytes(b"different snapshot")
            with self.assertRaisesRegex(ValueError, "database_sha256 mismatch"):
                verify_walk_forward_manifest(
                    manifest_path,
                    database_path=wrong_database,
                )

            tampered = json.loads(manifest_path.read_text(encoding="utf-8"))
            tampered["parameters"]["seed"] = 43
            tampered_path = root / "tampered.json"
            tampered_path.write_text(
                json.dumps(tampered, ensure_ascii=False, sort_keys=True),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "analysis_fingerprint mismatch"):
                verify_walk_forward_manifest(tampered_path)

            unsafe = json.loads(manifest_path.read_text(encoding="utf-8"))
            folds_digest = unsafe["artifacts"].pop("walk_forward_folds.csv")
            unsafe["files"]["folds"] = "../walk_forward_folds.csv"
            unsafe["artifacts"]["../walk_forward_folds.csv"] = folds_digest
            unsafe_path = root / "unsafe.json"
            unsafe_path.write_text(json.dumps(unsafe), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "plain filenames"):
                verify_walk_forward_manifest(unsafe_path)

            folds_path.write_text("tampered\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "artifact SHA-256 mismatch"):
                verify_walk_forward_manifest(manifest_path)

    def test_export_is_deterministic_and_records_provenance(self) -> None:
        results: list[Result] = []
        for index in range(6):
            start_ts = 1_000 + index * 300
            results.append(self._result(start_ts, 10, 5 if index < 4 else -5))
            results.append(self._result(start_ts, 60, 1))
        run = run_walk_forward(
            results,
            [60, 10],
            train_size=4,
            test_size=2,
            bootstrap_samples=100,
            bootstrap_block_size=2,
            bootstrap_block_sizes=[1, 2],
            benchmark_cutoff=60,
            minimum_roi_improvement=0.01,
            train_size_sensitivity=[2, 4],
            seed=42,
        )
        parameters = {
            "cutoffs": [10, 60],
            "stake": 25.0,
            "latency_ms": 250,
            "train_markets": 4,
            "train_market_sizes": [2, 4],
            "test_markets": 2,
            "bootstrap_samples": 100,
            "bootstrap_block_size": 2,
            "bootstrap_block_sizes": [1, 2],
            "benchmark_cutoff": 60,
            "minimum_roi_improvement_bps": 100.0,
            "seed": 42,
        }

        with TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "fixture.db"
            database.write_bytes(b"deterministic database fixture")
            digest = database_sha256(database)
            first_manifest, first_folds, first_chart = write_walk_forward_export(
                run,
                root / "first",
                software_version="0.48.0",
                database_digest=digest,
                code_revision="d" * 40,
                parameters=parameters,
            )
            second_manifest, second_folds, second_chart = write_walk_forward_export(
                run,
                root / "second",
                software_version="0.48.0",
                database_digest=digest,
                code_revision="d" * 40,
                parameters=parameters,
            )

            self.assertEqual(first_manifest.read_bytes(), second_manifest.read_bytes())
            self.assertEqual(first_folds.read_bytes(), second_folds.read_bytes())
            self.assertEqual(first_chart.read_bytes(), second_chart.read_bytes())
            first_influence = first_manifest.parent / "walk_forward_influence.csv"
            second_influence = second_manifest.parent / "walk_forward_influence.csv"
            first_loo = first_manifest.parent / "walk_forward_loo.csv"
            second_loo = second_manifest.parent / "walk_forward_loo.csv"
            self.assertEqual(first_influence.read_bytes(), second_influence.read_bytes())
            self.assertEqual(first_loo.read_bytes(), second_loo.read_bytes())
            manifest = json.loads(first_manifest.read_text(encoding="utf-8"))
            self.assertEqual(manifest["schema_version"], 37)
            self.assertEqual(manifest["software_version"], "0.48.0")
            self.assertEqual(manifest["code_revision"], "d" * 40)
            self.assertEqual(manifest["database_sha256"], digest)
            self.assertEqual(len(digest), 64)
            self.assertEqual(manifest["candidate_cutoffs"], [10, 60])
            self.assertEqual(manifest["parameters"], parameters)
            self.assertEqual(
                manifest["analysis_fingerprint"],
                analysis_fingerprint(
                    software_version="0.48.0",
                    database_digest=digest,
                    parameters=parameters,
                    candidate_cutoffs=(10, 60),
                    code_revision="d" * 40,
                    artifacts=manifest["artifacts"],
                ),
            )
            self.assertEqual(
                manifest["coverage"][0],
                {
                    "any_cutoff_markets": 6,
                    "common_markets": 6,
                    "complete_case_rate": 1.0,
                    "excluded_incomplete": 0,
                    "expected_time_slots": 6,
                    "irregular_time_slots": 0,
                    "longest_missing_run_slots": 0,
                    "missing_time_slots": 0,
                    "observed_time_slots": 6,
                    "required_cutoffs": 2,
                    "source_kind": "official",
                    "timeline_coverage_rate": 1.0,
                    "timeline_end_ts": 2_500,
                    "timeline_start_ts": 1_000,
                },
            )
            self.assertEqual(
                manifest["selection_stability"],
                [
                    {
                        "folds": 1,
                        "longest_run": 1,
                        "source_kind": "official",
                        "switch_opportunities": 0,
                        "switch_rate": None,
                        "switches": 0,
                        "unique_cutoffs": 1,
                    }
                ],
            )
            self.assertEqual(manifest["summaries"][0]["max_drawdown"], 10.0)
            self.assertEqual(manifest["summaries"][0]["positive_folds"], 0)
            self.assertEqual(manifest["summaries"][0]["positive_fold_rate"], 0.0)
            self.assertEqual(manifest["summaries"][0]["median_fold_roi"], -0.2)
            self.assertEqual(manifest["summaries"][0]["fold_roi_mad"], 0.0)
            self.assertEqual(
                manifest["summaries"][0]["selection_margin_roi_pairs"], 1
            )
            self.assertIsNone(
                manifest["summaries"][0]["selection_margin_roi_spearman"]
            )
            self.assertEqual(
                manifest["summaries"][0]["selection_margin_roi_loo_valid"], 0
            )
            self.assertIsNone(
                manifest["summaries"][0]["selection_margin_roi_loo_min"]
            )
            self.assertIsNone(
                manifest["summaries"][0][
                    "selection_margin_roi_loo_min_omitted_fold"
                ]
            )
            self.assertIsNone(
                manifest["summaries"][0]["selection_margin_roi_loo_max"]
            )
            self.assertIsNone(
                manifest["summaries"][0][
                    "selection_margin_roi_loo_max_omitted_fold"
                ]
            )
            self.assertEqual(
                manifest["summaries"][0]["selection_margin_roi_loo_direction"],
                "indeterminate",
            )
            self.assertIsNone(
                manifest["summaries"][0]["selection_margin_roi_loo_max_abs_shift"]
            )
            self.assertIsNone(
                manifest["summaries"][0][
                    "selection_margin_roi_loo_max_abs_shift_omitted_fold"
                ]
            )
            self.assertEqual(manifest["summaries"][0]["worst_fold"], 1)
            self.assertEqual(manifest["summaries"][0]["worst_fold_roi"], -0.2)
            self.assertEqual(manifest["summaries"][0]["drawdown_peak_fold"], 0)
            self.assertEqual(manifest["summaries"][0]["drawdown_trough_fold"], 1)
            self.assertEqual(manifest["summaries"][0]["drawdown_duration_folds"], 1)
            self.assertIsNone(manifest["summaries"][0]["drawdown_recovery_fold"])
            official_sensitivity = [
                row
                for row in manifest["train_size_sensitivity"]
                if row["source_kind"] == "official"
            ]
            self.assertEqual(
                [row["train_size"] for row in official_sensitivity], [2, 4]
            )
            self.assertTrue(
                all(row["evaluation_start"] == 4 for row in official_sensitivity)
            )
            self.assertEqual(
                {row["test_start_ts"] for row in official_sensitivity}, {2_200}
            )
            self.assertEqual(
                {row["test_end_ts"] for row in official_sensitivity}, {2_500}
            )
            self.assertEqual(
                [row["block_size"] for row in manifest["block_size_robustness"]],
                [1, 2],
            )
            self.assertEqual(
                [
                    row["bootstrap_blocks_per_draw"]
                    for row in manifest["block_size_robustness"]
                ],
                [2, 1],
            )
            self.assertEqual(
                [
                    row["bootstrap_degenerate"]
                    for row in manifest["block_size_robustness"]
                ],
                [False, True],
            )
            self.assertEqual(
                [row["bootstrap_block_size"] for row in manifest["benchmarks"]],
                [1, 2],
            )
            self.assertTrue(
                all(row["benchmark_cutoff"] == 60 for row in manifest["benchmarks"])
            )
            self.assertTrue(
                all(
                    row["minimum_roi_improvement"] == 0.01
                    and row["hurdle_status"] == "below_hurdle"
                    and 0.0 <= row["bootstrap_hurdle_exceedance_rate"] <= 1.0
                    for row in manifest["benchmarks"]
                )
            )
            self.assertEqual(
                manifest["files"],
                {
                    "chart": "walk_forward_oos.svg",
                    "folds": "walk_forward_folds.csv",
                    "influence": "walk_forward_influence.csv",
                    "loo": "walk_forward_loo.csv",
                },
            )
            self.assertEqual(
                set(manifest["artifacts"]),
                {
                    "walk_forward_folds.csv",
                    "walk_forward_influence.csv",
                    "walk_forward_loo.csv",
                    "walk_forward_oos.svg",
                },
            )
            self.assertTrue(
                all(
                    len(digest) == 64
                    and all(character in "0123456789abcdef" for character in digest)
                    for digest in manifest["artifacts"].values()
                )
            )
            self.assertNotIn("database_path", manifest)
            self.assertNotIn("generated_at", manifest)
            folds_text = first_folds.read_text(encoding="utf-8")
            self.assertTrue(folds_text.startswith("source_kind,fold,selected_cutoff,"))
            self.assertIn(
                "train_roi,runner_up_cutoff,runner_up_train_roi,selection_margin,",
                folds_text,
            )
            self.assertIn("official,1,10,", folds_text)
            self.assertIn(",0.2,60,0.04,0.16,", folds_text)
            self.assertIn(",60,50,2,0.04", folds_text)
            self.assertEqual(
                first_influence.read_text(encoding="utf-8"),
                "source_kind,role,loo_direction,omitted_fold,loo_rho,selection_margin,"
                "test_roi,test_markets,test_spent,test_start_ts,test_end_ts,"
                "test_start_utc,test_end_utc\n",
            )
            self.assertEqual(
                first_loo.read_text(encoding="utf-8"),
                "source_kind,omitted_fold,full_rho,loo_rho,absolute_shift,"
                "is_max_absolute_shift,is_min,is_max,loo_direction,selection_margin,"
                "test_roi,test_markets,test_spent,test_start_ts,test_end_ts,"
                "test_start_utc,test_end_utc\n",
            )
            chart_text = first_chart.read_text(encoding="utf-8")
            ET.fromstring(chart_text)
            self.assertIn("Cumulative OOS PnL", chart_text)
            self.assertIn("cutoff 10s", chart_text)
            self.assertIn("official fold 1", chart_text)
            self.assertIn('data-drawdown="peak"', chart_text)
            self.assertIn('data-drawdown="trough"', chart_text)
            self.assertNotIn('data-drawdown="recovery"', chart_text)
            self.assertIn('data-worst-fold="true"', chart_text)
            self.assertIn('data-fold-roi="-0.2"', chart_text)
            self.assertIn('data-benchmark-roi="0.04"', chart_text)
            self.assertIn('data-roi-delta="-0.24"', chart_text)
            self.assertIn('data-roi-pair="true"', chart_text)
            self.assertIn("adaptive - fixed -24.00%", chart_text)
            self.assertIn("fixed benchmark", chart_text)
            self.assertIn('data-test-start-ts="2200"', chart_text)
            self.assertIn('data-test-end-ts="2500"', chart_text)
            self.assertIn('data-test-markets="2"', chart_text)
            self.assertIn('data-test-spent="50"', chart_text)
            self.assertIn("test markets 2, spent 50.00 USDC", chart_text)
            self.assertIn('data-train-roi="0.2"', chart_text)
            self.assertIn('data-runner-up-cutoff="60"', chart_text)
            self.assertIn('data-runner-up-train-roi="0.04"', chart_text)
            self.assertIn('data-selection-margin="0.16"', chart_text)
            self.assertNotIn("data-loo-influence", chart_text)
            self.assertIn(
                "training ROI 20.00%, runner-up cutoff 60s at 4.00%, "
                "selection margin 16.00%",
                chart_text,
            )
            self.assertIn(
                "test window 1970-01-01T00:36:40Z to 1970-01-01T00:41:40Z",
                chart_text,
            )
            self.assertIn("Fold ROI normalized by test spend", chart_text)
            self.assertIn('data-margin-roi-pair="true"', chart_text)
            self.assertIn('data-fold="1"', chart_text)
            self.assertIn(
                'data-selection-margin="0.16" data-fold-roi="-0.2"',
                chart_text,
            )
            self.assertIn("official rho=n/a (n=1)", chart_text)
            self.assertIn("F1</text>", chart_text)
            self.assertIn('height="940"', chart_text)

    def test_rejects_invalid_walk_forward_windows(self) -> None:
        with self.assertRaises(ValueError):
            run_walk_forward([], [60], train_size=0, test_size=1)
        with self.assertRaises(ValueError):
            run_walk_forward([], [], train_size=1, test_size=1)
        with self.assertRaises(ValueError):
            run_walk_forward(
                [], [60], train_size=1, test_size=1, bootstrap_samples=0
            )
        with self.assertRaises(ValueError):
            run_walk_forward(
                [], [60], train_size=1, test_size=1, bootstrap_block_size=0
            )
        with self.assertRaises(ValueError):
            run_walk_forward(
                [],
                [60],
                train_size=1,
                test_size=1,
                bootstrap_block_sizes=[1, 0],
            )
        with self.assertRaises(ValueError):
            run_walk_forward(
                [], [60], train_size=1, test_size=1, benchmark_cutoff=0
            )
        with self.assertRaises(ValueError):
            run_walk_forward(
                [],
                [60],
                train_size=1,
                test_size=1,
                minimum_roi_improvement=-0.01,
            )
        with self.assertRaises(ValueError):
            run_walk_forward(
                [],
                [60],
                train_size=1,
                test_size=1,
                minimum_roi_improvement=0.01,
            )
        with self.assertRaises(ValueError):
            run_walk_forward(
                [],
                [60],
                train_size=2,
                test_size=1,
                evaluation_start=1,
            )
        with self.assertRaises(ValueError):
            run_walk_forward(
                [],
                [60],
                train_size=1,
                test_size=1,
                train_size_sensitivity=[1, 0],
            )


if __name__ == "__main__":
    unittest.main()
