from __future__ import annotations

import json
import math
import random
import sqlite3
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from statistics import median

from .orderbook import simulate_buy

MAX_EXECUTION_WAIT_MS = 2_000
MAX_REFERENCE_AGE_MS = 5_000
OPENING_REFERENCE_LOOKBACK_MS = 2_000
OPENING_REFERENCE_LOOKAHEAD_MS = 5_000
MARKET_INTERVAL_SECONDS = 300


@dataclass(frozen=True)
class Result:
    slug: str
    market_start_ts: int
    cutoff: int
    source_kind: str
    side: str
    won: bool
    shares: float
    spent: float
    pnl: float
    average_price: float
    slippage_bps: float
    fee_bps: float
    fully_filled: bool
    execution_latency_ms: int
    book_wait_ms: int
    reference_age_ms: int
    opening_reference_offset_ms: int


@dataclass(frozen=True)
class Summary:
    source_kind: str
    cutoff: int
    trades: int
    wins: int
    spent: float
    pnl: float
    roi: float
    share_weighted_hit_rate: float
    break_even_hit_rate: float
    mean_implied_probability: float
    brier_score: float
    brier_ci_low: float
    brier_ci_high: float
    brier_skill_vs_50: float
    log_loss: float
    log_loss_ci_low: float
    log_loss_ci_high: float
    log_loss_skill_vs_50: float
    expected_calibration_error: float
    expected_calibration_error_ci_low: float
    expected_calibration_error_ci_high: float
    maximum_calibration_error: float
    calibration_gap: float
    calibration_gap_ci_low: float
    calibration_gap_ci_high: float
    median_book_wait_ms: float
    p95_book_wait_ms: float
    median_reference_age_ms: float
    p95_reference_age_ms: float
    median_opening_reference_offset_ms: float
    post_start_opening_rate: float
    share_weighted_slippage_bps: float
    cost_weighted_fee_bps: float
    all_in_cost_bps: float
    all_in_cost_ci_low: float
    all_in_cost_ci_high: float
    fees_paid: float
    fee_free_roi: float
    fee_roi_drag: float
    fee_roi_drag_ci_low: float
    fee_roi_drag_ci_high: float
    roi_ci_low: float
    roi_ci_high: float


@dataclass(frozen=True)
class FeeStress:
    source_kind: str
    cutoff: int
    fee_multiplier: float
    fees_paid: float
    spent: float
    pnl: float
    roi: float
    roi_ci_low: float
    roi_ci_high: float


@dataclass(frozen=True)
class CalibrationBin:
    source_kind: str
    cutoff: int
    bin_index: int
    bin_count: int
    lower_probability: float
    upper_probability: float
    trades: int
    mean_implied_probability: float
    realized_hit_rate: float
    realized_hit_rate_ci_low: float
    realized_hit_rate_ci_high: float
    calibration_gap: float
    brier_score: float
    share_weighted_slippage_bps: float
    cost_weighted_fee_bps: float
    all_in_cost_bps: float


@dataclass(frozen=True)
class DirectionalCalibration:
    source_kind: str
    cutoff: int
    side: str
    trades: int
    mean_implied_probability: float
    realized_hit_rate: float
    calibration_gap: float
    calibration_gap_ci_low: float
    calibration_gap_ci_high: float
    brier_score: float
    log_loss: float
    log_loss_ci_low: float
    log_loss_ci_high: float
    log_loss_skill_vs_50: float


@dataclass(frozen=True)
class SignalBenchmark:
    source_kind: str
    cutoff: int
    trades: int
    signal_up_rate: float
    outcome_up_rate: float
    signal_hit_rate: float
    delta_vs_always_up: float
    delta_vs_always_up_ci_low: float
    delta_vs_always_up_ci_high: float
    delta_vs_always_down: float
    delta_vs_always_down_ci_low: float
    delta_vs_always_down_ci_high: float


@dataclass(frozen=True)
class DirectionEconomicBenchmark:
    source_kind: str
    cutoff: int
    signal_eligible: int
    always_up_eligible: int
    always_down_eligible: int
    common_markets: int
    signal_retention_rate: float | None
    signal_eligible_up_choice_rate: float | None
    common_signal_up_choice_rate: float | None
    signal_up_choice_shift: float | None
    signal_eligible_outcome_up_rate: float | None
    common_outcome_up_rate: float | None
    outcome_up_rate_shift: float | None
    signal_roi: float | None
    always_up_roi: float | None
    always_down_roi: float | None
    roi_delta_vs_up: float | None
    roi_delta_vs_up_ci_low: float | None
    roi_delta_vs_up_ci_high: float | None
    roi_delta_vs_down: float | None
    roi_delta_vs_down_ci_low: float | None
    roi_delta_vs_down_ci_high: float | None
    minimum_roi_improvement: float
    up_hurdle_exceedance_rate: float | None
    down_hurdle_exceedance_rate: float | None
    roi_delta_vs_best_fixed: float | None
    roi_delta_vs_best_fixed_ci_low: float | None
    roi_delta_vs_best_fixed_ci_high: float | None
    both_hurdle_exceedance_rate: float | None
    bootstrap_samples: int
    bootstrap_block_size: int
    seed: int


@dataclass(frozen=True)
class Eligibility:
    source_kind: str
    cutoff: int
    database_markets: int
    candidate_markets: int
    resolution_rate: float | None
    eligible: int
    eligible_rate: float | None
    missing_opening_reference: int
    excluded_opening_offset: int
    missing_cutoff_reference: int
    excluded_reference_age: int
    missing_book: int
    no_fill: int
    partial_fills: int
    partial_fill_rate: float | None
    mean_stake_utilization: float | None
    timeline_start_ts: int | None = None
    timeline_end_ts: int | None = None
    observed_time_slots: int = 0
    expected_time_slots: int = 0
    missing_time_slots: int = 0
    longest_missing_run_slots: int = 0
    irregular_time_slots: int = 0
    timeline_coverage_rate: float | None = None


@dataclass(frozen=True)
class BacktestRun:
    results: list[Result]
    eligibility: list[Eligibility]


@dataclass(frozen=True)
class LatencySweepRow:
    source_kind: str
    cutoff: int
    latency_ms: int
    eligible_at_latency: int
    common_markets: int
    common_retention_rate: float | None
    mean_stake_utilization: float | None
    stake_utilization_delta: float | None
    stake_utilization_delta_ci_low: float | None
    stake_utilization_delta_ci_high: float | None
    minimum_stake_utilization_decline: float
    stake_utilization_decline_probability: float | None
    entry_cost_per_share: float | None
    entry_cost_delta_bps: float | None
    entry_cost_delta_ci_low: float | None
    entry_cost_delta_ci_high: float | None
    minimum_entry_cost_increase_bps: float
    entry_cost_increase_probability: float | None
    spent: float
    pnl: float
    roi: float | None
    baseline_latency_ms: int
    roi_delta: float | None
    roi_delta_ci_low: float | None
    roi_delta_ci_high: float | None
    minimum_roi_degradation: float
    degradation_probability: float | None
    joint_harm_probability: float | None
    bootstrap_samples: int
    bootstrap_block_size: int
    seed: int


@dataclass(frozen=True)
class StakeSweepRow:
    source_kind: str
    cutoff: int
    stake: float
    eligible_at_stake: int
    common_markets: int
    common_retention_rate: float | None
    full_fill_rate: float | None
    full_fill_rate_ci_low: float | None
    full_fill_rate_ci_high: float | None
    mean_stake_utilization: float | None
    stake_utilization_delta: float | None
    stake_utilization_delta_ci_low: float | None
    stake_utilization_delta_ci_high: float | None
    minimum_stake_utilization_decline: float
    stake_utilization_decline_probability: float | None
    share_weighted_slippage_bps: float | None
    cost_weighted_fee_bps: float | None
    all_in_cost_bps: float | None
    all_in_cost_delta_bps: float | None
    all_in_cost_delta_ci_low: float | None
    all_in_cost_delta_ci_high: float | None
    minimum_all_in_cost_increase_bps: float
    all_in_cost_increase_probability: float | None
    pnl: float
    roi: float | None
    baseline_stake: float
    roi_delta: float | None
    roi_delta_ci_low: float | None
    roi_delta_ci_high: float | None
    minimum_roi_degradation: float
    degradation_probability: float | None
    bootstrap_samples: int
    bootstrap_block_size: int
    seed: int


@dataclass(frozen=True)
class WalkForwardCoverage:
    source_kind: str
    required_cutoffs: int
    any_cutoff_markets: int
    common_markets: int
    excluded_incomplete: int
    complete_case_rate: float | None
    timeline_start_ts: int | None
    timeline_end_ts: int | None
    observed_time_slots: int
    expected_time_slots: int
    missing_time_slots: int
    longest_missing_run_slots: int
    irregular_time_slots: int
    timeline_coverage_rate: float | None


@dataclass(frozen=True)
class WalkForwardFold:
    source_kind: str
    fold: int
    selected_cutoff: int
    train_markets: int
    test_markets: int
    train_start_ts: int
    train_end_ts: int
    test_start_ts: int
    test_end_ts: int
    train_roi: float
    runner_up_cutoff: int | None
    runner_up_train_roi: float | None
    selection_margin: float | None
    test_spent: float
    test_pnl: float
    test_roi: float
    benchmark_cutoff: int | None
    benchmark_test_spent: float | None
    benchmark_test_pnl: float | None
    benchmark_test_roi: float | None


@dataclass(frozen=True)
class WalkForwardSummary:
    source_kind: str
    folds: int
    test_markets: int
    spent: float
    pnl: float
    roi: float
    positive_folds: int
    positive_fold_rate: float
    median_fold_roi: float
    fold_roi_mad: float
    selection_margin_roi_pairs: int
    selection_margin_roi_spearman: float | None
    selection_margin_roi_loo_valid: int
    selection_margin_roi_loo_min: float | None
    selection_margin_roi_loo_min_omitted_fold: int | None
    selection_margin_roi_loo_max: float | None
    selection_margin_roi_loo_max_omitted_fold: int | None
    selection_margin_roi_loo_max_abs_shift: float | None
    selection_margin_roi_loo_max_abs_shift_omitted_fold: int | None
    selection_margin_roi_loo_direction: str
    worst_fold: int
    worst_fold_roi: float
    roi_ci_low: float
    roi_ci_high: float
    max_drawdown: float
    drawdown_peak_fold: int | None
    drawdown_trough_fold: int | None
    drawdown_duration_folds: int
    drawdown_recovery_fold: int | None
    bootstrap_samples: int
    bootstrap_block_size: int
    seed: int


@dataclass(frozen=True)
class WalkForwardRobustness:
    source_kind: str
    block_size: int
    test_markets: int
    roi: float
    roi_ci_low: float
    roi_ci_high: float
    bootstrap_blocks_per_draw: int
    bootstrap_degenerate: bool
    bootstrap_samples: int
    seed: int


@dataclass(frozen=True)
class WalkForwardBenchmark:
    source_kind: str
    benchmark_cutoff: int
    test_markets: int
    adaptive_roi: float
    benchmark_roi: float
    roi_delta: float
    roi_delta_ci_low: float
    roi_delta_ci_high: float
    minimum_roi_improvement: float
    excess_over_hurdle: float
    excess_ci_low: float
    excess_ci_high: float
    bootstrap_hurdle_exceedance_rate: float
    hurdle_status: str
    bootstrap_samples: int
    bootstrap_block_size: int
    seed: int


@dataclass(frozen=True)
class WalkForwardSelectionStability:
    source_kind: str
    folds: int
    unique_cutoffs: int
    switches: int
    switch_opportunities: int
    switch_rate: float | None
    longest_run: int


@dataclass(frozen=True)
class WalkForwardTrainSizeSensitivity:
    source_kind: str
    train_size: int
    evaluation_start: int
    common_markets: int
    folds: int
    test_markets: int
    test_start_ts: int | None
    test_end_ts: int | None
    roi: float | None
    switch_rate: float | None
    mean_selection_margin: float | None


@dataclass(frozen=True)
class WalkForwardLooEstimate:
    source_kind: str
    omitted_fold: int
    loo_rho: float


@dataclass(frozen=True)
class WalkForwardRun:
    candidate_cutoffs: tuple[int, ...]
    train_size: int
    test_size: int
    evaluation_start: int
    coverage: list[WalkForwardCoverage]
    folds: list[WalkForwardFold]
    summaries: list[WalkForwardSummary]
    selection_stability: list[WalkForwardSelectionStability]
    robustness: list[WalkForwardRobustness]
    benchmarks: list[WalkForwardBenchmark]
    train_size_sensitivity: list[WalkForwardTrainSizeSensitivity]
    loo_estimates: list[WalkForwardLooEstimate]


def _latest_reference(db: sqlite3.Connection, target_ms: int, official: int) -> sqlite3.Row | None:
    return db.execute(
        """
        SELECT * FROM reference_ticks
        WHERE is_official=? AND ts_ms<=? AND ts_ms>=?
        ORDER BY ts_ms DESC LIMIT 1
        """,
        (official, target_ms, target_ms - MAX_REFERENCE_AGE_MS),
    ).fetchone()


def _opening_reference(db: sqlite3.Connection, start_ms: int, official: int) -> sqlite3.Row | None:
    return db.execute(
        """
        SELECT * FROM reference_ticks
        WHERE is_official=? AND ts_ms BETWEEN ? AND ?
        ORDER BY ABS(ts_ms-?) LIMIT 1
        """,
        (
            official,
            start_ms - OPENING_REFERENCE_LOOKBACK_MS,
            start_ms + OPENING_REFERENCE_LOOKAHEAD_MS,
            start_ms,
        ),
    ).fetchone()


def _timeline_coverage(
    timestamps: list[int],
) -> tuple[int | None, int | None, int, int, int, int, int, float | None]:
    """Measure five-minute slots using the dominant observed timestamp phase."""
    observed = sorted(set(timestamps))
    if not observed:
        return None, None, 0, 0, 0, 0, 0, None

    phase_counts: dict[int, int] = {}
    phase_first_seen: dict[int, int] = {}
    for index, timestamp in enumerate(observed):
        phase = timestamp % MARKET_INTERVAL_SECONDS
        phase_counts[phase] = phase_counts.get(phase, 0) + 1
        phase_first_seen.setdefault(phase, index)
    dominant_phase = max(
        phase_counts,
        key=lambda phase: (phase_counts[phase], -phase_first_seen[phase]),
    )
    on_grid = [
        timestamp
        for timestamp in observed
        if timestamp % MARKET_INTERVAL_SECONDS == dominant_phase
    ]
    timeline_start = on_grid[0]
    timeline_end = on_grid[-1]
    expected_slots = (
        (timeline_end - timeline_start) // MARKET_INTERVAL_SECONDS + 1
    )
    on_grid_slots = len(on_grid)
    missing_slots = expected_slots - on_grid_slots
    longest_missing_run_slots = max(
        (
            (current - previous) // MARKET_INTERVAL_SECONDS - 1
            for previous, current in pairwise(on_grid)
        ),
        default=0,
    )
    irregular_slots = len(observed) - on_grid_slots
    return (
        timeline_start,
        timeline_end,
        len(observed),
        expected_slots,
        missing_slots,
        longest_missing_run_slots,
        irregular_slots,
        on_grid_slots / expected_slots,
    )


def run_backtest_detailed(
    path: Path,
    cutoffs: list[int],
    stake: float,
    *,
    execution_latency_ms: int = 0,
    max_opening_offset_ms: int | None = None,
    max_reference_age_ms: int | None = None,
    side_override: str | None = None,
) -> BacktestRun:
    if execution_latency_ms < 0:
        raise ValueError("execution_latency_ms must be non-negative")
    if max_reference_age_ms is not None and max_reference_age_ms < 0:
        raise ValueError("max_reference_age_ms must be non-negative")
    if side_override not in {None, "Up", "Down"}:
        raise ValueError("side_override must be Up, Down, or None")
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    results: list[Result] = []
    counters: dict[tuple[str, int], dict[str, int]] = {}
    stake_utilization_sums: dict[tuple[str, int], float] = {}
    try:
        stored_market_rows = db.execute(
            "SELECT start_ts FROM markets ORDER BY start_ts"
        ).fetchall()
        database_markets = len(stored_market_rows)
        (
            timeline_start,
            timeline_end,
            observed_time_slots,
            expected_time_slots,
            missing_time_slots,
            longest_missing_run_slots,
            irregular_time_slots,
            timeline_coverage_rate,
        ) = _timeline_coverage([row["start_ts"] for row in stored_market_rows])
        markets = db.execute(
            "SELECT * FROM markets WHERE resolved_outcome IN ('Up','Down') ORDER BY start_ts"
        ).fetchall()
        for source in ("official", "proxy"):
            for cutoff in cutoffs:
                counters[(source, cutoff)] = {
                    "candidate_markets": len(markets),
                    "eligible": 0,
                    "missing_opening_reference": 0,
                    "excluded_opening_offset": 0,
                    "missing_cutoff_reference": 0,
                    "excluded_reference_age": 0,
                    "missing_book": 0,
                    "no_fill": 0,
                    "partial_fills": 0,
                }
                stake_utilization_sums[(source, cutoff)] = 0.0
        for market in markets:
            for official in (1, 0):
                source = "official" if official else "proxy"
                opening = _opening_reference(db, market["start_ts"] * 1000, official)
                if opening is None:
                    for cutoff in cutoffs:
                        counters[(source, cutoff)]["missing_opening_reference"] += 1
                    continue
                opening_offset_ms = opening["ts_ms"] - market["start_ts"] * 1000
                if (
                    max_opening_offset_ms is not None
                    and opening_offset_ms > max_opening_offset_ms
                ):
                    for cutoff in cutoffs:
                        counters[(source, cutoff)]["excluded_opening_offset"] += 1
                    continue
                for cutoff in cutoffs:
                    counter = counters[(source, cutoff)]
                    target_ms = (market["end_ts"] - cutoff) * 1000
                    current = _latest_reference(db, target_ms, official)
                    if current is None:
                        counter["missing_cutoff_reference"] += 1
                        continue
                    reference_age_ms = target_ms - current["ts_ms"]
                    if (
                        max_reference_age_ms is not None
                        and reference_age_ms > max_reference_age_ms
                    ):
                        counter["excluded_reference_age"] += 1
                        continue
                    signal_side = (
                        "Up" if current["value"] >= opening["value"] else "Down"
                    )
                    side = side_override or signal_side
                    execution_ms = target_ms + execution_latency_ms
                    book = db.execute(
                        """
                        SELECT * FROM book_ticks
                        WHERE event_slug=? AND outcome=? AND ts_ms>=? AND ts_ms<=?
                        ORDER BY ts_ms ASC LIMIT 1
                        """,
                        (
                            market["event_slug"],
                            side,
                            execution_ms,
                            execution_ms + MAX_EXECUTION_WAIT_MS,
                        ),
                    ).fetchone()
                    if book is None:
                        counter["missing_book"] += 1
                        continue
                    fill = simulate_buy(json.loads(book["asks_json"]), stake)
                    if fill.shares <= 0:
                        counter["no_fill"] += 1
                        continue
                    won = side == market["resolved_outcome"]
                    spent = fill.cost + fill.fee
                    pnl = (fill.shares if won else 0.0) - spent
                    results.append(
                        Result(
                            slug=market["event_slug"],
                            market_start_ts=market["start_ts"],
                            cutoff=cutoff,
                            source_kind=source,
                            side=side,
                            won=won,
                            shares=fill.shares,
                            spent=spent,
                            pnl=pnl,
                            average_price=fill.average_price,
                            slippage_bps=(
                                (fill.average_price / fill.best_price - 1) * 10_000
                            ),
                            fee_bps=fill.fee / fill.cost * 10_000,
                            fully_filled=fill.fully_filled,
                            execution_latency_ms=execution_latency_ms,
                            book_wait_ms=book["ts_ms"] - execution_ms,
                            reference_age_ms=reference_age_ms,
                            opening_reference_offset_ms=opening_offset_ms,
                        )
                    )
                    counter["eligible"] += 1
                    stake_utilization_sums[(source, cutoff)] += spent / stake
                    if not fill.fully_filled:
                        counter["partial_fills"] += 1
    finally:
        db.close()
    eligibility = []
    for source, cutoff in sorted(counters):
        counter = counters[(source, cutoff)]
        candidate_markets = counter["candidate_markets"]
        eligibility.append(
            Eligibility(
                source_kind=source,
                cutoff=cutoff,
                database_markets=database_markets,
                resolution_rate=(
                    candidate_markets / database_markets
                    if database_markets
                    else None
                ),
                eligible_rate=(
                    counter["eligible"] / candidate_markets
                    if candidate_markets
                    else None
                ),
                partial_fill_rate=(
                    counter["partial_fills"] / counter["eligible"]
                    if counter["eligible"]
                    else None
                ),
                mean_stake_utilization=(
                    stake_utilization_sums[(source, cutoff)] / counter["eligible"]
                    if counter["eligible"]
                    else None
                ),
                timeline_start_ts=timeline_start,
                timeline_end_ts=timeline_end,
                observed_time_slots=observed_time_slots,
                expected_time_slots=expected_time_slots,
                missing_time_slots=missing_time_slots,
                longest_missing_run_slots=longest_missing_run_slots,
                irregular_time_slots=irregular_time_slots,
                timeline_coverage_rate=timeline_coverage_rate,
                **counter,
            )
        )
    return BacktestRun(results=results, eligibility=eligibility)


def run_backtest(
    path: Path,
    cutoffs: list[int],
    stake: float,
    *,
    execution_latency_ms: int = 0,
    max_opening_offset_ms: int | None = None,
    max_reference_age_ms: int | None = None,
) -> list[Result]:
    """Compatibility wrapper returning only eligible paper-trading results."""
    return run_backtest_detailed(
        path,
        cutoffs,
        stake,
        execution_latency_ms=execution_latency_ms,
        max_opening_offset_ms=max_opening_offset_ms,
        max_reference_age_ms=max_reference_age_ms,
    ).results


def run_latency_sweep(
    path: Path,
    cutoffs: list[int],
    stake: float,
    latencies_ms: list[int],
    *,
    bootstrap_samples: int = 5_000,
    bootstrap_block_size: int = 1,
    seed: int = 1729,
    minimum_roi_degradation: float = 0.0,
    minimum_entry_cost_increase_bps: float = 0.0,
    minimum_stake_utilization_decline: float = 0.0,
    max_opening_offset_ms: int | None = None,
    max_reference_age_ms: int | None = None,
) -> list[LatencySweepRow]:
    """Compare latencies on the same eligible market slugs within each result group."""
    latencies = sorted(set(latencies_ms))
    if not latencies:
        raise ValueError("latencies_ms must not be empty")
    if any(latency < 0 for latency in latencies):
        raise ValueError("latencies_ms must be non-negative")
    if bootstrap_samples <= 0:
        raise ValueError("bootstrap_samples must be positive")
    if bootstrap_block_size <= 0:
        raise ValueError("bootstrap_block_size must be positive")
    if not math.isfinite(minimum_roi_degradation) or minimum_roi_degradation < 0:
        raise ValueError("minimum_roi_degradation must be finite and non-negative")
    if (
        not math.isfinite(minimum_entry_cost_increase_bps)
        or minimum_entry_cost_increase_bps < 0
    ):
        raise ValueError(
            "minimum_entry_cost_increase_bps must be finite and non-negative"
        )
    if (
        not math.isfinite(minimum_stake_utilization_decline)
        or not 0 <= minimum_stake_utilization_decline <= 1
    ):
        raise ValueError("minimum_stake_utilization_decline must be between 0 and 1")

    baseline_latency = latencies[0]
    runs = {
        latency: run_backtest_detailed(
            path,
            cutoffs,
            stake,
            execution_latency_ms=latency,
            max_opening_offset_ms=max_opening_offset_ms,
            max_reference_age_ms=max_reference_age_ms,
        ).results
        for latency in latencies
    }
    rows: list[LatencySweepRow] = []
    for source in ("official", "proxy"):
        for cutoff in sorted(set(cutoffs)):
            by_latency = {
                latency: {
                    result.slug: result
                    for result in results
                    if result.source_kind == source and result.cutoff == cutoff
                }
                for latency, results in runs.items()
            }
            common_slugs = set.intersection(
                *(set(results) for results in by_latency.values())
            )
            ordered_slugs = sorted(
                common_slugs,
                key=lambda slug: by_latency[baseline_latency][slug].market_start_ts,
            )
            baseline_results = [
                by_latency[baseline_latency][slug] for slug in ordered_slugs
            ]
            baseline_spent = sum(result.spent for result in baseline_results)
            baseline_pnl = sum(result.pnl for result in baseline_results)
            baseline_roi = baseline_pnl / baseline_spent if baseline_spent else None
            for latency in latencies:
                common_results = [by_latency[latency][slug] for slug in ordered_slugs]
                eligible_at_latency = len(by_latency[latency])
                spent = sum(result.spent for result in common_results)
                pnl = sum(result.pnl for result in common_results)
                roi = pnl / spent if spent else None
                if common_results:
                    stake_utilizations = [
                        result.spent / stake for result in common_results
                    ]
                    baseline_stake_utilizations = [
                        result.spent / stake for result in baseline_results
                    ]
                    mean_stake_utilization = (
                        sum(stake_utilizations) / len(common_results)
                    )
                    utilization_differences = [
                        current - baseline
                        for current, baseline in zip(
                            stake_utilizations,
                            baseline_stake_utilizations,
                            strict=True,
                        )
                    ]
                    stake_utilization_delta = (
                        sum(utilization_differences) / len(common_results)
                    )
                    (
                        stake_utilization_delta_ci_low,
                        stake_utilization_delta_ci_high,
                        _,
                    ) = _bootstrap_mean_with_decline_probability(
                        utilization_differences,
                        samples=bootstrap_samples,
                        confidence=0.95,
                        block_size=bootstrap_block_size,
                        seed=(
                            f"{seed}:{source}:{cutoff}:{latency}:"
                            "latency-stake-use-delta"
                        ),
                        threshold=minimum_stake_utilization_decline,
                    )
                    entry_cost = _entry_cost_per_share(common_results)
                    baseline_entry_cost = _entry_cost_per_share(baseline_results)
                    entry_cost_delta = (
                        (entry_cost / baseline_entry_cost - 1) * 10_000
                    )
                    (
                        entry_cost_delta_ci_low,
                        entry_cost_delta_ci_high,
                        _,
                    ) = _paired_bootstrap_entry_cost_delta(
                        common_results,
                        baseline_results,
                        samples=bootstrap_samples,
                        block_size=bootstrap_block_size,
                        seed=(
                            f"{seed}:{source}:{cutoff}:{latency}:"
                            "latency-entry-cost-delta"
                        ),
                        threshold=minimum_entry_cost_increase_bps,
                    )
                else:
                    mean_stake_utilization = None
                    stake_utilization_delta = None
                    stake_utilization_delta_ci_low = None
                    stake_utilization_delta_ci_high = None
                    stake_utilization_decline_probability = None
                    entry_cost = entry_cost_delta = None
                    entry_cost_delta_ci_low = entry_cost_delta_ci_high = None
                    entry_cost_increase_probability = None
                    joint_harm_probability = None
                if roi is None or baseline_roi is None:
                    roi_delta = ci_low = ci_high = None
                    stake_utilization_decline_probability = None
                    entry_cost_increase_probability = None
                    degradation_probability = None
                    joint_harm_probability = None
                else:
                    roi_delta = roi - baseline_roi
                    ci_low, ci_high, _ = _paired_bootstrap_roi_delta(
                        common_results,
                        baseline_results,
                        samples=bootstrap_samples,
                        block_size=bootstrap_block_size,
                        seed=f"{seed}:{source}:{cutoff}:{latency}:latency-delta",
                    )
                    (
                        stake_utilization_decline_probability,
                        entry_cost_increase_probability,
                        degradation_probability,
                        joint_harm_probability,
                    ) = _paired_bootstrap_latency_harm_probabilities(
                        common_results,
                        baseline_results,
                        stake=stake,
                        samples=bootstrap_samples,
                        block_size=bootstrap_block_size,
                        seed=(
                            f"{seed}:{source}:{cutoff}:{latency}:"
                            "latency-harm-support"
                        ),
                        minimum_stake_utilization_decline=(
                            minimum_stake_utilization_decline
                        ),
                        minimum_entry_cost_increase_bps=(
                            minimum_entry_cost_increase_bps
                        ),
                        minimum_roi_degradation=minimum_roi_degradation,
                    )
                rows.append(
                    LatencySweepRow(
                        source_kind=source,
                        cutoff=cutoff,
                        latency_ms=latency,
                        eligible_at_latency=eligible_at_latency,
                        common_markets=len(common_slugs),
                        common_retention_rate=(
                            len(common_slugs) / eligible_at_latency
                            if eligible_at_latency
                            else None
                        ),
                        mean_stake_utilization=mean_stake_utilization,
                        stake_utilization_delta=stake_utilization_delta,
                        stake_utilization_delta_ci_low=(
                            stake_utilization_delta_ci_low
                        ),
                        stake_utilization_delta_ci_high=(
                            stake_utilization_delta_ci_high
                        ),
                        minimum_stake_utilization_decline=(
                            minimum_stake_utilization_decline
                        ),
                        stake_utilization_decline_probability=(
                            stake_utilization_decline_probability
                        ),
                        entry_cost_per_share=entry_cost,
                        entry_cost_delta_bps=entry_cost_delta,
                        entry_cost_delta_ci_low=entry_cost_delta_ci_low,
                        entry_cost_delta_ci_high=entry_cost_delta_ci_high,
                        minimum_entry_cost_increase_bps=(
                            minimum_entry_cost_increase_bps
                        ),
                        entry_cost_increase_probability=(
                            entry_cost_increase_probability
                        ),
                        spent=spent,
                        pnl=pnl,
                        roi=roi,
                        baseline_latency_ms=baseline_latency,
                        roi_delta=roi_delta,
                        roi_delta_ci_low=ci_low,
                        roi_delta_ci_high=ci_high,
                        minimum_roi_degradation=minimum_roi_degradation,
                        degradation_probability=degradation_probability,
                        joint_harm_probability=joint_harm_probability,
                        bootstrap_samples=bootstrap_samples,
                        bootstrap_block_size=bootstrap_block_size,
                        seed=seed,
                    )
                )
    return rows


def run_stake_sweep(
    path: Path,
    cutoffs: list[int],
    stakes: list[float],
    *,
    execution_latency_ms: int = 0,
    max_opening_offset_ms: int | None = None,
    max_reference_age_ms: int | None = None,
    bootstrap_samples: int = 5_000,
    bootstrap_block_size: int = 1,
    seed: int = 1729,
    minimum_roi_degradation: float = 0.0,
    minimum_all_in_cost_increase_bps: float = 0.0,
    minimum_stake_utilization_decline: float = 0.0,
) -> list[StakeSweepRow]:
    """Compare paper stakes on common eligible market slugs."""
    unique_stakes = sorted(set(stakes))
    if not unique_stakes:
        raise ValueError("stakes must not be empty")
    if any(not math.isfinite(stake) or stake <= 0 for stake in unique_stakes):
        raise ValueError("stakes must be finite and positive")
    if bootstrap_samples <= 0:
        raise ValueError("bootstrap_samples must be positive")
    if bootstrap_block_size <= 0:
        raise ValueError("bootstrap_block_size must be positive")
    if not math.isfinite(minimum_roi_degradation) or minimum_roi_degradation < 0:
        raise ValueError("minimum_roi_degradation must be finite and non-negative")
    if (
        not math.isfinite(minimum_all_in_cost_increase_bps)
        or minimum_all_in_cost_increase_bps < 0
    ):
        raise ValueError(
            "minimum_all_in_cost_increase_bps must be finite and non-negative"
        )
    if (
        not math.isfinite(minimum_stake_utilization_decline)
        or not 0 <= minimum_stake_utilization_decline <= 1
    ):
        raise ValueError(
            "minimum_stake_utilization_decline must be finite and between 0 and 1"
        )

    runs = {
        stake: run_backtest_detailed(
            path,
            cutoffs,
            stake,
            execution_latency_ms=execution_latency_ms,
            max_opening_offset_ms=max_opening_offset_ms,
            max_reference_age_ms=max_reference_age_ms,
        ).results
        for stake in unique_stakes
    }
    rows: list[StakeSweepRow] = []
    baseline_stake = unique_stakes[0]
    for source in ("official", "proxy"):
        for cutoff in sorted(set(cutoffs)):
            by_stake = {
                stake: {
                    result.slug: result
                    for result in results
                    if result.source_kind == source and result.cutoff == cutoff
                }
                for stake, results in runs.items()
            }
            common_slugs = set.intersection(
                *(set(results) for results in by_stake.values())
            )
            ordered_slugs = sorted(
                common_slugs,
                key=lambda slug: by_stake[baseline_stake][slug].market_start_ts,
            )
            baseline_results = [
                by_stake[baseline_stake][slug] for slug in ordered_slugs
            ]
            baseline_spent = sum(result.spent for result in baseline_results)
            baseline_pnl = sum(result.pnl for result in baseline_results)
            baseline_roi = (
                baseline_pnl / baseline_spent if baseline_spent else None
            )
            for stake in unique_stakes:
                common_results = [by_stake[stake][slug] for slug in ordered_slugs]
                eligible_at_stake = len(by_stake[stake])
                common_markets = len(common_results)
                spent = sum(result.spent for result in common_results)
                pnl = sum(result.pnl for result in common_results)
                total_shares = sum(result.shares for result in common_results)
                total_cost = sum(
                    result.average_price * result.shares
                    for result in common_results
                )
                roi = pnl / spent if spent else None
                if common_results:
                    stake_utilizations = [
                        result.spent / stake for result in common_results
                    ]
                    baseline_stake_utilizations = [
                        result.spent / baseline_stake for result in baseline_results
                    ]
                    mean_stake_utilization = sum(stake_utilizations) / common_markets
                    utilization_differences = [
                        current - baseline
                        for current, baseline in zip(
                            stake_utilizations,
                            baseline_stake_utilizations,
                            strict=True,
                        )
                    ]
                    stake_utilization_delta = (
                        sum(utilization_differences) / common_markets
                    )
                    (
                        stake_utilization_delta_ci_low,
                        stake_utilization_delta_ci_high,
                        stake_utilization_decline_probability,
                    ) = _bootstrap_mean_with_decline_probability(
                        utilization_differences,
                        samples=bootstrap_samples,
                        confidence=0.95,
                        block_size=bootstrap_block_size,
                        seed=(
                            f"{seed}:{source}:{cutoff}:{stake}:stake-use-delta"
                        ),
                        threshold=minimum_stake_utilization_decline,
                    )
                    full_fill_rate = (
                        sum(result.fully_filled for result in common_results)
                        / common_markets
                    )
                    full_fill_ci_low, full_fill_ci_high = _bootstrap_mean(
                        [float(result.fully_filled) for result in common_results],
                        samples=bootstrap_samples,
                        confidence=0.95,
                        block_size=bootstrap_block_size,
                        seed=(
                            f"{seed}:{source}:{cutoff}:{stake}:stake-full-fill"
                        ),
                    )
                    all_in_cost = _all_in_cost_bps(common_results)
                    baseline_all_in_cost = _all_in_cost_bps(baseline_results)
                    all_in_cost_delta = all_in_cost - baseline_all_in_cost
                    (
                        all_in_delta_low,
                        all_in_delta_high,
                        all_in_increase_probability,
                    ) = _paired_bootstrap_all_in_cost_delta(
                        common_results,
                        baseline_results,
                        samples=bootstrap_samples,
                        block_size=bootstrap_block_size,
                        seed=(
                            f"{seed}:{source}:{cutoff}:{stake}:"
                            "stake-all-in-delta"
                        ),
                        threshold=minimum_all_in_cost_increase_bps,
                    )
                else:
                    mean_stake_utilization = None
                    stake_utilization_delta = None
                    stake_utilization_delta_ci_low = None
                    stake_utilization_delta_ci_high = None
                    stake_utilization_decline_probability = None
                    full_fill_rate = None
                    full_fill_ci_low = full_fill_ci_high = None
                    all_in_cost = all_in_cost_delta = None
                    all_in_delta_low = all_in_delta_high = None
                    all_in_increase_probability = None
                if roi is None or baseline_roi is None:
                    roi_delta = ci_low = ci_high = degradation_probability = None
                else:
                    roi_delta = roi - baseline_roi
                    ci_low, ci_high, _ = _paired_bootstrap_roi_delta(
                        common_results,
                        baseline_results,
                        samples=bootstrap_samples,
                        block_size=bootstrap_block_size,
                        seed=f"{seed}:{source}:{cutoff}:{stake}:stake-delta",
                    )
                    _, _, degradation_probability = _paired_bootstrap_roi_delta(
                        baseline_results,
                        common_results,
                        samples=bootstrap_samples,
                        block_size=bootstrap_block_size,
                        seed=f"{seed}:{source}:{cutoff}:{stake}:stake-degradation",
                        threshold=minimum_roi_degradation,
                    )
                rows.append(
                    StakeSweepRow(
                        source_kind=source,
                        cutoff=cutoff,
                        stake=stake,
                        eligible_at_stake=eligible_at_stake,
                        common_markets=common_markets,
                        common_retention_rate=(
                            common_markets / eligible_at_stake
                            if eligible_at_stake
                            else None
                        ),
                        full_fill_rate=full_fill_rate,
                        full_fill_rate_ci_low=full_fill_ci_low,
                        full_fill_rate_ci_high=full_fill_ci_high,
                        mean_stake_utilization=mean_stake_utilization,
                        stake_utilization_delta=stake_utilization_delta,
                        stake_utilization_delta_ci_low=(
                            stake_utilization_delta_ci_low
                        ),
                        stake_utilization_delta_ci_high=(
                            stake_utilization_delta_ci_high
                        ),
                        minimum_stake_utilization_decline=(
                            minimum_stake_utilization_decline
                        ),
                        stake_utilization_decline_probability=(
                            stake_utilization_decline_probability
                        ),
                        share_weighted_slippage_bps=(
                            sum(
                                result.slippage_bps * result.shares
                                for result in common_results
                            )
                            / total_shares
                            if total_shares
                            else None
                        ),
                        cost_weighted_fee_bps=(
                            sum(
                                result.fee_bps
                                * result.average_price
                                * result.shares
                                for result in common_results
                            )
                            / total_cost
                            if total_cost
                            else None
                        ),
                        all_in_cost_bps=all_in_cost,
                        all_in_cost_delta_bps=all_in_cost_delta,
                        all_in_cost_delta_ci_low=all_in_delta_low,
                        all_in_cost_delta_ci_high=all_in_delta_high,
                        minimum_all_in_cost_increase_bps=(
                            minimum_all_in_cost_increase_bps
                        ),
                        all_in_cost_increase_probability=(
                            all_in_increase_probability
                        ),
                        pnl=pnl,
                        roi=roi,
                        baseline_stake=baseline_stake,
                        roi_delta=roi_delta,
                        roi_delta_ci_low=ci_low,
                        roi_delta_ci_high=ci_high,
                        minimum_roi_degradation=minimum_roi_degradation,
                        degradation_probability=degradation_probability,
                        bootstrap_samples=bootstrap_samples,
                        bootstrap_block_size=bootstrap_block_size,
                        seed=seed,
                    )
                )
    return rows


def _average_ranks(values: list[float]) -> list[float]:
    ordered_indices = sorted(range(len(values)), key=values.__getitem__)
    ranks = [0.0] * len(values)
    start = 0
    while start < len(ordered_indices):
        end = start + 1
        value = values[ordered_indices[start]]
        while end < len(ordered_indices) and values[ordered_indices[end]] == value:
            end += 1
        average_rank = (start + 1 + end) / 2
        for index in ordered_indices[start:end]:
            ranks[index] = average_rank
        start = end
    return ranks


def _spearman_correlation(
    first: list[float], second: list[float]
) -> float | None:
    if len(first) != len(second):
        raise ValueError("Spearman inputs must have equal length")
    if len(first) < 2:
        return None
    first_ranks = _average_ranks(first)
    second_ranks = _average_ranks(second)
    first_mean = sum(first_ranks) / len(first_ranks)
    second_mean = sum(second_ranks) / len(second_ranks)
    numerator = sum(
        (first_rank - first_mean) * (second_rank - second_mean)
        for first_rank, second_rank in zip(first_ranks, second_ranks, strict=True)
    )
    first_sum_squares = sum((rank - first_mean) ** 2 for rank in first_ranks)
    second_sum_squares = sum((rank - second_mean) ** 2 for rank in second_ranks)
    if first_sum_squares == 0 or second_sum_squares == 0:
        return None
    correlation = numerator / math.sqrt(first_sum_squares * second_sum_squares)
    return max(-1.0, min(1.0, correlation))


def _leave_one_out_spearman(
    first: list[float], second: list[float]
) -> list[tuple[int, float]]:
    if len(first) != len(second):
        raise ValueError("Spearman inputs must have equal length")
    correlations: list[tuple[int, float]] = []
    for omitted in range(len(first)):
        correlation = _spearman_correlation(
            first[:omitted] + first[omitted + 1 :],
            second[:omitted] + second[omitted + 1 :],
        )
        if correlation is not None:
            correlations.append((omitted, correlation))
    return correlations


def _classify_loo_direction(
    minimum: float | None, maximum: float | None
) -> str:
    if minimum is None or maximum is None:
        return "indeterminate"
    if minimum > 0:
        return "stable_positive"
    if maximum < 0:
        return "stable_negative"
    return "sign_sensitive"


def run_walk_forward(
    results: list[Result],
    candidate_cutoffs: list[int],
    *,
    train_size: int,
    test_size: int,
    bootstrap_samples: int = 5_000,
    bootstrap_block_size: int = 1,
    bootstrap_block_sizes: list[int] | None = None,
    benchmark_cutoff: int | None = None,
    minimum_roi_improvement: float = 0.0,
    train_size_sensitivity: list[int] | None = None,
    evaluation_start: int | None = None,
    seed: int = 1729,
) -> WalkForwardRun:
    """Select the best cutoff on rolling history and evaluate non-overlapping future folds."""
    cutoffs = tuple(sorted(set(candidate_cutoffs)))
    if not cutoffs:
        raise ValueError("candidate_cutoffs must not be empty")
    if train_size <= 0 or test_size <= 0:
        raise ValueError("train_size and test_size must be positive")
    evaluation_start = train_size if evaluation_start is None else evaluation_start
    if evaluation_start < train_size:
        raise ValueError("evaluation_start must be at least train_size")
    if bootstrap_samples <= 0:
        raise ValueError("bootstrap_samples must be positive")
    if bootstrap_block_size <= 0:
        raise ValueError("bootstrap_block_size must be positive")
    if benchmark_cutoff is not None and not 1 <= benchmark_cutoff < 300:
        raise ValueError("benchmark_cutoff must be between 1 and 299")
    if not math.isfinite(minimum_roi_improvement) or minimum_roi_improvement < 0:
        raise ValueError("minimum_roi_improvement must be finite and non-negative")
    if minimum_roi_improvement > 0 and benchmark_cutoff is None:
        raise ValueError("minimum_roi_improvement requires benchmark_cutoff")
    if train_size_sensitivity is not None and (
        not train_size_sensitivity or any(size <= 0 for size in train_size_sensitivity)
    ):
        raise ValueError("train_size_sensitivity must contain positive integers")
    requested_block_sizes = (
        [bootstrap_block_size]
        if bootstrap_block_sizes is None
        else bootstrap_block_sizes
    )
    if not requested_block_sizes or any(size <= 0 for size in requested_block_sizes):
        raise ValueError("bootstrap_block_sizes must contain positive integers")
    robustness_block_sizes = tuple(
        sorted(set(requested_block_sizes) | {bootstrap_block_size})
    )

    coverage: list[WalkForwardCoverage] = []
    folds: list[WalkForwardFold] = []
    oos_results: dict[str, list[Result]] = {"official": [], "proxy": []}
    benchmark_results: dict[str, list[Result]] = {"official": [], "proxy": []}
    benchmark_support = {benchmark_cutoff} if benchmark_cutoff is not None else set()
    support_cutoffs = tuple(sorted(set(cutoffs) | benchmark_support))
    for source in ("official", "proxy"):
        by_cutoff = {
            cutoff: {
                result.slug: result
                for result in results
                if result.source_kind == source and result.cutoff == cutoff
            }
            for cutoff in support_cutoffs
        }
        slug_sets = [set(rows) for rows in by_cutoff.values()]
        any_cutoff_slugs = set.union(*slug_sets)
        common_slugs = set.intersection(*slug_sets)
        observed_timestamps = sorted(
            {
                row.market_start_ts
                for rows in by_cutoff.values()
                for row in rows.values()
            }
        )
        (
            timeline_start,
            timeline_end,
            observed_time_slots,
            expected_time_slots,
            missing_time_slots,
            longest_missing_run_slots,
            irregular_time_slots,
            timeline_coverage_rate,
        ) = _timeline_coverage(observed_timestamps)
        ordered_slugs = sorted(
            common_slugs,
            key=lambda slug: by_cutoff[cutoffs[0]][slug].market_start_ts,
        )
        coverage.append(
            WalkForwardCoverage(
                source_kind=source,
                required_cutoffs=len(support_cutoffs),
                any_cutoff_markets=len(any_cutoff_slugs),
                common_markets=len(ordered_slugs),
                excluded_incomplete=len(any_cutoff_slugs) - len(ordered_slugs),
                complete_case_rate=(
                    len(ordered_slugs) / len(any_cutoff_slugs)
                    if any_cutoff_slugs
                    else None
                ),
                timeline_start_ts=timeline_start,
                timeline_end_ts=timeline_end,
                observed_time_slots=observed_time_slots,
                expected_time_slots=expected_time_slots,
                missing_time_slots=missing_time_slots,
                longest_missing_run_slots=longest_missing_run_slots,
                irregular_time_slots=irregular_time_slots,
                timeline_coverage_rate=timeline_coverage_rate,
            )
        )

        cursor = evaluation_start
        fold_number = 1
        while cursor + test_size <= len(ordered_slugs):
            train_slugs = ordered_slugs[cursor - train_size : cursor]
            test_slugs = ordered_slugs[cursor : cursor + test_size]
            train_rois: dict[int, float] = {}
            for cutoff in cutoffs:
                train_rows = [by_cutoff[cutoff][slug] for slug in train_slugs]
                train_spent = sum(row.spent for row in train_rows)
                train_rois[cutoff] = sum(row.pnl for row in train_rows) / train_spent
            ranked_cutoffs = sorted(
                cutoffs,
                key=lambda cutoff: (train_rois[cutoff], -cutoff),
                reverse=True,
            )
            selected = ranked_cutoffs[0]
            runner_up = ranked_cutoffs[1] if len(ranked_cutoffs) > 1 else None
            test_rows = [by_cutoff[selected][slug] for slug in test_slugs]
            oos_results[source].extend(test_rows)
            test_spent = sum(row.spent for row in test_rows)
            test_pnl = sum(row.pnl for row in test_rows)
            if benchmark_cutoff is None:
                benchmark_spent = benchmark_pnl = benchmark_roi = None
            else:
                fixed_rows = [by_cutoff[benchmark_cutoff][slug] for slug in test_slugs]
                benchmark_results[source].extend(fixed_rows)
                benchmark_spent = sum(row.spent for row in fixed_rows)
                benchmark_pnl = sum(row.pnl for row in fixed_rows)
                benchmark_roi = benchmark_pnl / benchmark_spent
            folds.append(
                WalkForwardFold(
                    source_kind=source,
                    fold=fold_number,
                    selected_cutoff=selected,
                    train_markets=len(train_slugs),
                    test_markets=len(test_slugs),
                    train_start_ts=by_cutoff[selected][train_slugs[0]].market_start_ts,
                    train_end_ts=by_cutoff[selected][train_slugs[-1]].market_start_ts,
                    test_start_ts=by_cutoff[selected][test_slugs[0]].market_start_ts,
                    test_end_ts=by_cutoff[selected][test_slugs[-1]].market_start_ts,
                    train_roi=train_rois[selected],
                    runner_up_cutoff=runner_up,
                    runner_up_train_roi=(
                        train_rois[runner_up] if runner_up is not None else None
                    ),
                    selection_margin=(
                        train_rois[selected] - train_rois[runner_up]
                        if runner_up is not None
                        else None
                    ),
                    test_spent=test_spent,
                    test_pnl=test_pnl,
                    test_roi=test_pnl / test_spent,
                    benchmark_cutoff=benchmark_cutoff,
                    benchmark_test_spent=benchmark_spent,
                    benchmark_test_pnl=benchmark_pnl,
                    benchmark_test_roi=benchmark_roi,
                )
            )
            cursor += test_size
            fold_number += 1

    selection_stability: list[WalkForwardSelectionStability] = []
    for source in ("official", "proxy"):
        selections = [
            row.selected_cutoff
            for row in sorted(folds, key=lambda row: row.fold)
            if row.source_kind == source
        ]
        if not selections:
            continue
        switches = sum(
            current != previous
            for previous, current in pairwise(selections)
        )
        opportunities = len(selections) - 1
        longest_run = 1
        current_run = 1
        for previous, current in pairwise(selections):
            if current == previous:
                current_run += 1
                longest_run = max(longest_run, current_run)
            else:
                current_run = 1
        selection_stability.append(
            WalkForwardSelectionStability(
                source_kind=source,
                folds=len(selections),
                unique_cutoffs=len(set(selections)),
                switches=switches,
                switch_opportunities=opportunities,
                switch_rate=(switches / opportunities if opportunities else None),
                longest_run=longest_run,
            )
        )

    summaries: list[WalkForwardSummary] = []
    robustness: list[WalkForwardRobustness] = []
    loo_estimates: list[WalkForwardLooEstimate] = []
    for source, rows in oos_results.items():
        if not rows:
            continue
        source_folds = sorted(
            (row for row in folds if row.source_kind == source),
            key=lambda row: row.fold,
        )
        cumulative_pnl = 0.0
        peak_pnl = 0.0
        peak_fold = 0
        max_drawdown = 0.0
        drawdown_peak_fold: int | None = None
        drawdown_trough_fold: int | None = None
        drawdown_peak_pnl: float | None = None
        cumulative_path: list[tuple[int, float]] = []
        for fold in source_folds:
            cumulative_pnl += fold.test_pnl
            cumulative_path.append((fold.fold, cumulative_pnl))
            if cumulative_pnl > peak_pnl:
                peak_pnl = cumulative_pnl
                peak_fold = fold.fold
            drawdown = peak_pnl - cumulative_pnl
            if drawdown > max_drawdown:
                max_drawdown = drawdown
                drawdown_peak_fold = peak_fold
                drawdown_trough_fold = fold.fold
                drawdown_peak_pnl = peak_pnl
        drawdown_recovery_fold: int | None = None
        drawdown_duration_folds = 0
        if (
            drawdown_peak_fold is not None
            and drawdown_trough_fold is not None
            and drawdown_peak_pnl is not None
        ):
            drawdown_recovery_fold = next(
                (
                    fold_number
                    for fold_number, path_pnl in cumulative_path
                    if fold_number > drawdown_trough_fold
                    and path_pnl >= drawdown_peak_pnl
                ),
                None,
            )
            duration_end = (
                drawdown_recovery_fold
                if drawdown_recovery_fold is not None
                else source_folds[-1].fold
            )
            drawdown_duration_folds = duration_end - drawdown_peak_fold
        ordered_rows = sorted(rows, key=lambda row: row.market_start_ts)
        spent = sum(row.spent for row in ordered_rows)
        pnl = sum(row.pnl for row in ordered_rows)
        fold_rois = [row.test_roi for row in source_folds]
        margin_roi_pairs = [
            (row.fold, row.selection_margin, row.test_roi)
            for row in source_folds
            if row.selection_margin is not None
        ]
        margin_roi_spearman = _spearman_correlation(
            [margin for _, margin, _ in margin_roi_pairs],
            [roi for _, _, roi in margin_roi_pairs],
        )
        margin_roi_loo = [
            (margin_roi_pairs[omitted][0], correlation)
            for omitted, correlation in _leave_one_out_spearman(
                [margin for _, margin, _ in margin_roi_pairs],
                [roi for _, _, roi in margin_roi_pairs],
            )
        ]
        margin_roi_loo_min = (
            min(margin_roi_loo, key=lambda row: (row[1], row[0]))
            if margin_roi_loo
            else None
        )
        margin_roi_loo_max = (
            min(margin_roi_loo, key=lambda row: (-row[1], row[0]))
            if margin_roi_loo
            else None
        )
        margin_roi_loo_max_abs_shift = (
            min(
                (
                    (fold_number, abs(loo_rho - margin_roi_spearman))
                    for fold_number, loo_rho in margin_roi_loo
                ),
                key=lambda row: (-row[1], row[0]),
            )
            if margin_roi_spearman is not None and margin_roi_loo
            else None
        )
        loo_estimates.extend(
            WalkForwardLooEstimate(
                source_kind=source,
                omitted_fold=fold_number,
                loo_rho=loo_rho,
            )
            for fold_number, loo_rho in margin_roi_loo
        )
        positive_folds = sum(roi > 0 for roi in fold_rois)
        median_fold_roi = median(fold_rois)
        worst_fold = min(source_folds, key=lambda row: (row.test_roi, row.fold))
        source_robustness: list[WalkForwardRobustness] = []
        for block_size in robustness_block_sizes:
            ci_low, ci_high = _bootstrap_roi(
                ordered_rows,
                samples=bootstrap_samples,
                confidence=0.95,
                block_size=block_size,
                seed=f"{seed}:{source}:walk-forward-oos",
            )
            source_robustness.append(
                WalkForwardRobustness(
                    source_kind=source,
                    block_size=block_size,
                    test_markets=len(ordered_rows),
                    roi=pnl / spent,
                    roi_ci_low=ci_low,
                    roi_ci_high=ci_high,
                    bootstrap_blocks_per_draw=math.ceil(
                        len(ordered_rows) / block_size
                    ),
                    bootstrap_degenerate=block_size >= len(ordered_rows),
                    bootstrap_samples=bootstrap_samples,
                    seed=seed,
                )
            )
        robustness.extend(source_robustness)
        primary = next(
            row
            for row in source_robustness
            if row.block_size == bootstrap_block_size
        )
        summaries.append(
            WalkForwardSummary(
                source_kind=source,
                folds=len(source_folds),
                test_markets=len(ordered_rows),
                spent=spent,
                pnl=pnl,
                roi=pnl / spent,
                positive_folds=positive_folds,
                positive_fold_rate=positive_folds / len(source_folds),
                median_fold_roi=median_fold_roi,
                fold_roi_mad=median(
                    abs(roi - median_fold_roi) for roi in fold_rois
                ),
                selection_margin_roi_pairs=len(margin_roi_pairs),
                selection_margin_roi_spearman=margin_roi_spearman,
                selection_margin_roi_loo_valid=len(margin_roi_loo),
                selection_margin_roi_loo_min=(
                    margin_roi_loo_min[1] if margin_roi_loo_min is not None else None
                ),
                selection_margin_roi_loo_min_omitted_fold=(
                    margin_roi_loo_min[0] if margin_roi_loo_min is not None else None
                ),
                selection_margin_roi_loo_max=(
                    margin_roi_loo_max[1] if margin_roi_loo_max is not None else None
                ),
                selection_margin_roi_loo_max_omitted_fold=(
                    margin_roi_loo_max[0] if margin_roi_loo_max is not None else None
                ),
                selection_margin_roi_loo_max_abs_shift=(
                    margin_roi_loo_max_abs_shift[1]
                    if margin_roi_loo_max_abs_shift is not None
                    else None
                ),
                selection_margin_roi_loo_max_abs_shift_omitted_fold=(
                    margin_roi_loo_max_abs_shift[0]
                    if margin_roi_loo_max_abs_shift is not None
                    else None
                ),
                selection_margin_roi_loo_direction=_classify_loo_direction(
                    margin_roi_loo_min[1] if margin_roi_loo_min is not None else None,
                    margin_roi_loo_max[1] if margin_roi_loo_max is not None else None,
                ),
                worst_fold=worst_fold.fold,
                worst_fold_roi=worst_fold.test_roi,
                roi_ci_low=primary.roi_ci_low,
                roi_ci_high=primary.roi_ci_high,
                max_drawdown=max_drawdown,
                drawdown_peak_fold=drawdown_peak_fold,
                drawdown_trough_fold=drawdown_trough_fold,
                drawdown_duration_folds=drawdown_duration_folds,
                drawdown_recovery_fold=drawdown_recovery_fold,
                bootstrap_samples=bootstrap_samples,
                bootstrap_block_size=bootstrap_block_size,
                seed=seed,
            )
        )

    benchmarks: list[WalkForwardBenchmark] = []
    if benchmark_cutoff is not None:
        for source in ("official", "proxy"):
            adaptive_rows = sorted(
                oos_results[source], key=lambda row: row.market_start_ts
            )
            fixed_rows = sorted(
                benchmark_results[source], key=lambda row: row.market_start_ts
            )
            if not adaptive_rows:
                continue
            if [row.slug for row in adaptive_rows] != [row.slug for row in fixed_rows]:
                raise RuntimeError("adaptive and benchmark OOS markets are not aligned")
            adaptive_spent = sum(row.spent for row in adaptive_rows)
            fixed_spent = sum(row.spent for row in fixed_rows)
            adaptive_roi = sum(row.pnl for row in adaptive_rows) / adaptive_spent
            fixed_roi = sum(row.pnl for row in fixed_rows) / fixed_spent
            for block_size in robustness_block_sizes:
                ci_low, ci_high, hurdle_exceedance_rate = (
                    _paired_bootstrap_roi_delta(
                        adaptive_rows,
                        fixed_rows,
                        samples=bootstrap_samples,
                        block_size=block_size,
                        seed=(
                            f"{seed}:{source}:walk-forward-benchmark:"
                            f"{benchmark_cutoff}"
                        ),
                        threshold=minimum_roi_improvement,
                    )
                )
                roi_delta = adaptive_roi - fixed_roi
                excess = roi_delta - minimum_roi_improvement
                excess_ci_low = ci_low - minimum_roi_improvement
                excess_ci_high = ci_high - minimum_roi_improvement
                if excess_ci_low > 0:
                    hurdle_status = "above_hurdle"
                elif excess_ci_high < 0:
                    hurdle_status = "below_hurdle"
                else:
                    hurdle_status = "inconclusive"
                benchmarks.append(
                    WalkForwardBenchmark(
                        source_kind=source,
                        benchmark_cutoff=benchmark_cutoff,
                        test_markets=len(adaptive_rows),
                        adaptive_roi=adaptive_roi,
                        benchmark_roi=fixed_roi,
                        roi_delta=roi_delta,
                        roi_delta_ci_low=ci_low,
                        roi_delta_ci_high=ci_high,
                        minimum_roi_improvement=minimum_roi_improvement,
                        excess_over_hurdle=excess,
                        excess_ci_low=excess_ci_low,
                        excess_ci_high=excess_ci_high,
                        bootstrap_hurdle_exceedance_rate=hurdle_exceedance_rate,
                        hurdle_status=hurdle_status,
                        bootstrap_samples=bootstrap_samples,
                        bootstrap_block_size=block_size,
                        seed=seed,
                    )
                )

    run = WalkForwardRun(
        candidate_cutoffs=cutoffs,
        train_size=train_size,
        test_size=test_size,
        evaluation_start=evaluation_start,
        coverage=coverage,
        folds=folds,
        summaries=summaries,
        selection_stability=selection_stability,
        robustness=robustness,
        benchmarks=benchmarks,
        train_size_sensitivity=[],
        loo_estimates=loo_estimates,
    )
    if train_size_sensitivity is None:
        return run

    sensitivity_sizes = tuple(sorted(set(train_size_sensitivity) | {train_size}))
    common_evaluation_start = max(max(sensitivity_sizes), evaluation_start)
    sensitivity_rows: list[WalkForwardTrainSizeSensitivity] = []
    for sensitivity_train_size in sensitivity_sizes:
        if (
            sensitivity_train_size == train_size
            and evaluation_start == common_evaluation_start
        ):
            evaluated = run
        else:
            evaluated = run_walk_forward(
                results,
                list(cutoffs),
                train_size=sensitivity_train_size,
                test_size=test_size,
                bootstrap_samples=bootstrap_samples,
                bootstrap_block_size=bootstrap_block_size,
                bootstrap_block_sizes=list(robustness_block_sizes),
                benchmark_cutoff=benchmark_cutoff,
                minimum_roi_improvement=minimum_roi_improvement,
                evaluation_start=common_evaluation_start,
                seed=seed,
            )
        for coverage_row in evaluated.coverage:
            summary = next(
                (
                    row
                    for row in evaluated.summaries
                    if row.source_kind == coverage_row.source_kind
                ),
                None,
            )
            stability = next(
                (
                    row
                    for row in evaluated.selection_stability
                    if row.source_kind == coverage_row.source_kind
                ),
                None,
            )
            margins = [
                row.selection_margin
                for row in evaluated.folds
                if row.source_kind == coverage_row.source_kind
                and row.selection_margin is not None
            ]
            source_folds = [
                row
                for row in evaluated.folds
                if row.source_kind == coverage_row.source_kind
            ]
            sensitivity_rows.append(
                WalkForwardTrainSizeSensitivity(
                    source_kind=coverage_row.source_kind,
                    train_size=sensitivity_train_size,
                    evaluation_start=common_evaluation_start,
                    common_markets=coverage_row.common_markets,
                    folds=summary.folds if summary is not None else 0,
                    test_markets=summary.test_markets if summary is not None else 0,
                    test_start_ts=(
                        source_folds[0].test_start_ts if source_folds else None
                    ),
                    test_end_ts=(
                        source_folds[-1].test_end_ts if source_folds else None
                    ),
                    roi=summary.roi if summary is not None else None,
                    switch_rate=(
                        stability.switch_rate if stability is not None else None
                    ),
                    mean_selection_margin=(
                        sum(margins) / len(margins) if margins else None
                    ),
                )
            )
    return replace(run, train_size_sensitivity=sensitivity_rows)


def _percentile(values: list[float], probability: float) -> float:
    """Return a linearly interpolated percentile from a sorted, non-empty sample."""
    position = probability * (len(values) - 1)
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    weight = position - lower
    return values[lower] * (1 - weight) + values[upper] * weight


def _resample_indices(
    sample_size: int, block_size: int, rng: random.Random
) -> list[int]:
    """Circular moving-block indices, truncated to the original sample size."""
    indices: list[int] = []
    while len(indices) < sample_size:
        start = rng.randrange(sample_size)
        indices.extend((start + offset) % sample_size for offset in range(block_size))
    return indices[:sample_size]


def _bootstrap_roi(
    rows: list[Result], *, samples: int, confidence: float, block_size: int, seed: str
) -> tuple[float, float]:
    """Percentile bootstrap interval for aggregate ROI, resampling whole trades."""
    rng = random.Random(seed)
    rois: list[float] = []
    for _ in range(samples):
        draw = [rows[index] for index in _resample_indices(len(rows), block_size, rng)]
        spent = sum(row.spent for row in draw)
        rois.append(sum(row.pnl for row in draw) / spent)
    rois.sort()
    tail = (1 - confidence) / 2
    return _percentile(rois, tail), _percentile(rois, 1 - tail)


def _bootstrap_fee_roi_drag(
    rows: list[Result],
    *,
    samples: int,
    confidence: float,
    block_size: int,
    seed: str,
) -> tuple[float, float]:
    """Paired interval for the fee-free ROI minus actual ROI counterfactual."""
    rng = random.Random(seed)
    drags: list[float] = []
    for _ in range(samples):
        draw = [rows[index] for index in _resample_indices(len(rows), block_size, rng)]
        nominal_cost = sum(row.average_price * row.shares for row in draw)
        fees = sum(
            row.fee_bps / 10_000 * row.average_price * row.shares
            for row in draw
        )
        pnl = sum(row.pnl for row in draw)
        actual_spent = sum(row.spent for row in draw)
        drags.append((pnl + fees) / nominal_cost - pnl / actual_spent)
    drags.sort()
    tail = (1 - confidence) / 2
    return _percentile(drags, tail), _percentile(drags, 1 - tail)


def _all_in_cost_bps(rows: list[Result]) -> float:
    """Aggregate slippage and fees against contemporaneous best-ask notional."""
    nominal_cost = sum(row.average_price * row.shares for row in rows)
    fees = sum(
        row.fee_bps / 10_000 * row.average_price * row.shares for row in rows
    )
    best_ask_notional = sum(
        row.average_price / (1 + row.slippage_bps / 10_000) * row.shares
        for row in rows
    )
    return ((nominal_cost + fees) / best_ask_notional - 1) * 10_000


def _entry_cost_per_share(rows: list[Result]) -> float:
    """Aggregate actual spend per simulated contract share, including fees."""
    total_shares = sum(row.shares for row in rows)
    if total_shares <= 0:
        raise ValueError("entry cost requires positive simulated shares")
    return sum(row.spent for row in rows) / total_shares


def _bootstrap_all_in_cost_bps(
    rows: list[Result],
    *,
    samples: int,
    confidence: float,
    block_size: int,
    seed: str,
) -> tuple[float, float]:
    """Moving-block percentile interval for aggregate all-in execution cost."""
    rng = random.Random(seed)
    costs: list[float] = []
    for _ in range(samples):
        draw = [rows[index] for index in _resample_indices(len(rows), block_size, rng)]
        costs.append(_all_in_cost_bps(draw))
    costs.sort()
    tail = (1 - confidence) / 2
    return _percentile(costs, tail), _percentile(costs, 1 - tail)


def _bootstrap_mean(
    values: list[float],
    *,
    samples: int,
    confidence: float,
    block_size: int,
    seed: str,
) -> tuple[float, float]:
    """Moving-block percentile interval for a time-ordered arithmetic mean."""
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(samples):
        indices = _resample_indices(len(values), block_size, rng)
        means.append(sum(values[index] for index in indices) / len(indices))
    means.sort()
    tail = (1 - confidence) / 2
    return _percentile(means, tail), _percentile(means, 1 - tail)


def _bootstrap_mean_with_decline_probability(
    values: list[float],
    *,
    samples: int,
    confidence: float,
    block_size: int,
    seed: str,
    threshold: float,
) -> tuple[float, float, float]:
    """Mean interval and support that a paired delta declines past a hurdle."""
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(samples):
        indices = _resample_indices(len(values), block_size, rng)
        means.append(sum(values[index] for index in indices) / len(indices))
    decline_probability = sum(mean < -threshold for mean in means) / samples
    means.sort()
    tail = (1 - confidence) / 2
    return (
        _percentile(means, tail),
        _percentile(means, 1 - tail),
        decline_probability,
    )


def _binary_log_loss(probability: float, outcome: float) -> float:
    """Numerically stable binary log loss for an execution-implied probability."""
    clipped = min(max(probability, 1e-15), 1 - 1e-15)
    return -math.log(clipped) if outcome else -math.log1p(-clipped)


def _expected_calibration_error(
    rows: list[Result], *, bin_count: int = 10
) -> float:
    """Market-weighted ECE for fixed-width execution-probability bins."""
    gap_sums: dict[int, float] = {}
    for row in rows:
        bin_index = min(int(row.average_price * bin_count), bin_count - 1)
        gap_sums[bin_index] = gap_sums.get(bin_index, 0.0) + (
            float(row.won) - row.average_price
        )
    return sum(abs(gap_sum) for gap_sum in gap_sums.values()) / len(rows)


def _wilson_score_interval(successes: int, observations: int) -> tuple[float, float]:
    """Two-sided 95% Wilson score interval for a binomial proportion."""
    if observations <= 0 or not 0 <= successes <= observations:
        raise ValueError("Wilson interval requires valid positive binomial counts")
    z = 1.959963984540054
    proportion = successes / observations
    z_squared = z * z
    denominator = 1 + z_squared / observations
    center = (proportion + z_squared / (2 * observations)) / denominator
    half_width = (
        z
        * math.sqrt(
            proportion * (1 - proportion) / observations
            + z_squared / (4 * observations * observations)
        )
        / denominator
    )
    return max(0.0, center - half_width), min(1.0, center + half_width)


def _bootstrap_expected_calibration_error(
    rows: list[Result],
    *,
    samples: int,
    confidence: float,
    block_size: int,
    seed: str,
) -> tuple[float, float]:
    """Moving-block percentile interval for fixed ten-bin ECE."""
    rng = random.Random(seed)
    errors: list[float] = []
    for _ in range(samples):
        indices = _resample_indices(len(rows), block_size, rng)
        draw = [rows[index] for index in indices]
        errors.append(_expected_calibration_error(draw))
    errors.sort()
    tail = (1 - confidence) / 2
    return _percentile(errors, tail), _percentile(errors, 1 - tail)


def _paired_bootstrap_roi_delta(
    current: list[Result],
    baseline: list[Result],
    *,
    samples: int,
    block_size: int,
    seed: str,
    threshold: float = 0.0,
) -> tuple[float, float, float]:
    """Paired ROI interval and share of resamples strictly above a threshold."""
    if len(current) != len(baseline) or not current:
        raise ValueError("paired bootstrap requires equal non-empty samples")
    rng = random.Random(seed)
    deltas: list[float] = []
    for _ in range(samples):
        indices = _resample_indices(len(current), block_size, rng)
        current_spent = sum(current[index].spent for index in indices)
        baseline_spent = sum(baseline[index].spent for index in indices)
        current_roi = sum(current[index].pnl for index in indices) / current_spent
        baseline_roi = sum(baseline[index].pnl for index in indices) / baseline_spent
        deltas.append(current_roi - baseline_roi)
    exceedance_rate = sum(delta > threshold for delta in deltas) / samples
    deltas.sort()
    return (
        _percentile(deltas, 0.025),
        _percentile(deltas, 0.975),
        exceedance_rate,
    )


def _paired_bootstrap_all_in_cost_delta(
    current: list[Result],
    baseline: list[Result],
    *,
    samples: int,
    block_size: int,
    seed: str,
    threshold: float,
) -> tuple[float, float, float]:
    """Paired all-in-cost interval and share strictly above a bps hurdle."""
    if len(current) != len(baseline) or not current:
        raise ValueError("paired bootstrap requires equal non-empty samples")
    rng = random.Random(seed)
    deltas: list[float] = []
    for _ in range(samples):
        indices = _resample_indices(len(current), block_size, rng)
        current_draw = [current[index] for index in indices]
        baseline_draw = [baseline[index] for index in indices]
        deltas.append(
            _all_in_cost_bps(current_draw) - _all_in_cost_bps(baseline_draw)
        )
    exceedance_rate = sum(delta > threshold for delta in deltas) / samples
    deltas.sort()
    return (
        _percentile(deltas, 0.025),
        _percentile(deltas, 0.975),
        exceedance_rate,
    )


def _paired_bootstrap_entry_cost_delta(
    current: list[Result],
    baseline: list[Result],
    *,
    samples: int,
    block_size: int,
    seed: str,
    threshold: float,
) -> tuple[float, float, float]:
    """Paired entry-cost interval and share strictly above a bps hurdle."""
    if len(current) != len(baseline) or not current:
        raise ValueError("paired bootstrap requires equal non-empty samples")
    rng = random.Random(seed)
    deltas: list[float] = []
    for _ in range(samples):
        indices = _resample_indices(len(current), block_size, rng)
        current_draw = [current[index] for index in indices]
        baseline_draw = [baseline[index] for index in indices]
        deltas.append(
            (
                _entry_cost_per_share(current_draw)
                / _entry_cost_per_share(baseline_draw)
                - 1
            )
            * 10_000
        )
    exceedance_rate = sum(delta > threshold for delta in deltas) / samples
    deltas.sort()
    return (
        _percentile(deltas, 0.025),
        _percentile(deltas, 0.975),
        exceedance_rate,
    )


def _paired_bootstrap_latency_harm_probabilities(
    current: list[Result],
    baseline: list[Result],
    *,
    stake: float,
    samples: int,
    block_size: int,
    seed: str,
    minimum_stake_utilization_decline: float,
    minimum_entry_cost_increase_bps: float,
    minimum_roi_degradation: float,
) -> tuple[float, float, float, float]:
    """Marginal and joint practical-harm support from one paired draw stream."""
    if len(current) != len(baseline) or not current:
        raise ValueError("paired bootstrap requires equal non-empty samples")
    rng = random.Random(seed)
    utilization_exceedances = 0
    entry_cost_exceedances = 0
    roi_exceedances = 0
    joint_exceedances = 0
    for _ in range(samples):
        indices = _resample_indices(len(current), block_size, rng)
        current_draw = [current[index] for index in indices]
        baseline_draw = [baseline[index] for index in indices]
        utilization_delta = sum(
            (current[index].spent - baseline[index].spent) / stake
            for index in indices
        ) / len(indices)
        entry_cost_delta_bps = (
            _entry_cost_per_share(current_draw)
            / _entry_cost_per_share(baseline_draw)
            - 1
        ) * 10_000
        current_spent = sum(row.spent for row in current_draw)
        baseline_spent = sum(row.spent for row in baseline_draw)
        current_roi = sum(row.pnl for row in current_draw) / current_spent
        baseline_roi = sum(row.pnl for row in baseline_draw) / baseline_spent
        utilization_exceeded = (
            utilization_delta < -minimum_stake_utilization_decline
        )
        entry_cost_exceeded = (
            entry_cost_delta_bps > minimum_entry_cost_increase_bps
        )
        roi_exceeded = baseline_roi - current_roi > minimum_roi_degradation
        utilization_exceedances += utilization_exceeded
        entry_cost_exceedances += entry_cost_exceeded
        roi_exceedances += roi_exceeded
        if utilization_exceeded and entry_cost_exceeded and roi_exceeded:
            joint_exceedances += 1
    return (
        utilization_exceedances / samples,
        entry_cost_exceedances / samples,
        roi_exceedances / samples,
        joint_exceedances / samples,
    )


def _paired_bootstrap_best_fixed_delta(
    signal: list[Result],
    always_up: list[Result],
    always_down: list[Result],
    *,
    samples: int,
    block_size: int,
    seed: str,
    threshold: float,
) -> tuple[float, float, float]:
    """Interval and support for signal ROI above the better fixed rule per draw."""
    if not signal or len(signal) != len(always_up) or len(signal) != len(always_down):
        raise ValueError("joint bootstrap requires equal non-empty samples")
    rng = random.Random(seed)
    deltas: list[float] = []

    def roi(rows: list[Result], indices: list[int]) -> float:
        spent = sum(rows[index].spent for index in indices)
        return sum(rows[index].pnl for index in indices) / spent

    for _ in range(samples):
        indices = _resample_indices(len(signal), block_size, rng)
        signal_roi = roi(signal, indices)
        deltas.append(
            signal_roi
            - max(roi(always_up, indices), roi(always_down, indices))
        )
    exceedance_rate = sum(delta > threshold for delta in deltas) / samples
    deltas.sort()
    return (
        _percentile(deltas, 0.025),
        _percentile(deltas, 0.975),
        exceedance_rate,
    )


def summarize_results(
    results: list[Result],
    *,
    bootstrap_samples: int = 5_000,
    bootstrap_block_size: int = 1,
    confidence: float = 0.95,
    seed: int = 1729,
) -> list[Summary]:
    """Aggregate each source/cutoff group with a deterministic trade-level bootstrap."""
    if bootstrap_samples <= 0:
        raise ValueError("bootstrap_samples must be positive")
    if bootstrap_block_size <= 0:
        raise ValueError("bootstrap_block_size must be positive")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be between 0 and 1")

    summaries: list[Summary] = []
    keys = sorted({(row.source_kind, row.cutoff) for row in results})
    for source, cutoff in keys:
        rows = sorted(
            (
                row
                for row in results
                if row.source_kind == source and row.cutoff == cutoff
            ),
            key=lambda row: row.market_start_ts,
        )
        spent = sum(row.spent for row in rows)
        pnl = sum(row.pnl for row in rows)
        total_shares = sum(row.shares for row in rows)
        total_cost = sum(row.average_price * row.shares for row in rows)
        total_fees = sum(
            row.fee_bps / 10_000 * row.average_price * row.shares
            for row in rows
        )
        book_waits = sorted(row.book_wait_ms for row in rows)
        reference_ages = sorted(row.reference_age_ms for row in rows)
        opening_offsets = sorted(
            row.opening_reference_offset_ms for row in rows
        )
        low, high = _bootstrap_roi(
            rows,
            samples=bootstrap_samples,
            confidence=confidence,
            block_size=bootstrap_block_size,
            seed=f"{seed}:{source}:{cutoff}",
        )
        fee_drag_low, fee_drag_high = _bootstrap_fee_roi_drag(
            rows,
            samples=bootstrap_samples,
            confidence=confidence,
            block_size=bootstrap_block_size,
            seed=f"{seed}:fee-drag:{source}:{cutoff}",
        )
        all_in_low, all_in_high = _bootstrap_all_in_cost_bps(
            rows,
            samples=bootstrap_samples,
            confidence=confidence,
            block_size=bootstrap_block_size,
            seed=f"{seed}:all-in-cost:{source}:{cutoff}",
        )
        calibration_values = [float(row.won) - row.average_price for row in rows]
        brier_values = [
            (row.average_price - float(row.won)) ** 2 for row in rows
        ]
        log_loss_values = [
            _binary_log_loss(row.average_price, float(row.won)) for row in rows
        ]
        calibration_low, calibration_high = _bootstrap_mean(
            calibration_values,
            samples=bootstrap_samples,
            confidence=confidence,
            block_size=bootstrap_block_size,
            seed=f"{seed}:calibration:{source}:{cutoff}",
        )
        brier_low, brier_high = _bootstrap_mean(
            brier_values,
            samples=bootstrap_samples,
            confidence=confidence,
            block_size=bootstrap_block_size,
            seed=f"{seed}:brier:{source}:{cutoff}",
        )
        log_loss_low, log_loss_high = _bootstrap_mean(
            log_loss_values,
            samples=bootstrap_samples,
            confidence=confidence,
            block_size=bootstrap_block_size,
            seed=f"{seed}:log-loss:{source}:{cutoff}",
        )
        brier_score = sum(brier_values) / len(brier_values)
        log_loss = sum(log_loss_values) / len(log_loss_values)
        calibration_bins = summarize_calibration_bins(rows)
        expected_calibration_error = sum(
            bin_row.trades / len(rows) * abs(bin_row.calibration_gap)
            for bin_row in calibration_bins
        )
        maximum_calibration_error = max(
            abs(bin_row.calibration_gap) for bin_row in calibration_bins
        )
        ece_low, ece_high = _bootstrap_expected_calibration_error(
            rows,
            samples=bootstrap_samples,
            confidence=confidence,
            block_size=bootstrap_block_size,
            seed=f"{seed}:ece:{source}:{cutoff}",
        )
        summaries.append(
            Summary(
                source_kind=source,
                cutoff=cutoff,
                trades=len(rows),
                wins=sum(row.won for row in rows),
                spent=spent,
                pnl=pnl,
                roi=pnl / spent,
                share_weighted_hit_rate=(
                    sum(row.shares for row in rows if row.won) / total_shares
                ),
                break_even_hit_rate=spent / total_shares,
                mean_implied_probability=(
                    sum(row.average_price for row in rows) / len(rows)
                ),
                brier_score=brier_score,
                brier_ci_low=brier_low,
                brier_ci_high=brier_high,
                brier_skill_vs_50=1 - brier_score / 0.25,
                log_loss=log_loss,
                log_loss_ci_low=log_loss_low,
                log_loss_ci_high=log_loss_high,
                log_loss_skill_vs_50=1 - log_loss / math.log(2),
                expected_calibration_error=expected_calibration_error,
                expected_calibration_error_ci_low=ece_low,
                expected_calibration_error_ci_high=ece_high,
                maximum_calibration_error=maximum_calibration_error,
                calibration_gap=sum(calibration_values) / len(calibration_values),
                calibration_gap_ci_low=calibration_low,
                calibration_gap_ci_high=calibration_high,
                median_book_wait_ms=median(book_waits),
                p95_book_wait_ms=_percentile(book_waits, 0.95),
                median_reference_age_ms=median(reference_ages),
                p95_reference_age_ms=_percentile(reference_ages, 0.95),
                median_opening_reference_offset_ms=median(opening_offsets),
                post_start_opening_rate=(
                    sum(offset > 0 for offset in opening_offsets)
                    / len(opening_offsets)
                ),
                share_weighted_slippage_bps=(
                    sum(row.slippage_bps * row.shares for row in rows) / total_shares
                ),
                cost_weighted_fee_bps=(
                    sum(
                        row.fee_bps * row.average_price * row.shares
                        for row in rows
                    )
                    / total_cost
                ),
                all_in_cost_bps=_all_in_cost_bps(rows),
                all_in_cost_ci_low=all_in_low,
                all_in_cost_ci_high=all_in_high,
                fees_paid=total_fees,
                fee_free_roi=(pnl + total_fees) / total_cost,
                fee_roi_drag=(pnl + total_fees) / total_cost - pnl / spent,
                fee_roi_drag_ci_low=fee_drag_low,
                fee_roi_drag_ci_high=fee_drag_high,
                roi_ci_low=low,
                roi_ci_high=high,
            )
        )
    return summaries


def summarize_fee_stress(
    results: list[Result],
    *,
    fee_multipliers: tuple[float, ...] = (0.0, 0.5, 1.0, 2.0),
    bootstrap_samples: int = 5_000,
    bootstrap_block_size: int = 1,
    confidence: float = 0.95,
    seed: int = 1729,
) -> list[FeeStress]:
    """Reprice observed fills under fixed fee multiples with block intervals."""
    if not fee_multipliers:
        raise ValueError("fee_multipliers must not be empty")
    if any(not math.isfinite(value) or value < 0 for value in fee_multipliers):
        raise ValueError("fee_multipliers must contain finite non-negative values")
    if bootstrap_samples <= 0:
        raise ValueError("bootstrap_samples must be positive")
    if bootstrap_block_size <= 0:
        raise ValueError("bootstrap_block_size must be positive")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be between 0 and 1")

    rows_out: list[FeeStress] = []
    keys = sorted({(row.source_kind, row.cutoff) for row in results})
    for source, cutoff in keys:
        rows = sorted(
            (
                row
                for row in results
                if row.source_kind == source and row.cutoff == cutoff
            ),
            key=lambda row: row.market_start_ts,
        )
        nominal_cost = sum(row.average_price * row.shares for row in rows)
        observed_fees = sum(
            row.fee_bps / 10_000 * row.average_price * row.shares
            for row in rows
        )
        gross_pnl = sum(row.pnl for row in rows) + observed_fees
        for multiplier in sorted(set(fee_multipliers)):
            stressed_fees = multiplier * observed_fees
            spent = nominal_cost + stressed_fees
            pnl = gross_pnl - stressed_fees
            rng = random.Random(f"{seed}:fee-stress:{source}:{cutoff}")
            bootstrap_rois: list[float] = []
            for _ in range(bootstrap_samples):
                draw = [
                    rows[index]
                    for index in _resample_indices(
                        len(rows), bootstrap_block_size, rng
                    )
                ]
                draw_cost = sum(row.average_price * row.shares for row in draw)
                draw_observed_fees = sum(
                    row.fee_bps / 10_000 * row.average_price * row.shares
                    for row in draw
                )
                draw_fees = multiplier * draw_observed_fees
                draw_pnl = sum(row.pnl for row in draw) + (
                    1 - multiplier
                ) * draw_observed_fees
                bootstrap_rois.append(draw_pnl / (draw_cost + draw_fees))
            bootstrap_rois.sort()
            tail = (1 - confidence) / 2
            rows_out.append(
                FeeStress(
                    source_kind=source,
                    cutoff=cutoff,
                    fee_multiplier=multiplier,
                    fees_paid=stressed_fees,
                    spent=spent,
                    pnl=pnl,
                    roi=pnl / spent,
                    roi_ci_low=_percentile(bootstrap_rois, tail),
                    roi_ci_high=_percentile(bootstrap_rois, 1 - tail),
                )
            )
    return rows_out


def summarize_calibration_bins(
    results: list[Result], *, bin_count: int = 10
) -> list[CalibrationBin]:
    """Aggregate observed execution probabilities into fixed-width reliability bins."""
    if bin_count <= 0:
        raise ValueError("bin_count must be positive")
    grouped: dict[tuple[str, int, int], list[Result]] = {}
    for row in results:
        if not 0 <= row.average_price <= 1:
            raise ValueError("average_price must be between zero and one")
        bin_index = min(int(row.average_price * bin_count), bin_count - 1)
        grouped.setdefault((row.source_kind, row.cutoff, bin_index), []).append(row)

    summaries: list[CalibrationBin] = []
    for (source_kind, cutoff, bin_index), rows in sorted(grouped.items()):
        mean_probability = sum(row.average_price for row in rows) / len(rows)
        wins = sum(row.won for row in rows)
        hit_rate = wins / len(rows)
        hit_rate_ci_low, hit_rate_ci_high = _wilson_score_interval(wins, len(rows))
        total_shares = sum(row.shares for row in rows)
        total_cost = sum(row.average_price * row.shares for row in rows)
        summaries.append(
            CalibrationBin(
                source_kind=source_kind,
                cutoff=cutoff,
                bin_index=bin_index,
                bin_count=bin_count,
                lower_probability=bin_index / bin_count,
                upper_probability=(bin_index + 1) / bin_count,
                trades=len(rows),
                mean_implied_probability=mean_probability,
                realized_hit_rate=hit_rate,
                realized_hit_rate_ci_low=hit_rate_ci_low,
                realized_hit_rate_ci_high=hit_rate_ci_high,
                calibration_gap=hit_rate - mean_probability,
                brier_score=sum(
                    (row.average_price - float(row.won)) ** 2 for row in rows
                )
                / len(rows),
                share_weighted_slippage_bps=(
                    sum(row.slippage_bps * row.shares for row in rows)
                    / total_shares
                ),
                cost_weighted_fee_bps=(
                    sum(
                        row.fee_bps * row.average_price * row.shares
                        for row in rows
                    )
                    / total_cost
                ),
                all_in_cost_bps=_all_in_cost_bps(rows),
            )
        )
    return summaries


def summarize_directional_calibration(
    results: list[Result],
    *,
    bootstrap_samples: int = 5_000,
    bootstrap_block_size: int = 1,
    confidence: float = 0.95,
    seed: int = 1729,
) -> list[DirectionalCalibration]:
    """Estimate execution-price calibration separately for chosen Up/Down sides."""
    if bootstrap_samples <= 0:
        raise ValueError("bootstrap_samples must be positive")
    if bootstrap_block_size <= 0:
        raise ValueError("bootstrap_block_size must be positive")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be between 0 and 1")
    summaries: list[DirectionalCalibration] = []
    keys = sorted({(row.source_kind, row.cutoff, row.side) for row in results})
    for source_kind, cutoff, side in keys:
        rows = sorted(
            (
                row
                for row in results
                if row.source_kind == source_kind
                and row.cutoff == cutoff
                and row.side == side
            ),
            key=lambda row: row.market_start_ts,
        )
        probabilities = [row.average_price for row in rows]
        outcomes = [float(row.won) for row in rows]
        gap_values = [outcome - probability for outcome, probability in zip(outcomes, probabilities)]
        gap_low, gap_high = _bootstrap_mean(
            gap_values,
            samples=bootstrap_samples,
            confidence=confidence,
            block_size=bootstrap_block_size,
            seed=f"{seed}:direction:{source_kind}:{cutoff}:{side}",
        )
        log_loss_values = [
            _binary_log_loss(probability, outcome)
            for probability, outcome in zip(probabilities, outcomes)
        ]
        log_loss_low, log_loss_high = _bootstrap_mean(
            log_loss_values,
            samples=bootstrap_samples,
            confidence=confidence,
            block_size=bootstrap_block_size,
            seed=f"{seed}:direction-log-loss:{source_kind}:{cutoff}:{side}",
        )
        log_loss = sum(log_loss_values) / len(log_loss_values)
        summaries.append(
            DirectionalCalibration(
                source_kind=source_kind,
                cutoff=cutoff,
                side=side,
                trades=len(rows),
                mean_implied_probability=sum(probabilities) / len(rows),
                realized_hit_rate=sum(outcomes) / len(rows),
                calibration_gap=sum(gap_values) / len(rows),
                calibration_gap_ci_low=gap_low,
                calibration_gap_ci_high=gap_high,
                brier_score=sum(
                    (probability - outcome) ** 2
                    for probability, outcome in zip(probabilities, outcomes)
                )
                / len(rows),
                log_loss=log_loss,
                log_loss_ci_low=log_loss_low,
                log_loss_ci_high=log_loss_high,
                log_loss_skill_vs_50=1 - log_loss / math.log(2),
            )
        )
    return summaries


def summarize_signal_benchmarks(
    results: list[Result],
    *,
    bootstrap_samples: int = 5_000,
    bootstrap_block_size: int = 1,
    confidence: float = 0.95,
    seed: int = 1729,
) -> list[SignalBenchmark]:
    """Compare signal accuracy with fixed Up and Down choices on paired markets."""
    if bootstrap_samples <= 0:
        raise ValueError("bootstrap_samples must be positive")
    if bootstrap_block_size <= 0:
        raise ValueError("bootstrap_block_size must be positive")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be between 0 and 1")
    summaries: list[SignalBenchmark] = []
    keys = sorted({(row.source_kind, row.cutoff) for row in results})
    for source_kind, cutoff in keys:
        rows = sorted(
            (
                row
                for row in results
                if row.source_kind == source_kind and row.cutoff == cutoff
            ),
            key=lambda row: row.market_start_ts,
        )
        if any(row.side not in {"Up", "Down"} for row in rows):
            raise ValueError("signal benchmark requires Up or Down sides")
        actual_up = [
            row.won if row.side == "Up" else not row.won for row in rows
        ]
        signal_hits = [float(row.won) for row in rows]
        delta_vs_up = [
            signal_hit - float(up)
            for signal_hit, up in zip(signal_hits, actual_up)
        ]
        delta_vs_down = [
            signal_hit - float(not up)
            for signal_hit, up in zip(signal_hits, actual_up)
        ]
        up_low, up_high = _bootstrap_mean(
            delta_vs_up,
            samples=bootstrap_samples,
            confidence=confidence,
            block_size=bootstrap_block_size,
            seed=f"{seed}:benchmark-up:{source_kind}:{cutoff}",
        )
        down_low, down_high = _bootstrap_mean(
            delta_vs_down,
            samples=bootstrap_samples,
            confidence=confidence,
            block_size=bootstrap_block_size,
            seed=f"{seed}:benchmark-down:{source_kind}:{cutoff}",
        )
        summaries.append(
            SignalBenchmark(
                source_kind=source_kind,
                cutoff=cutoff,
                trades=len(rows),
                signal_up_rate=sum(row.side == "Up" for row in rows) / len(rows),
                outcome_up_rate=sum(actual_up) / len(rows),
                signal_hit_rate=sum(signal_hits) / len(rows),
                delta_vs_always_up=sum(delta_vs_up) / len(rows),
                delta_vs_always_up_ci_low=up_low,
                delta_vs_always_up_ci_high=up_high,
                delta_vs_always_down=sum(delta_vs_down) / len(rows),
                delta_vs_always_down_ci_low=down_low,
                delta_vs_always_down_ci_high=down_high,
            )
        )
    return summaries


def run_direction_economic_benchmark(
    path: Path,
    cutoffs: list[int],
    stake: float,
    *,
    signal_results: list[Result] | None = None,
    execution_latency_ms: int = 0,
    max_opening_offset_ms: int | None = None,
    max_reference_age_ms: int | None = None,
    bootstrap_samples: int = 5_000,
    bootstrap_block_size: int = 1,
    seed: int = 1729,
    minimum_roi_improvement: float = 0.0,
) -> list[DirectionEconomicBenchmark]:
    """Compare signal PnL with fixed directions on their common executable markets."""
    if bootstrap_samples <= 0:
        raise ValueError("bootstrap_samples must be positive")
    if bootstrap_block_size <= 0:
        raise ValueError("bootstrap_block_size must be positive")
    if (
        not math.isfinite(minimum_roi_improvement)
        or minimum_roi_improvement < 0
    ):
        raise ValueError("minimum_roi_improvement must be finite and non-negative")
    signal_rows = signal_results
    if signal_rows is None:
        signal_rows = run_backtest_detailed(
            path,
            cutoffs,
            stake,
            execution_latency_ms=execution_latency_ms,
            max_opening_offset_ms=max_opening_offset_ms,
            max_reference_age_ms=max_reference_age_ms,
        ).results
    fixed_up = run_backtest_detailed(
        path,
        cutoffs,
        stake,
        execution_latency_ms=execution_latency_ms,
        max_opening_offset_ms=max_opening_offset_ms,
        max_reference_age_ms=max_reference_age_ms,
        side_override="Up",
    ).results
    fixed_down = run_backtest_detailed(
        path,
        cutoffs,
        stake,
        execution_latency_ms=execution_latency_ms,
        max_opening_offset_ms=max_opening_offset_ms,
        max_reference_age_ms=max_reference_age_ms,
        side_override="Down",
    ).results

    benchmarks: list[DirectionEconomicBenchmark] = []
    for source_kind in ("official", "proxy"):
        for cutoff in sorted(set(cutoffs), reverse=True):
            scenario_maps = []
            for rows in (signal_rows, fixed_up, fixed_down):
                scenario_maps.append(
                    {
                        row.slug: row
                        for row in rows
                        if row.source_kind == source_kind and row.cutoff == cutoff
                    }
                )
            signal_map, up_map, down_map = scenario_maps
            common_slugs = set(signal_map) & set(up_map) & set(down_map)
            ordered_slugs = sorted(
                common_slugs, key=lambda slug: signal_map[slug].market_start_ts
            )
            common_signal = [signal_map[slug] for slug in ordered_slugs]
            common_up = [up_map[slug] for slug in ordered_slugs]
            common_down = [down_map[slug] for slug in ordered_slugs]
            common_count = len(ordered_slugs)
            signal_values = list(signal_map.values())
            eligible_signal_up_rate = (
                sum(row.side == "Up" for row in signal_values) / len(signal_values)
                if signal_values
                else None
            )
            eligible_outcome_up_rate = (
                sum(
                    row.won if row.side == "Up" else not row.won
                    for row in signal_values
                )
                / len(signal_values)
                if signal_values
                else None
            )
            common_signal_up_rate = (
                sum(row.side == "Up" for row in common_signal) / common_count
                if common_count
                else None
            )
            common_outcome_up_rate = (
                sum(
                    row.won if row.side == "Up" else not row.won
                    for row in common_signal
                )
                / common_count
                if common_count
                else None
            )
            signal_roi = up_roi = down_roi = None
            up_delta = up_low = up_high = None
            down_delta = down_low = down_high = None
            up_support = down_support = None
            best_delta = best_low = best_high = best_support = None
            if common_count:
                signal_roi = sum(row.pnl for row in common_signal) / sum(
                    row.spent for row in common_signal
                )
                up_roi = sum(row.pnl for row in common_up) / sum(
                    row.spent for row in common_up
                )
                down_roi = sum(row.pnl for row in common_down) / sum(
                    row.spent for row in common_down
                )
                up_delta = signal_roi - up_roi
                down_delta = signal_roi - down_roi
                up_low, up_high, up_support = _paired_bootstrap_roi_delta(
                    common_signal,
                    common_up,
                    samples=bootstrap_samples,
                    block_size=bootstrap_block_size,
                    seed=f"{seed}:economic-up:{source_kind}:{cutoff}",
                    threshold=minimum_roi_improvement,
                )
                down_low, down_high, down_support = _paired_bootstrap_roi_delta(
                    common_signal,
                    common_down,
                    samples=bootstrap_samples,
                    block_size=bootstrap_block_size,
                    seed=f"{seed}:economic-down:{source_kind}:{cutoff}",
                    threshold=minimum_roi_improvement,
                )
                best_delta = signal_roi - max(up_roi, down_roi)
                best_low, best_high, best_support = (
                    _paired_bootstrap_best_fixed_delta(
                        common_signal,
                        common_up,
                        common_down,
                        samples=bootstrap_samples,
                        block_size=bootstrap_block_size,
                        seed=f"{seed}:economic-best:{source_kind}:{cutoff}",
                        threshold=minimum_roi_improvement,
                    )
                )
            benchmarks.append(
                DirectionEconomicBenchmark(
                    source_kind=source_kind,
                    cutoff=cutoff,
                    signal_eligible=len(signal_map),
                    always_up_eligible=len(up_map),
                    always_down_eligible=len(down_map),
                    common_markets=common_count,
                    signal_retention_rate=(
                        common_count / len(signal_map) if signal_map else None
                    ),
                    signal_eligible_up_choice_rate=eligible_signal_up_rate,
                    common_signal_up_choice_rate=common_signal_up_rate,
                    signal_up_choice_shift=(
                        common_signal_up_rate - eligible_signal_up_rate
                        if common_signal_up_rate is not None
                        and eligible_signal_up_rate is not None
                        else None
                    ),
                    signal_eligible_outcome_up_rate=eligible_outcome_up_rate,
                    common_outcome_up_rate=common_outcome_up_rate,
                    outcome_up_rate_shift=(
                        common_outcome_up_rate - eligible_outcome_up_rate
                        if common_outcome_up_rate is not None
                        and eligible_outcome_up_rate is not None
                        else None
                    ),
                    signal_roi=signal_roi,
                    always_up_roi=up_roi,
                    always_down_roi=down_roi,
                    roi_delta_vs_up=up_delta,
                    roi_delta_vs_up_ci_low=up_low,
                    roi_delta_vs_up_ci_high=up_high,
                    roi_delta_vs_down=down_delta,
                    roi_delta_vs_down_ci_low=down_low,
                    roi_delta_vs_down_ci_high=down_high,
                    minimum_roi_improvement=minimum_roi_improvement,
                    up_hurdle_exceedance_rate=up_support,
                    down_hurdle_exceedance_rate=down_support,
                    roi_delta_vs_best_fixed=best_delta,
                    roi_delta_vs_best_fixed_ci_low=best_low,
                    roi_delta_vs_best_fixed_ci_high=best_high,
                    both_hurdle_exceedance_rate=best_support,
                    bootstrap_samples=bootstrap_samples,
                    bootstrap_block_size=bootstrap_block_size,
                    seed=seed,
                )
            )
    return benchmarks


def format_direction_economic_benchmark(
    rows: list[DirectionEconomicBenchmark],
) -> str:
    """Format the common-support fixed-direction execution benchmark."""
    def percentage(value: float | None) -> str:
        return "n/a" if value is None else f"{value:.1%}"

    def interval(low: float | None, high: float | None) -> str:
        if low is None or high is None:
            return "n/a"
        return f"[{low:.1%}, {high:.1%}]"

    lines = [
        (
            "economic_direction source cutoff signal_n up_n down_n common retained "
            "signal_roi up_roi down_roi delta_vs_up_95%_ci p_clear_up "
            "delta_vs_down_95%_ci p_clear_down delta_vs_best_95%_ci p_clear_both"
        )
    ]
    for row in rows:
        lines.append(
            f"economic_direction {row.source_kind:<8} {row.cutoff:>4}s "
            f"{row.signal_eligible:>8} {row.always_up_eligible:>4} "
            f"{row.always_down_eligible:>6} {row.common_markets:>6} "
            f"{percentage(row.signal_retention_rate):>8} "
            f"{percentage(row.signal_roi):>10} {percentage(row.always_up_roi):>7} "
            f"{percentage(row.always_down_roi):>9} "
            f"{percentage(row.roi_delta_vs_up):>7} "
            f"{interval(row.roi_delta_vs_up_ci_low, row.roi_delta_vs_up_ci_high):>16} "
            f"{percentage(row.up_hurdle_exceedance_rate):>10} "
            f"{percentage(row.roi_delta_vs_down):>7} "
            f"{interval(row.roi_delta_vs_down_ci_low, row.roi_delta_vs_down_ci_high):>16} "
            f"{percentage(row.down_hurdle_exceedance_rate):>12} "
            f"{percentage(row.roi_delta_vs_best_fixed):>7} "
            f"{interval(row.roi_delta_vs_best_fixed_ci_low, row.roi_delta_vs_best_fixed_ci_high):>16} "
            f"{percentage(row.both_hurdle_exceedance_rate):>12}"
        )
    lines.extend(
        [
            "",
            (
                "support_selection source cutoff signal_n common retained "
                "signal_up_all signal_up_common signal_up_shift outcome_up_all "
                "outcome_up_common outcome_up_shift"
            ),
        ]
    )
    for row in rows:
        lines.append(
            f"support_selection {row.source_kind:<8} {row.cutoff:>4}s "
            f"{row.signal_eligible:>8} {row.common_markets:>6} "
            f"{percentage(row.signal_retention_rate):>8} "
            f"{percentage(row.signal_eligible_up_choice_rate):>13} "
            f"{percentage(row.common_signal_up_choice_rate):>16} "
            f"{percentage(row.signal_up_choice_shift):>15} "
            f"{percentage(row.signal_eligible_outcome_up_rate):>14} "
            f"{percentage(row.common_outcome_up_rate):>17} "
            f"{percentage(row.outcome_up_rate_shift):>16}"
        )
    if any(row.common_markets < 20 for row in rows):
        lines.append(
            "Economic-direction warning: common samples below 20 markets are "
            "exploratory; zero common markets are reported as n/a, not imputed."
        )
    if any(
        0 < row.common_markets <= row.bootstrap_block_size for row in rows
    ):
        lines.append(
            "Degenerate bootstrap warning: block_size >= common markets for at "
            "least one row, so its interval cannot estimate sampling uncertainty."
        )
    if rows:
        first = rows[0]
        lines.append(
            "Paired ROI intervals: circular moving-block percentile bootstrap, 95%, "
            f"samples={first.bootstrap_samples}, block_size={first.bootstrap_block_size}, "
            f"seed={first.seed}."
        )
        lines.append(
            "Economic hurdle: p_clear is the share of paired bootstrap draws whose "
            "signal ROI improvement strictly exceeds the predeclared threshold, "
            f"hurdle_bps={first.minimum_roi_improvement * 10_000:.1f}."
        )
        lines.append(
            "Joint benchmark: delta_vs_best compares signal ROI with the larger of "
            "always-Up and always-Down ROI inside every shared bootstrap draw; "
            "p_clear_both therefore requires the hurdle to be cleared versus both."
        )
    lines.append(
        "Common support: signal, always-Up, and always-Down must all have an "
        "executable observed book for the same market; the two fixed directions are "
        "predeclared and reported together."
    )
    lines.append(
        "Support selection: *_all rates use every signal-executable market, *_common "
        "rates use triple common support, and shifts are common minus all; these are "
        "descriptive missingness diagnostics without confidence intervals."
    )
    lines.append(
        "Execution scope: observed asks, depth, slippage, and crypto taker fees are "
        "replayed as paper trades; no queue position, cancellation, hidden liquidity, "
        "market impact, or real order placement is modeled."
    )
    lines.append(
        "Interpretation: p_clear is a conditional bootstrap robustness diagnostic, "
        "not a p-value, posterior probability, or probability of future profitability."
    )
    return "\n".join(lines)


def format_report(
    results: list[Result],
    *,
    bootstrap_samples: int = 5_000,
    bootstrap_block_size: int = 1,
    seed: int = 1729,
) -> str:
    if not results:
        return "No eligible resolved markets yet. Collect more markets and refresh their outcomes."
    summaries = summarize_results(
        results,
        bootstrap_samples=bootstrap_samples,
        bootstrap_block_size=bootstrap_block_size,
        confidence=0.95,
        seed=seed,
    )
    lines = [
        (
            "source  cutoff  trades  win_rate  share_hit  break_even  "
            "wait_p50  wait_p95  ref_p50  ref_p95  open_p50  open_post  "
            "pnl_usdc      roi  slippage_bps  fee_bps  all_in_bps  "
            "all_in_95%_ci  fee_usdc  no_fee_roi  fee_drag       "
            "fee_drag_95%_ci       roi_95%_ci"
        )
    ]
    for row in summaries:
        lines.append(
            f"{row.source_kind:<8} {row.cutoff:>4}s  {row.trades:>6}  "
            f"{row.wins / row.trades:>8.1%}  "
            f"{row.share_weighted_hit_rate:>9.1%}  "
            f"{row.break_even_hit_rate:>10.1%}  "
            f"{row.median_book_wait_ms:>8.0f}  "
            f"{row.p95_book_wait_ms:>8.0f}  "
            f"{row.median_reference_age_ms:>7.0f}  "
            f"{row.p95_reference_age_ms:>7.0f}  "
            f"{row.median_opening_reference_offset_ms:>8.0f}  "
            f"{row.post_start_opening_rate:>9.1%}  "
            f"{row.pnl:>8.2f}  {row.roi:>7.1%}  "
            f"{row.share_weighted_slippage_bps:>12.1f}  "
            f"{row.cost_weighted_fee_bps:>7.1f}  "
            f"{row.all_in_cost_bps:>10.1f}  "
            f"[{row.all_in_cost_ci_low:>7.1f}, "
            f"{row.all_in_cost_ci_high:>7.1f}]  "
            f"{row.fees_paid:>8.2f}  {row.fee_free_roi:>10.1%}  "
            f"{row.fee_roi_drag:>8.1%}  "
            f"[{row.fee_roi_drag_ci_low:>7.1%}, "
            f"{row.fee_roi_drag_ci_high:>7.1%}]  "
            f"[{row.roi_ci_low:>7.1%}, {row.roi_ci_high:>7.1%}]"
        )
    fee_stress_rows = summarize_fee_stress(
        results,
        bootstrap_samples=bootstrap_samples,
        bootstrap_block_size=bootstrap_block_size,
        confidence=0.95,
        seed=seed,
    )
    lines.extend(
        [
            "",
            (
                "fee_stress source  cutoff  fee_multiple  fee_usdc  "
                "spent_usdc  pnl_usdc      roi       roi_95%_ci"
            ),
        ]
    )
    for row in fee_stress_rows:
        lines.append(
            f"fee_stress {row.source_kind:<8} {row.cutoff:>4}s  "
            f"{row.fee_multiplier:>10.1f}x  {row.fees_paid:>8.2f}  "
            f"{row.spent:>10.2f}  {row.pnl:>8.2f}  {row.roi:>7.1%}  "
            f"[{row.roi_ci_low:>7.1%}, {row.roi_ci_high:>7.1%}]"
        )
    lines.extend(
        [
            "",
            (
                "calibration source  cutoff  trades  mean_fill_p  realized_hit  "
                "gap_hit_minus_p  brier  brier_95%_ci  skill_vs_50  "
                "logloss  logloss_95%_ci  log_skill_50  ece_10bin  "
                "ece_95%_ci  mce_10bin  gap_95%_ci"
            ),
        ]
    )
    for row in summaries:
        lines.append(
            f"calibration {row.source_kind:<8} {row.cutoff:>4}s  "
            f"{row.trades:>6}  {row.mean_implied_probability:>11.1%}  "
            f"{row.wins / row.trades:>12.1%}  {row.calibration_gap:>15.1%}  "
            f"{row.brier_score:>5.3f}  "
            f"[{row.brier_ci_low:>5.3f}, {row.brier_ci_high:>5.3f}]  "
            f"{row.brier_skill_vs_50:>11.1%}  "
            f"{row.log_loss:>7.3f}  "
            f"[{row.log_loss_ci_low:>7.3f}, {row.log_loss_ci_high:>7.3f}]  "
            f"{row.log_loss_skill_vs_50:>12.1%}  "
            f"{row.expected_calibration_error:>9.1%}  "
            f"[{row.expected_calibration_error_ci_low:>7.1%}, "
            f"{row.expected_calibration_error_ci_high:>7.1%}]  "
            f"{row.maximum_calibration_error:>9.1%}  "
            f"[{row.calibration_gap_ci_low:>7.1%}, "
            f"{row.calibration_gap_ci_high:>7.1%}]"
        )
    directional_rows = summarize_directional_calibration(
        results,
        bootstrap_samples=bootstrap_samples,
        bootstrap_block_size=bootstrap_block_size,
        confidence=0.95,
        seed=seed,
    )
    lines.extend(
        [
            "",
            (
                "directional_calibration source  cutoff  side  trades  mean_fill_p  "
                "realized_hit  gap_hit_minus_p  brier  logloss  log_skill_50  "
                "logloss_95%_ci  gap_95%_ci"
            ),
        ]
    )
    for row in directional_rows:
        lines.append(
            f"directional_calibration {row.source_kind:<8} {row.cutoff:>4}s  "
            f"{row.side:>4}  {row.trades:>6}  "
            f"{row.mean_implied_probability:>11.1%}  "
            f"{row.realized_hit_rate:>12.1%}  {row.calibration_gap:>15.1%}  "
            f"{row.brier_score:>5.3f}  {row.log_loss:>7.3f}  "
            f"{row.log_loss_skill_vs_50:>12.1%}  "
            f"[{row.log_loss_ci_low:>7.3f}, {row.log_loss_ci_high:>7.3f}]  "
            f"[{row.calibration_gap_ci_low:>7.1%}, "
            f"{row.calibration_gap_ci_high:>7.1%}]"
        )
    if any(row.trades < 20 for row in directional_rows):
        lines.append(
            "Directional-calibration warning: side groups with fewer than 20 markets "
            "are exploratory and should not be compared as stable asymmetries."
        )
    benchmark_rows = summarize_signal_benchmarks(
        results,
        bootstrap_samples=bootstrap_samples,
        bootstrap_block_size=bootstrap_block_size,
        confidence=0.95,
        seed=seed,
    )
    lines.extend(
        [
            "",
            (
                "signal_benchmark source  cutoff  trades  signal_up  outcome_up  "
                "signal_hit  delta_vs_up_95%_ci  delta_vs_down_95%_ci"
            ),
        ]
    )
    for row in benchmark_rows:
        lines.append(
            f"signal_benchmark {row.source_kind:<8} {row.cutoff:>4}s  "
            f"{row.trades:>6}  {row.signal_up_rate:>9.1%}  "
            f"{row.outcome_up_rate:>10.1%}  {row.signal_hit_rate:>10.1%}  "
            f"{row.delta_vs_always_up:>7.1%} "
            f"[{row.delta_vs_always_up_ci_low:>7.1%}, "
            f"{row.delta_vs_always_up_ci_high:>7.1%}]  "
            f"{row.delta_vs_always_down:>7.1%} "
            f"[{row.delta_vs_always_down_ci_low:>7.1%}, "
            f"{row.delta_vs_always_down_ci_high:>7.1%}]"
        )
    if any(row.trades < 20 for row in benchmark_rows):
        lines.append(
            "Signal-benchmark warning: groups with fewer than 20 paired markets are "
            "exploratory; both fixed directions must be reported together."
        )
    calibration_bins = summarize_calibration_bins(results)
    lines.extend(
        [
            "",
            (
                "reliability_bins source  cutoff  probability_bin  trades  "
                "mean_fill_p  realized_hit  hit_95%_ci  gap_hit_minus_p  brier  "
                "slippage_bps  fee_bps  all_in_bps"
            ),
        ]
    )
    for row in calibration_bins:
        right_bracket = "]" if row.bin_index == row.bin_count - 1 else ")"
        probability_bin = (
            f"[{row.lower_probability:.2f},{row.upper_probability:.2f}"
            f"{right_bracket}"
        )
        lines.append(
            f"reliability_bins {row.source_kind:<8} {row.cutoff:>4}s  "
            f"{probability_bin:>15}  {row.trades:>6}  "
            f"{row.mean_implied_probability:>11.1%}  "
            f"{row.realized_hit_rate:>12.1%}  "
            f"[{row.realized_hit_rate_ci_low:>6.1%}, "
            f"{row.realized_hit_rate_ci_high:>6.1%}]  "
            f"{row.calibration_gap:>15.1%}  "
            f"{row.brier_score:>5.3f}  "
            f"{row.share_weighted_slippage_bps:>12.1f}  "
            f"{row.cost_weighted_fee_bps:>7.1f}  "
            f"{row.all_in_cost_bps:>10.1f}"
        )
    if any(row.trades < 10 for row in calibration_bins):
        lines.append(
            "Reliability-bin warning: observed bins with fewer than 10 markets are "
            "descriptive only; empty bins are omitted rather than imputed."
        )
    if any(row.trades < 20 for row in summaries):
        lines.append(
            "Exploratory warning: groups with fewer than 20 trades are too small for "
            "a stability claim."
        )
    if any(0 < row.trades <= bootstrap_block_size for row in summaries):
        lines.append(
            "Degenerate bootstrap warning: block_size >= trades for at least one "
            "group, so each draw is only a circular rotation of the full sample and "
            "cannot estimate sampling uncertainty."
        )
    lines.append(
        f"ROI intervals: circular moving-block percentile bootstrap, 95%, "
        f"samples={bootstrap_samples}, block_size={bootstrap_block_size}, seed={seed}."
    )
    latency_values = sorted({row.execution_latency_ms for row in results})
    lines.append(
        "Execution model: first book at/after signal+latency, "
        f"latency_ms={latency_values}, max_wait_ms={MAX_EXECUTION_WAIT_MS}."
    )
    lines.append(
        "Slippage: share-weighted mean of 10,000 * (average fill price / best valid "
        "ask - 1); excludes taker fees."
    )
    lines.append(
        "Price-bin execution costs: reliability rows reuse the fixed probability bins; "
        "slippage is share-weighted and fee_bps is fill-cost-weighted within each bin."
    )
    lines.append(
        "Fee burden: fill-cost-weighted mean of 10,000 * taker fee / fill notional; "
        "reported separately from slippage."
    )
    lines.append(
        "Fee counterfactual: fee_usdc sums simulated taker fees; no_fee_roi removes "
        "those fees from both PnL and invested cost on the identical fills, and "
        "fee_drag is no_fee_roi minus realized ROI. It changes no execution or side."
    )
    lines.append(
        "Fee stress: fixed 0x, 0.5x, 1x, and 2x scenarios rescale only the observed "
        "fees on identical fills; 1x reproduces realized spent, PnL, and ROI. These "
        "scenarios use identical moving-block resamples for their 95% ROI intervals."
    )
    lines.append(
        "Hit-rate hurdle: share_hit weights realized outcomes by filled shares; "
        "break_even is total spend including fees divided by total shares."
    )
    lines.append(
        "Calibration: market-weighted mean execution price is treated as the chosen "
        "contract probability; gap is realized hit rate minus that price, Brier is "
        "mean squared probability error, skill_vs_50 is 1 - Brier / 0.25, and both "
        "intervals use the same circular moving-block bootstrap."
    )
    lines.append(
        "Log loss: market-weighted binary cross-entropy of the chosen contract's "
        "execution probability; log_skill_50 is 1 - logloss / ln(2), and its interval "
        "uses the same moving-block bootstrap. Probabilities are clipped to "
        "[1e-15, 1-1e-15] only for numerical safety."
    )
    lines.append(
        "Calibration error: ece_10bin is the market-count-weighted mean absolute "
        "bin gap with a circular moving-block percentile interval; mce_10bin is the "
        "largest observed absolute bin gap and remains descriptive."
    )
    lines.append(
        "Directional calibration: the same market-weighted fill-price gap and Brier "
        "diagnostics, plus log loss and its 50% skill score, are reported separately "
        "for the selected Up and Down contracts; gap and log-loss intervals use the "
        "same time-ordered moving-block bootstrap."
    )
    lines.append(
        "Signal benchmark: signal accuracy is paired market-by-market with fixed "
        "always-Up and always-Down accuracy on the identical eligible sample; delta "
        "intervals use the same time-ordered moving-block bootstrap and ignore PnL."
    )
    lines.append(
        "Reliability bins: ten fixed [0.0, 0.1), ..., [0.9, 1.0] execution-price "
        "intervals; only observed bins are printed and no bin-level confidence claim "
        "is made."
    )
    lines.append(
        "Book wait: milliseconds from the configured signal+latency target to the "
        "first observed book; reports trade-level median and interpolated p95."
    )
    lines.append(
        "Reference age: milliseconds from the cutoff target back to the latest "
        f"available TWAP; median/p95, capped at {MAX_REFERENCE_AGE_MS} ms."
    )
    lines.append(
        "Opening alignment: signed milliseconds from market start to the selected "
        "opening reference; open_post is the share observed after market start."
    )
    return "\n".join(lines)

def format_eligibility_report(rows: list[Eligibility]) -> str:
    """Show why resolved market/source/cutoff opportunities were excluded."""
    lines = [
        (
            "data_quality source  cutoff  stored  candidates  resolved_rate  eligible  "
            "eligible_rate  timeline  missing_slots  longest_gap  irregular_slots  "
            "missing_open  missing_cutoff  missing_book  no_fill  "
            "excluded_open  excluded_ref  partial_fills  partial_rate  mean_stake_use"
        )
    ]
    for row in rows:
        resolution_rate = (
            f"{row.resolution_rate:>13.1%}"
            if row.resolution_rate is not None
            else f"{'n/a':>13}"
        )
        eligible_rate = (
            f"{row.eligible_rate:>13.1%}"
            if row.eligible_rate is not None
            else f"{'n/a':>13}"
        )
        partial_fill_rate = (
            f"{row.partial_fill_rate:>12.1%}"
            if row.partial_fill_rate is not None
            else f"{'n/a':>12}"
        )
        mean_stake_utilization = (
            f"{row.mean_stake_utilization:>14.1%}"
            if row.mean_stake_utilization is not None
            else f"{'n/a':>14}"
        )
        timeline = (
            f"{row.expected_time_slots - row.missing_time_slots}/"
            f"{row.expected_time_slots}={row.timeline_coverage_rate:.1%}"
            if row.timeline_coverage_rate is not None
            else "n/a"
        )
        lines.append(
            f"data_quality {row.source_kind:<8} {row.cutoff:>4}s  "
            f"{row.database_markets:>6}  {row.candidate_markets:>10}  "
            f"{resolution_rate}  {row.eligible:>8}  "
            f"{eligible_rate}  "
            f"{timeline:>16}  {row.missing_time_slots:>13}  "
            f"{row.longest_missing_run_slots:>11}  "
            f"{row.irregular_time_slots:>15}  "
            f"{row.missing_opening_reference:>12}  "
            f"{row.missing_cutoff_reference:>14}  {row.missing_book:>12}  "
            f"{row.no_fill:>7}  {row.excluded_opening_offset:>13}  "
            f"{row.excluded_reference_age:>12}  "
            f"{row.partial_fills:>13}  {partial_fill_rate}  "
            f"{mean_stake_utilization}"
        )
    lines.append(
        "excluded_open counts markets whose selected opening reference exceeded "
        "the predeclared maximum offset; excluded_ref counts cutoff references "
        "older than the predeclared maximum age."
    )
    lines.append(
        "timeline measures unique stored market starts on the five-minute grid "
        "between the first and last stored market; missing slots expose collection "
        "outages that stored-market eligibility rates cannot detect; longest_gap is "
        "the largest consecutive run of missing five-minute slots."
    )
    return "\n".join(lines)


def format_latency_sweep(rows: list[LatencySweepRow]) -> str:
    """Format a paired common-support latency sensitivity table."""
    lines = [
        (
            "source  cutoff  latency  eligible  common  retained  common_pnl  "
            "common_roi  stake_use  use_delta  use_delta_95%_ci  p_use_down  entry_cost  "
            "entry_delta_bps  entry_delta_95%_ci  "
            "p_cost_up  delta_vs_base          delta_95%_ci  p_degrade  p_joint"
        )
    ]
    for row in rows:
        roi = f"{row.roi:>10.1%}" if row.roi is not None else f"{'n/a':>10}"
        delta = (
            f"{row.roi_delta:>13.1%}" if row.roi_delta is not None else f"{'n/a':>13}"
        )
        delta_ci = (
            f"[{row.roi_delta_ci_low:>7.1%}, {row.roi_delta_ci_high:>7.1%}]"
            if row.roi_delta_ci_low is not None and row.roi_delta_ci_high is not None
            else "[    n/a,     n/a]"
        )
        retention = (
            f"{row.common_retention_rate:>8.1%}"
            if row.common_retention_rate is not None
            else f"{'n/a':>8}"
        )
        stake_utilization = (
            f"{row.mean_stake_utilization:>9.1%}"
            if row.mean_stake_utilization is not None
            else f"{'n/a':>9}"
        )
        stake_utilization_delta = (
            f"{row.stake_utilization_delta:>9.1%}"
            if row.stake_utilization_delta is not None
            else f"{'n/a':>9}"
        )
        stake_utilization_delta_ci = (
            f"[{row.stake_utilization_delta_ci_low:>7.1%}, "
            f"{row.stake_utilization_delta_ci_high:>7.1%}]"
            if row.stake_utilization_delta_ci_low is not None
            and row.stake_utilization_delta_ci_high is not None
            else "[    n/a,     n/a]"
        )
        stake_utilization_decline_probability = (
            f"{row.stake_utilization_decline_probability:>10.1%}"
            if row.stake_utilization_decline_probability is not None
            else f"{'n/a':>10}"
        )
        degradation_probability = (
            f"{row.degradation_probability:>9.1%}"
            if row.degradation_probability is not None
            else f"{'n/a':>9}"
        )
        joint_harm_probability = (
            f"{row.joint_harm_probability:>7.1%}"
            if row.joint_harm_probability is not None
            else f"{'n/a':>7}"
        )
        entry_cost = (
            f"{row.entry_cost_per_share:>10.4f}"
            if row.entry_cost_per_share is not None
            else f"{'n/a':>10}"
        )
        entry_cost_delta = (
            f"{row.entry_cost_delta_bps:>15.1f}"
            if row.entry_cost_delta_bps is not None
            else f"{'n/a':>12}"
        )
        entry_cost_delta_ci = (
            f"[{row.entry_cost_delta_ci_low:>7.1f}, "
            f"{row.entry_cost_delta_ci_high:>7.1f}]"
            if row.entry_cost_delta_ci_low is not None
            and row.entry_cost_delta_ci_high is not None
            else "[    n/a,     n/a]"
        )
        entry_cost_increase_probability = (
            f"{row.entry_cost_increase_probability:>9.1%}"
            if row.entry_cost_increase_probability is not None
            else f"{'n/a':>9}"
        )
        lines.append(
            f"{row.source_kind:<8} {row.cutoff:>4}s  {row.latency_ms:>6}ms  "
            f"{row.eligible_at_latency:>8}  {row.common_markets:>6}  "
            f"{retention}  {row.pnl:>10.2f}  {roi}  {stake_utilization}  "
            f"{stake_utilization_delta}  {stake_utilization_delta_ci}  "
            f"{stake_utilization_decline_probability}  {entry_cost}  "
            f"{entry_cost_delta}  {entry_cost_delta_ci}  "
            f"{entry_cost_increase_probability}  {delta}  {delta_ci}  "
            f"{degradation_probability}  {joint_harm_probability}"
        )
    lines.append(
        "Common support: PnL/ROI use only market slugs eligible at every requested latency; "
        "eligible is scenario-specific and retained=common/eligible (n/a when eligible=0)."
    )
    lines.append(
        "Execution cost: entry_cost is actual simulated spend including fees divided "
        "by acquired shares on the same common markets; entry_delta_bps and its paired "
        "moving-block interval compare that unit cost with the minimum-latency baseline."
    )
    lines.append(
        "Execution depth: stake_use is mean actual spend divided by the fixed paper "
        "stake on common markets; use_delta and its paired moving-block interval compare "
        "the same markets with the minimum-latency baseline."
    )
    if any(0 < row.common_markets < 20 for row in rows):
        lines.append(
            "Exploratory warning: common-support groups with fewer than 20 markets are too "
            "small for a stable latency-effect claim."
        )
    if any(
        0 < row.common_markets <= row.bootstrap_block_size for row in rows
    ):
        lines.append(
            "Degenerate bootstrap warning: block_size >= common markets for at least "
            "one paired group, so each draw is only a circular rotation of the full "
            "sample and cannot estimate latency-effect uncertainty."
        )
    if rows:
        baselines = sorted({row.baseline_latency_ms for row in rows})
        samples = sorted({row.bootstrap_samples for row in rows})
        block_sizes = sorted({row.bootstrap_block_size for row in rows})
        seeds = sorted({row.seed for row in rows})
        degradation_bps = sorted(
            {row.minimum_roi_degradation * 10_000 for row in rows}
        )
        entry_cost_increase_bps = sorted(
            {row.minimum_entry_cost_increase_bps for row in rows}
        )
        stake_utilization_decline_pp = sorted(
            {row.minimum_stake_utilization_decline * 100 for row in rows}
        )
        lines.append(
            "Paired ROI/entry-cost/stake-use delta bootstrap: baseline_ms="
            f"{baselines}, samples={samples}, block_sizes={block_sizes}, seeds={seeds}; "
            f"entry_cost_increase_hurdle_bps={entry_cost_increase_bps}; "
            f"stake_utilization_decline_hurdle_pp={stake_utilization_decline_pp}; "
            f"degradation_hurdle_bps={degradation_bps}; ordered resampling unit=market "
            "slug. p_use_down, p_cost_up and p_degrade share one paired resample "
            "stream and are the shares of draws whose "
            "resamples whose stake-use decline, entry-cost increase and "
            "baseline-minus-current ROI respectively strictly exceed their predeclared "
            "hurdles; they are not p-values."
        )
        lines.append(
            "Joint practical harm: p_joint uses that same paired resample stream and "
            "is the share of draws in which all three predeclared hurdles are crossed "
            "simultaneously, so it cannot exceed any marginal support; it is not a "
            "posterior probability or a multiplicity correction."
        )
    return "\n".join(lines)


def format_stake_sweep(rows: list[StakeSweepRow]) -> str:
    """Format common-support paper-stake depth sensitivity."""
    lines = [
        (
            "source  cutoff  stake  eligible  common  retained  full_fill  "
            "full_fill_95%_ci  stake_use  use_delta  use_delta_95%_ci  "
            "p_use_down  slippage_bps  fee_bps  all_in_bps  all_in_delta  "
            "all_in_delta_95%_ci  p_cost_up  common_pnl  common_roi  delta_vs_base  "
            "delta_95%_ci  p_degrade"
        )
    ]
    for row in rows:
        retained = (
            f"{row.common_retention_rate:>8.1%}"
            if row.common_retention_rate is not None
            else f"{'n/a':>8}"
        )
        full_fill = (
            f"{row.full_fill_rate:>9.1%}"
            if row.full_fill_rate is not None
            else f"{'n/a':>9}"
        )
        full_fill_ci = (
            f"[{row.full_fill_rate_ci_low:>7.1%}, "
            f"{row.full_fill_rate_ci_high:>7.1%}]"
            if row.full_fill_rate_ci_low is not None
            and row.full_fill_rate_ci_high is not None
            else "[    n/a,     n/a]"
        )
        stake_use = (
            f"{row.mean_stake_utilization:>9.1%}"
            if row.mean_stake_utilization is not None
            else f"{'n/a':>9}"
        )
        stake_use_delta = (
            f"{row.stake_utilization_delta:>9.1%}"
            if row.stake_utilization_delta is not None
            else f"{'n/a':>9}"
        )
        stake_use_delta_ci = (
            f"[{row.stake_utilization_delta_ci_low:>7.1%}, "
            f"{row.stake_utilization_delta_ci_high:>7.1%}]"
            if row.stake_utilization_delta_ci_low is not None
            and row.stake_utilization_delta_ci_high is not None
            else "[    n/a,     n/a]"
        )
        utilization_decline_probability = (
            f"{row.stake_utilization_decline_probability:>10.1%}"
            if row.stake_utilization_decline_probability is not None
            else f"{'n/a':>10}"
        )
        slippage = (
            f"{row.share_weighted_slippage_bps:>12.1f}"
            if row.share_weighted_slippage_bps is not None
            else f"{'n/a':>12}"
        )
        fee = (
            f"{row.cost_weighted_fee_bps:>7.1f}"
            if row.cost_weighted_fee_bps is not None
            else f"{'n/a':>7}"
        )
        all_in = (
            f"{row.all_in_cost_bps:>10.1f}"
            if row.all_in_cost_bps is not None
            else f"{'n/a':>10}"
        )
        all_in_delta = (
            f"{row.all_in_cost_delta_bps:>12.1f}"
            if row.all_in_cost_delta_bps is not None
            else f"{'n/a':>12}"
        )
        all_in_delta_ci = (
            f"[{row.all_in_cost_delta_ci_low:>7.1f}, "
            f"{row.all_in_cost_delta_ci_high:>7.1f}]"
            if row.all_in_cost_delta_ci_low is not None
            and row.all_in_cost_delta_ci_high is not None
            else "[    n/a,     n/a]"
        )
        roi = f"{row.roi:>10.1%}" if row.roi is not None else f"{'n/a':>10}"
        delta = (
            f"{row.roi_delta:>13.1%}"
            if row.roi_delta is not None
            else f"{'n/a':>13}"
        )
        delta_ci = (
            f"[{row.roi_delta_ci_low:>7.1%}, {row.roi_delta_ci_high:>7.1%}]"
            if row.roi_delta_ci_low is not None
            and row.roi_delta_ci_high is not None
            else "[    n/a,     n/a]"
        )
        degradation_probability = (
            f"{row.degradation_probability:>9.1%}"
            if row.degradation_probability is not None
            else f"{'n/a':>9}"
        )
        cost_increase_probability = (
            f"{row.all_in_cost_increase_probability:>9.1%}"
            if row.all_in_cost_increase_probability is not None
            else f"{'n/a':>9}"
        )
        lines.append(
            f"{row.source_kind:<8} {row.cutoff:>4}s  {row.stake:>6.2f}  "
            f"{row.eligible_at_stake:>8}  {row.common_markets:>6}  {retained}  "
            f"{full_fill}  {full_fill_ci}  {stake_use}  {stake_use_delta}  "
            f"{stake_use_delta_ci}  {utilization_decline_probability}  "
            f"{slippage}  {fee}  {all_in}  "
            f"{all_in_delta}  {all_in_delta_ci}  {cost_increase_probability}  "
            f"{row.pnl:>10.2f}  {roi}  "
            f"{delta}  {delta_ci}  "
            f"{degradation_probability}"
        )
    lines.append(
        "Common support: every stake uses the same market slugs within each "
        "source/cutoff; retained=common/eligible."
    )
    lines.append(
        "Execution diagnostics: full_fill is the share exhausting the all-in stake "
        "with a moving-block 95% interval; "
        "stake_use includes fees and use_delta is its paired difference from the "
        "baseline stake with a moving-block 95% interval; slippage is share-weighted, "
        "and fee_bps is "
        "fill-cost-weighted; all_in_bps combines slippage and fees against best-ask "
        "notional on the same common markets. all_in_delta is the paired difference "
        "from the baseline stake with a moving-block 95% interval."
    )
    if any(0 < row.common_markets < 20 for row in rows):
        lines.append(
            "Exploratory warning: common-support groups with fewer than 20 markets "
            "are too small for a stable stake-sensitivity claim."
        )
    if any(
        0 < row.common_markets <= row.bootstrap_block_size for row in rows
    ):
        lines.append(
            "Degenerate bootstrap warning: block_size >= common markets for at "
            "least one paired group, so the interval cannot estimate sampling "
            "uncertainty."
        )
    if rows:
        baselines = sorted({row.baseline_stake for row in rows})
        samples = sorted({row.bootstrap_samples for row in rows})
        block_sizes = sorted({row.bootstrap_block_size for row in rows})
        seeds = sorted({row.seed for row in rows})
        degradation_bps = sorted(
            {row.minimum_roi_degradation * 10_000 for row in rows}
        )
        cost_increase_bps = sorted(
            {row.minimum_all_in_cost_increase_bps for row in rows}
        )
        utilization_decline_pp = sorted(
            {row.minimum_stake_utilization_decline * 100 for row in rows}
        )
        lines.append(
            f"Paired ROI/all-in/utilization delta bootstrap: baseline_stake={baselines}, "
            f"samples={samples}, block_sizes={block_sizes}, seeds={seeds}, "
            f"utilization_decline_hurdle_pp={utilization_decline_pp}, "
            f"degradation_hurdle_bps={degradation_bps}, "
            f"all_in_increase_hurdle_bps={cost_increase_bps}; "
            "ordered resampling unit=market slug. p_use_down is the share of "
            "paired resamples whose baseline-minus-current utilization strictly "
            "exceeds the predeclared percentage-point hurdle."
        )
    return "\n".join(lines)


def format_walk_forward(run: WalkForwardRun) -> str:
    """Format fold-level and aggregate out-of-sample walk-forward results."""
    coverage_parts = []
    for row in run.coverage:
        complete_case_rate = (
            "n/a"
            if row.complete_case_rate is None
            else f"{row.complete_case_rate:.1%}"
        )
        timeline_rate = (
            "n/a"
            if row.timeline_coverage_rate is None
            else f"{row.timeline_coverage_rate:.1%}"
        )
        coverage_parts.append(
            f"{row.source_kind}={row.common_markets}/{row.any_cutoff_markets} "
            f"complete ({complete_case_rate}), excluded={row.excluded_incomplete}, "
            f"required_cutoffs={row.required_cutoffs}, "
            f"timeline={row.expected_time_slots - row.missing_time_slots}/"
            f"{row.expected_time_slots} covered ({timeline_rate}), "
            f"missing_slots={row.missing_time_slots}, "
            f"longest_gap={row.longest_missing_run_slots}, "
            f"irregular_slots={row.irregular_time_slots}"
        )
    coverage = "; ".join(coverage_parts)
    if not run.folds:
        return (
            "No eligible walk-forward folds. "
            f"common-support markets: {coverage}; need at least "
            f"evaluation_start+test={run.evaluation_start + run.test_size}."
        )

    lines = [
        (
            "source  fold  cutoff  train_n  train_roi  runner_up  margin  test_n  "
            "test_pnl  test_roi  train_start  train_end  test_start  test_end"
        )
    ]
    for row in run.folds:
        runner_up = (
            "n/a" if row.runner_up_cutoff is None else f"{row.runner_up_cutoff}s"
        )
        selection_margin = (
            "n/a" if row.selection_margin is None else f"{row.selection_margin:.1%}"
        )
        lines.append(
            f"{row.source_kind:<8} {row.fold:>4}  {row.selected_cutoff:>4}s  "
            f"{row.train_markets:>7}  {row.train_roi:>9.1%}  {runner_up:>9}  "
            f"{selection_margin:>6}  {row.test_markets:>6}  "
            f"{row.test_pnl:>8.2f}  {row.test_roi:>8.1%}  "
            f"{row.train_start_ts:>11}  {row.train_end_ts:>9}  "
            f"{row.test_start_ts:>10}  {row.test_end_ts:>8}"
        )
    lines.append(
        "Selection margin note: selected minus runner-up training ROI; small or zero "
        "margins indicate a fragile in-sample choice, not OOS significance."
    )
    for summary in run.summaries:
        source_folds = [
            row for row in run.folds if row.source_kind == summary.source_kind
        ]
        selections = {
            cutoff: sum(row.selected_cutoff == cutoff for row in source_folds)
            for cutoff in run.candidate_cutoffs
        }
        selection_text = ", ".join(
            f"{cutoff}s:{count}" for cutoff, count in selections.items()
        )
        drawdown_path = (
            "n/a"
            if summary.drawdown_peak_fold is None
            else f"{summary.drawdown_peak_fold}->{summary.drawdown_trough_fold}"
        )
        drawdown_recovery = (
            "n/a"
            if summary.drawdown_peak_fold is None
            else (
                str(summary.drawdown_recovery_fold)
                if summary.drawdown_recovery_fold is not None
                else "unrecovered"
            )
        )
        margin_roi_spearman = (
            "n/a"
            if summary.selection_margin_roi_spearman is None
            else f"{summary.selection_margin_roi_spearman:.3f}"
        )
        margin_roi_loo_range = (
            "n/a"
            if summary.selection_margin_roi_loo_min is None
            or summary.selection_margin_roi_loo_max is None
            else (
                f"[{summary.selection_margin_roi_loo_min:.3f}, "
                f"{summary.selection_margin_roi_loo_max:.3f}]"
            )
        )
        margin_roi_loo_omitted_folds = (
            "n/a"
            if summary.selection_margin_roi_loo_min_omitted_fold is None
            or summary.selection_margin_roi_loo_max_omitted_fold is None
            else (
                f"min:F{summary.selection_margin_roi_loo_min_omitted_fold},"
                f"max:F{summary.selection_margin_roi_loo_max_omitted_fold}"
            )
        )
        margin_roi_loo_max_abs_shift = (
            "n/a"
            if summary.selection_margin_roi_loo_max_abs_shift is None
            or summary.selection_margin_roi_loo_max_abs_shift_omitted_fold is None
            else (
                f"{summary.selection_margin_roi_loo_max_abs_shift:.3f} "
                f"(omit=F{summary.selection_margin_roi_loo_max_abs_shift_omitted_fold})"
            )
        )
        lines.append(
            f"OOS summary {summary.source_kind}: folds={summary.folds}, "
            f"markets={summary.test_markets}, pnl={summary.pnl:.2f}, "
            f"roi={summary.roi:.1%}, roi_95%_ci="
            f"[{summary.roi_ci_low:.1%}, {summary.roi_ci_high:.1%}], "
            f"positive_folds={summary.positive_folds}/{summary.folds} "
            f"({summary.positive_fold_rate:.1%}), "
            f"median_fold_roi={summary.median_fold_roi:.1%}, "
            f"fold_roi_mad={summary.fold_roi_mad:.1%}, "
            f"selection_margin_oos_spearman={margin_roi_spearman} "
            f"(pairs={summary.selection_margin_roi_pairs}), "
            f"selection_margin_loo_range={margin_roi_loo_range} "
            f"(valid={summary.selection_margin_roi_loo_valid}/"
            f"{summary.selection_margin_roi_pairs}, "
            f"omitted_folds={margin_roi_loo_omitted_folds}, "
            f"direction={summary.selection_margin_roi_loo_direction}), "
            f"selection_margin_loo_max_abs_shift={margin_roi_loo_max_abs_shift}, "
            f"worst_fold={summary.worst_fold} "
            f"({summary.worst_fold_roi:.1%}), "
            f"max_drawdown={summary.max_drawdown:.2f} "
            f"(peak->trough={drawdown_path}, "
            f"duration={summary.drawdown_duration_folds} folds, "
            f"recovery={drawdown_recovery}), "
            f"selected_cutoffs={{{selection_text}}}."
        )
    lines.append(
        "Fold consistency note: positive-fold rate, median fold ROI, median absolute "
        "deviation (MAD), and the worst observed fold describe the non-overlapping OOS "
        "test folds. They are not a significance test or a forecast because folds share "
        "rolling training history and may remain time-dependent."
    )
    lines.append(
        "Selection-margin correlation note: Spearman rho uses average ranks for ties and "
        "is n/a with fewer than two pairs or a constant ranked series. It is descriptive, "
        "not a significance test or evidence that a wider training margin predicts OOS "
        "performance."
    )
    lines.append(
        "Selection-margin leave-one-fold-out note: each paired fold is omitted once and "
        "Spearman rho is recomputed on the remainder; invalid re-estimates have fewer than "
        "two pairs or a constant ranked series. The reported min/max range is an influence "
        "diagnostic; its omitted fold IDs identify the observations producing each extreme, "
        "with the earliest fold used for exact ties. It is not a confidence interval or an "
        "independent validation sample."
    )
    lines.append(
        "LOO maximum absolute shift note: the diagnostic is the largest absolute change "
        "between the full-fold Spearman rho and a valid leave-one-fold-out rho; the omitted "
        "fold identifies the most influential observation by this metric, with the earliest "
        "fold used for exact ties. It measures sensitivity, not statistical significance."
    )
    lines.append(
        "LOO direction labels: stable_positive means every valid re-estimate is strictly "
        "positive; stable_negative means every valid re-estimate is strictly negative; "
        "sign_sensitive means the range includes zero; indeterminate means no valid "
        "re-estimate. These labels do not measure significance or predictive strength."
    )
    fold_lookup = {(row.source_kind, row.fold): row for row in run.folds}
    loo_lookup: dict[str, list[WalkForwardLooEstimate]] = {}
    for estimate in run.loo_estimates:
        loo_lookup.setdefault(estimate.source_kind, []).append(estimate)
    for summary in run.summaries:
        influence_rows = (
            (
                "min",
                summary.selection_margin_roi_loo_min_omitted_fold,
                summary.selection_margin_roi_loo_min,
            ),
            (
                "max",
                summary.selection_margin_roi_loo_max_omitted_fold,
                summary.selection_margin_roi_loo_max,
            ),
        )
        valid_influence_rows = [
            (role, fold_number, loo_rho)
            for role, fold_number, loo_rho in influence_rows
            if fold_number is not None and loo_rho is not None
        ]
        source_loo = sorted(
            loo_lookup.get(summary.source_kind, []),
            key=lambda row: row.omitted_fold,
        )
        if source_loo:
            path_parts: list[str] = []
            for estimate in source_loo:
                roles = [
                    role
                    for role, fold_number, _ in valid_influence_rows
                    if fold_number == estimate.omitted_fold
                ]
                role_suffix = f" [{','.join(roles)}]" if roles else ""
                path_parts.append(
                    f"F{estimate.omitted_fold}={estimate.loo_rho:.3f}{role_suffix}"
                )
            lines.append(
                f"LOO path {summary.source_kind}: {', '.join(path_parts)}."
            )
        else:
            lines.append(
                f"LOO path {summary.source_kind}: n/a "
                "(no valid leave-one-fold-out re-estimates)."
            )
        if not valid_influence_rows:
            lines.append(
                f"LOO influence {summary.source_kind}: n/a "
                "(no valid leave-one-fold-out re-estimates)."
            )
            continue
        for role, fold_number, loo_rho in valid_influence_rows:
            fold = fold_lookup[(summary.source_kind, fold_number)]
            selection_margin = (
                "n/a"
                if fold.selection_margin is None
                else f"{fold.selection_margin:.1%}"
            )
            test_start = datetime.fromtimestamp(
                fold.test_start_ts, tz=UTC
            ).isoformat().replace("+00:00", "Z")
            test_end = datetime.fromtimestamp(
                fold.test_end_ts, tz=UTC
            ).isoformat().replace("+00:00", "Z")
            lines.append(
                f"LOO influence {summary.source_kind} {role}: "
                f"omitted_fold=F{fold_number}, loo_rho={loo_rho:.3f}, "
                f"selection_margin={selection_margin}, oos_roi={fold.test_roi:.1%}, "
                f"test_markets={fold.test_markets}, test_spent={fold.test_spent:.2f}, "
                f"test_window_utc={test_start} to {test_end}."
            )
    for stability in run.selection_stability:
        switch_rate = (
            "n/a"
            if stability.switch_rate is None
            else f"{stability.switch_rate:.1%}"
        )
        lines.append(
            f"Selection stability {stability.source_kind}: "
            f"unique_cutoffs={stability.unique_cutoffs}, "
            f"switches={stability.switches}/{stability.switch_opportunities}, "
            f"switch_rate={switch_rate}, longest_run={stability.longest_run} fold(s)."
        )
    if any(summary.test_markets < 20 for summary in run.summaries):
        lines.append(
            "Exploratory warning: OOS summaries with fewer than 20 markets are too small "
            "for a stability claim."
        )
    block_sizes = sorted({row.block_size for row in run.robustness})
    if len(block_sizes) > 1:
        lines.append(
            "OOS block-size robustness source  block_size  blocks/draw  markets      "
            "roi       roi_95%_ci"
        )
        for row in run.robustness:
            lines.append(
                f"OOS robustness {row.source_kind:<8} {row.block_size:>10}  "
                f"{row.bootstrap_blocks_per_draw:>11}  {row.test_markets:>7}  "
                f"{row.roi:>7.1%}  "
                f"[{row.roi_ci_low:>7.1%}, {row.roi_ci_high:>7.1%}]"
            )
        lines.append(
            "Robustness note: point estimates and OOS markets are fixed; only the "
            "circular moving-block resampling assumption changes."
        )
    if any(row.bootstrap_degenerate for row in run.robustness):
        lines.append(
            "Degenerate bootstrap warning: block_size >= OOS markets for at least one "
            "robustness row, so blocks/draw=1 and every draw is only a circular rotation "
            "of the full sample. Its interval and benchmark support cannot estimate "
            "sampling uncertainty; use a smaller predeclared block size."
        )
    if run.benchmarks:
        lines.append(
            "OOS paired benchmark source  fixed_cutoff  block_size  markets  "
            "adaptive_roi  fixed_roi  delta  hurdle  excess      excess_95%_ci  "
            "bootstrap_support  status"
        )
        for row in run.benchmarks:
            lines.append(
                f"OOS benchmark {row.source_kind:<8} {row.benchmark_cutoff:>10}s  "
                f"{row.bootstrap_block_size:>10}  {row.test_markets:>7}  "
                f"{row.adaptive_roi:>12.1%}  "
                f"{row.benchmark_roi:>9.1%}  {row.roi_delta:>6.1%}  "
                f"{row.minimum_roi_improvement:>7.1%}  "
                f"{row.excess_over_hurdle:>7.1%}  "
                f"[{row.excess_ci_low:>7.1%}, {row.excess_ci_high:>7.1%}]  "
                f"{row.bootstrap_hurdle_exceedance_rate:>17.1%}  "
                f"{row.hurdle_status}"
            )
        lines.append(
            "Benchmark note: the fixed cutoff is never tuned; adaptive and fixed rules use "
            "the same OOS markets and paired moving-block resamples at every predeclared "
            "block size. Hurdle status compares the paired 95% interval with a predeclared "
            "minimum ROI improvement. Bootstrap support is the share of those paired "
            "resamples strictly above the hurdle; it is neither a p-value nor a posterior "
            "probability, and the hurdle is not an estimated trading cost."
        )
    if run.train_size_sensitivity:
        lines.append(
            "Training-window sensitivity source  train_n  eval_start  folds  test_n  "
            "test_start  test_end  oos_roi  switch_rate  mean_margin"
        )
        for row in run.train_size_sensitivity:
            roi = "n/a" if row.roi is None else f"{row.roi:.1%}"
            switch_rate = (
                "n/a" if row.switch_rate is None else f"{row.switch_rate:.1%}"
            )
            mean_margin = (
                "n/a"
                if row.mean_selection_margin is None
                else f"{row.mean_selection_margin:.1%}"
            )
            test_start = "n/a" if row.test_start_ts is None else str(row.test_start_ts)
            test_end = "n/a" if row.test_end_ts is None else str(row.test_end_ts)
            lines.append(
                f"Train-size {row.source_kind:<8} {row.train_size:>7}  "
                f"{row.evaluation_start:>10}  {row.folds:>5}  "
                f"{row.test_markets:>6}  {test_start:>10}  "
                f"{test_end:>8}  {roi:>7}  {switch_rate:>11}  "
                f"{mean_margin:>11}"
            )
        lines.append(
            "Training-window note: every predeclared size starts OOS evaluation after "
            "the same maximum training history, so test folds align. This restricted "
            "comparison can differ from the primary summary above, which retains its "
            "earliest eligible folds; all results remain exploratory and conditional on "
            "the observed paper-trading sample."
        )
    lines.append(
        "Method: fixed rolling training window, non-overlapping test folds, cutoff selected "
        "only on prior outcomes, complete-case support across candidate cutoffs and the "
        "optional fixed benchmark."
    )
    if run.summaries:
        lines.append(
            "OOS ROI intervals: circular moving-block percentile bootstrap, 95%, "
            f"samples={run.summaries[0].bootstrap_samples}, "
            f"block_size={run.summaries[0].bootstrap_block_size}, "
            f"seed={run.summaries[0].seed}."
        )
    lines.append(f"Common-support markets before splitting: {coverage}.")
    return "\n".join(lines)
