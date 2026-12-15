from __future__ import annotations

import argparse
import asyncio
import math
import sys
from pathlib import Path

import httpx
import websockets

from . import __version__
from .backtest import (
    format_direction_economic_benchmark,
    format_eligibility_report,
    format_latency_sweep,
    format_report,
    format_stake_sweep,
    format_walk_forward,
    run_backtest_detailed,
    run_direction_economic_benchmark,
    run_latency_sweep,
    run_stake_sweep,
    run_walk_forward,
    summarize_calibration_bins,
)
from .collector import collect
from .config import load_settings
from .discovery import GammaClient, format_market
from .export import (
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
from .storage import Store


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tailsweep")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="check local configuration")
    sub.add_parser("discover", help="show the current/upcoming BTC 5m market")
    collect_cmd = sub.add_parser("collect", help="collect books and reference prices")
    group = collect_cmd.add_mutually_exclusive_group()
    group.add_argument("--markets", type=int, default=1)
    group.add_argument("--forever", action="store_true")
    backtest = sub.add_parser("backtest", help="paper-trading backtest")
    backtest.add_argument("--cutoffs", default="60,30,10")
    backtest.add_argument("--stake", type=float, default=25.0)
    backtest.add_argument("--bootstrap-samples", type=int, default=5_000)
    backtest.add_argument("--bootstrap-block-size", type=int, default=1)
    backtest.add_argument("--seed", type=int, default=1729)
    backtest.add_argument("--latency-ms", type=int, default=0)
    backtest.add_argument("--max-opening-offset-ms", type=int)
    backtest.add_argument("--max-reference-age-ms", type=int)
    backtest.add_argument(
        "--export-calibration-svg", help="write deterministic reliability diagram"
    )
    backtest.add_argument(
        "--export-calibration-csv",
        help="write deterministic fixed-bin calibration and execution diagnostics",
    )
    backtest.add_argument(
        "--economic-direction-benchmark",
        action="store_true",
        help="compare signal ROI with fixed Up/Down on common executable markets",
    )
    backtest.add_argument(
        "--min-direction-improvement-bps",
        type=float,
        default=0.0,
        help="predeclared signal ROI hurdle over each fixed direction",
    )
    latency_sweep = sub.add_parser(
        "latency-sweep", help="paired paper-trading latency sensitivity"
    )
    latency_sweep.add_argument("--cutoffs", default="60,30,10")
    latency_sweep.add_argument("--stake", type=float, default=25.0)
    latency_sweep.add_argument("--latencies-ms", default="0,250,500,1000")
    latency_sweep.add_argument("--bootstrap-samples", type=int, default=5_000)
    latency_sweep.add_argument("--bootstrap-block-size", type=int, default=1)
    latency_sweep.add_argument("--seed", type=int, default=1729)
    latency_sweep.add_argument(
        "--min-roi-degradation-bps", type=float, default=0.0
    )
    latency_sweep.add_argument(
        "--min-entry-cost-increase-bps", type=float, default=0.0
    )
    latency_sweep.add_argument(
        "--min-stake-utilization-decline-pp", type=float, default=0.0
    )
    latency_sweep.add_argument("--max-opening-offset-ms", type=int)
    latency_sweep.add_argument("--max-reference-age-ms", type=int)
    latency_sweep.add_argument(
        "--export-csv", help="write deterministic aggregate latency-sweep CSV"
    )
    latency_sweep.add_argument(
        "--export-svg", help="write deterministic paired latency-effect SVG"
    )
    stake_sweep = sub.add_parser(
        "stake-sweep", help="common-support paper-stake depth sensitivity"
    )
    stake_sweep.add_argument("--cutoffs", default="60,30,10")
    stake_sweep.add_argument("--stakes", default="5,25,100")
    stake_sweep.add_argument("--latency-ms", type=int, default=0)
    stake_sweep.add_argument("--bootstrap-samples", type=int, default=5_000)
    stake_sweep.add_argument("--bootstrap-block-size", type=int, default=1)
    stake_sweep.add_argument("--seed", type=int, default=1729)
    stake_sweep.add_argument(
        "--min-roi-degradation-bps", type=float, default=0.0
    )
    stake_sweep.add_argument(
        "--min-all-in-cost-increase-bps", type=float, default=0.0
    )
    stake_sweep.add_argument(
        "--min-stake-utilization-decline-pp", type=float, default=0.0
    )
    stake_sweep.add_argument("--max-opening-offset-ms", type=int)
    stake_sweep.add_argument("--max-reference-age-ms", type=int)
    stake_sweep.add_argument(
        "--export-csv", help="write deterministic aggregate stake-sweep CSV"
    )
    stake_sweep.add_argument(
        "--export-svg", help="write deterministic paired stake-effect SVG"
    )
    walk_forward = sub.add_parser(
        "walk-forward", help="rolling out-of-sample cutoff evaluation"
    )
    walk_forward.add_argument("--cutoffs", default="60,30,10")
    walk_forward.add_argument("--stake", type=float, default=25.0)
    walk_forward.add_argument("--latency-ms", type=int, default=0)
    walk_forward.add_argument("--max-opening-offset-ms", type=int)
    walk_forward.add_argument("--max-reference-age-ms", type=int)
    walk_forward.add_argument("--train-markets", type=int, default=120)
    walk_forward.add_argument(
        "--train-market-sizes",
        help="comma-separated predeclared training-window sizes for OOS sensitivity",
    )
    walk_forward.add_argument("--test-markets", type=int, default=24)
    walk_forward.add_argument("--bootstrap-samples", type=int, default=5_000)
    walk_forward.add_argument("--bootstrap-block-size", type=int, default=1)
    walk_forward.add_argument(
        "--bootstrap-block-sizes",
        help="comma-separated block sizes for OOS interval robustness",
    )
    walk_forward.add_argument(
        "--benchmark-cutoff",
        type=int,
        help="predeclared fixed cutoff for paired OOS comparison",
    )
    walk_forward.add_argument(
        "--min-roi-improvement-bps",
        type=float,
        default=0.0,
        help="predeclared minimum adaptive ROI improvement over the fixed benchmark",
    )
    walk_forward.add_argument("--seed", type=int, default=1729)
    walk_forward.add_argument(
        "--export-dir",
        help="write deterministic aggregate JSON/CSV research artifacts",
    )
    verify_export = sub.add_parser(
        "verify-export", help="verify a deterministic research manifest"
    )
    verify_export.add_argument("manifest", help="walk_forward_manifest.json path")
    verify_export.add_argument(
        "--database", help="optional SQLite snapshot to compare by SHA-256"
    )
    verify_stake = sub.add_parser(
        "verify-stake-export", help="verify a deterministic stake-sweep CSV"
    )
    verify_stake.add_argument("csv", help="stake-sweep CSV path")
    verify_stake.add_argument(
        "--database", help="optional SQLite snapshot to compare by SHA-256"
    )
    verify_latency = sub.add_parser(
        "verify-latency-export", help="verify a deterministic latency-sweep CSV"
    )
    verify_latency.add_argument("csv", help="latency-sweep CSV path")
    verify_latency.add_argument(
        "--database", help="optional SQLite snapshot to compare by SHA-256"
    )
    verify_calibration = sub.add_parser(
        "verify-calibration-export",
        help="verify a calibration CSV and its integrity manifest",
    )
    verify_calibration.add_argument("csv", help="calibration CSV path")
    verify_calibration.add_argument(
        "--database", help="optional SQLite snapshot to compare by SHA-256"
    )
    return parser


async def _discover() -> None:
    async with httpx.AsyncClient(timeout=10) as client:
        market = await GammaClient(client).discover()
    print(format_market(market))


def main() -> None:
    args = _parser().parse_args()
    if args.command == "verify-calibration-export":
        try:
            rows, database_verified = verify_calibration_export(
                Path(args.csv),
                database_path=Path(args.database) if args.database else None,
            )
        except (TypeError, ValueError) as exc:
            raise SystemExit(f"verification_failed: {exc}") from exc
        database_status = "verified" if database_verified else "not_checked"
        print(
            f"calibration_export_ok rows={rows} artifact=verified "
            f"database={database_status}"
        )
        return
    if args.command == "verify-stake-export":
        try:
            fingerprint, database_verified = verify_stake_sweep_csv(
                Path(args.csv),
                database_path=Path(args.database) if args.database else None,
            )
        except (TypeError, ValueError) as exc:
            raise SystemExit(f"verification_failed: {exc}") from exc
        database_status = "verified" if database_verified else "not_checked"
        print(f"stake_export_ok fingerprint={fingerprint} database={database_status}")
        return
    if args.command == "verify-latency-export":
        try:
            fingerprint, database_verified = verify_latency_sweep_csv(
                Path(args.csv),
                database_path=Path(args.database) if args.database else None,
            )
        except (TypeError, ValueError) as exc:
            raise SystemExit(f"verification_failed: {exc}") from exc
        database_status = "verified" if database_verified else "not_checked"
        print(
            f"latency_export_ok fingerprint={fingerprint} "
            f"database={database_status}"
        )
        return
    if args.command == "verify-export":
        try:
            fingerprint, database_verified = verify_walk_forward_manifest(
                Path(args.manifest),
                database_path=Path(args.database) if args.database else None,
            )
        except (TypeError, ValueError) as exc:
            raise SystemExit(f"verification_failed: {exc}") from exc
        database_status = "verified" if database_verified else "not_checked"
        print(
            f"manifest_ok fingerprint={fingerprint} artifacts=verified "
            f"database={database_status}"
        )
        return
    settings = load_settings()
    if args.command == "doctor":
        store = Store(settings.db_path)
        counts = store.counts()
        store.close()
        print(f"python: {sys.version.split()[0]}")
        print(f"httpx: {httpx.__version__}")
        print(f"websockets: {websockets.__version__}")
        print(f"database: {settings.db_path} {counts}")
        print(
            "official_twap: ready"
            if settings.has_official_twap_credentials
            else "official_twap: unavailable (proxy mode will be used)"
        )
    elif args.command == "discover":
        asyncio.run(_discover())
    elif args.command == "collect":
        limit = None if args.forever else args.markets
        if limit is not None and limit <= 0:
            raise SystemExit("--markets must be positive")
        asyncio.run(collect(settings, market_limit=limit))
    elif args.command == "backtest":
        cutoffs = [int(x.strip()) for x in args.cutoffs.split(",") if x.strip()]
        if not cutoffs or any(x <= 0 or x >= 300 for x in cutoffs):
            raise SystemExit("cutoffs must be between 1 and 299 seconds")
        if args.bootstrap_samples <= 0:
            raise SystemExit("--bootstrap-samples must be positive")
        if args.bootstrap_block_size <= 0:
            raise SystemExit("--bootstrap-block-size must be positive")
        if args.latency_ms < 0:
            raise SystemExit("--latency-ms must be non-negative")
        if (
            not math.isfinite(args.min_direction_improvement_bps)
            or args.min_direction_improvement_bps < 0
        ):
            raise SystemExit(
                "--min-direction-improvement-bps must be finite and non-negative"
            )
        if args.max_reference_age_ms is not None and args.max_reference_age_ms < 0:
            raise SystemExit("--max-reference-age-ms must be non-negative")
        run = run_backtest_detailed(
            settings.db_path,
            cutoffs,
            args.stake,
            execution_latency_ms=args.latency_ms,
            max_opening_offset_ms=args.max_opening_offset_ms,
            max_reference_age_ms=args.max_reference_age_ms,
        )
        print(
            format_report(
                run.results,
                bootstrap_samples=args.bootstrap_samples,
                bootstrap_block_size=args.bootstrap_block_size,
                seed=args.seed,
            )
        )
        print()
        print(format_eligibility_report(run.eligibility))
        if args.economic_direction_benchmark:
            print()
            print(
                format_direction_economic_benchmark(
                    run_direction_economic_benchmark(
                        settings.db_path,
                        cutoffs,
                        args.stake,
                        signal_results=run.results,
                        execution_latency_ms=args.latency_ms,
                        max_opening_offset_ms=args.max_opening_offset_ms,
                        max_reference_age_ms=args.max_reference_age_ms,
                        bootstrap_samples=args.bootstrap_samples,
                        bootstrap_block_size=args.bootstrap_block_size,
                        seed=args.seed,
                        minimum_roi_improvement=(
                            args.min_direction_improvement_bps / 10_000
                        ),
                    )
                )
            )
        calibration_rows = None
        if args.export_calibration_svg or args.export_calibration_csv:
            calibration_rows = summarize_calibration_bins(run.results)
        if args.export_calibration_svg:
            calibration_path = write_calibration_chart(
                calibration_rows or [],
                Path(args.export_calibration_svg),
            )
            print(f"exported={calibration_path}")
        if args.export_calibration_csv:
            calibration_csv_path = write_calibration_csv(
                calibration_rows or [],
                Path(args.export_calibration_csv),
                software_version=__version__,
                code_revision=detect_code_revision(),
                database_digest=database_sha256(settings.db_path),
                requested_cutoffs=cutoffs,
                stake=args.stake,
                execution_latency_ms=args.latency_ms,
                max_opening_offset_ms=args.max_opening_offset_ms,
                max_reference_age_ms=args.max_reference_age_ms,
            )
            print(f"exported={calibration_csv_path}")
            print(
                "exported="
                f"{calibration_csv_path.with_suffix(calibration_csv_path.suffix + '.manifest.json')}"
            )
    elif args.command == "latency-sweep":
        cutoffs = [int(x.strip()) for x in args.cutoffs.split(",") if x.strip()]
        if not cutoffs or any(x <= 0 or x >= 300 for x in cutoffs):
            raise SystemExit("cutoffs must be between 1 and 299 seconds")
        latencies = [int(x.strip()) for x in args.latencies_ms.split(",") if x.strip()]
        if not latencies or any(x < 0 for x in latencies):
            raise SystemExit("latencies must be non-negative integers")
        if args.bootstrap_samples <= 0:
            raise SystemExit("--bootstrap-samples must be positive")
        if args.bootstrap_block_size <= 0:
            raise SystemExit("--bootstrap-block-size must be positive")
        if (
            not math.isfinite(args.min_roi_degradation_bps)
            or args.min_roi_degradation_bps < 0
        ):
            raise SystemExit(
                "--min-roi-degradation-bps must be finite and non-negative"
            )
        if (
            not math.isfinite(args.min_entry_cost_increase_bps)
            or args.min_entry_cost_increase_bps < 0
        ):
            raise SystemExit(
                "--min-entry-cost-increase-bps must be finite and non-negative"
            )
        if (
            not math.isfinite(args.min_stake_utilization_decline_pp)
            or not 0 <= args.min_stake_utilization_decline_pp <= 100
        ):
            raise SystemExit(
                "--min-stake-utilization-decline-pp must be between 0 and 100"
            )
        if args.max_reference_age_ms is not None and args.max_reference_age_ms < 0:
            raise SystemExit("--max-reference-age-ms must be non-negative")
        rows = run_latency_sweep(
            settings.db_path,
            cutoffs,
            args.stake,
            latencies,
            bootstrap_samples=args.bootstrap_samples,
            bootstrap_block_size=args.bootstrap_block_size,
            seed=args.seed,
            minimum_roi_degradation=(args.min_roi_degradation_bps / 10_000),
            minimum_entry_cost_increase_bps=args.min_entry_cost_increase_bps,
            minimum_stake_utilization_decline=(
                args.min_stake_utilization_decline_pp / 100
            ),
            max_opening_offset_ms=args.max_opening_offset_ms,
            max_reference_age_ms=args.max_reference_age_ms,
        )
        print(format_latency_sweep(rows))
        if args.export_csv or args.export_svg:
            export_kwargs = {
                "software_version": __version__,
                "code_revision": detect_code_revision(),
                "database_digest": database_sha256(settings.db_path),
                "requested_cutoffs": cutoffs,
                "requested_latencies_ms": latencies,
                "stake": args.stake,
                "max_opening_offset_ms": args.max_opening_offset_ms,
                "max_reference_age_ms": args.max_reference_age_ms,
                "bootstrap_samples": args.bootstrap_samples,
                "bootstrap_block_size": args.bootstrap_block_size,
                "seed": args.seed,
                "minimum_roi_degradation": (
                    args.min_roi_degradation_bps / 10_000
                ),
                "minimum_entry_cost_increase_bps": (
                    args.min_entry_cost_increase_bps
                ),
                "minimum_stake_utilization_decline": (
                    args.min_stake_utilization_decline_pp / 100
                ),
            }
            fingerprint = latency_sweep_fingerprint(rows, **export_kwargs)
            export_paths = []
            if args.export_csv:
                export_paths.append(
                    write_latency_sweep_csv(
                        rows, Path(args.export_csv), **export_kwargs
                    )
                )
            if args.export_svg:
                export_paths.append(
                    write_latency_sweep_chart(
                        rows,
                        Path(args.export_svg),
                        analysis_fingerprint=fingerprint,
                    )
                )
            print(
                f"exported={','.join(map(str, export_paths))} "
                f"fingerprint={fingerprint}"
            )
    elif args.command == "stake-sweep":
        cutoffs = [int(x.strip()) for x in args.cutoffs.split(",") if x.strip()]
        if not cutoffs or any(x <= 0 or x >= 300 for x in cutoffs):
            raise SystemExit("cutoffs must be between 1 and 299 seconds")
        stakes = [float(x.strip()) for x in args.stakes.split(",") if x.strip()]
        if not stakes or any(not math.isfinite(x) or x <= 0 for x in stakes):
            raise SystemExit("stakes must be finite positive numbers")
        if args.latency_ms < 0:
            raise SystemExit("--latency-ms must be non-negative")
        if args.bootstrap_samples <= 0:
            raise SystemExit("--bootstrap-samples must be positive")
        if args.bootstrap_block_size <= 0:
            raise SystemExit("--bootstrap-block-size must be positive")
        if (
            not math.isfinite(args.min_roi_degradation_bps)
            or args.min_roi_degradation_bps < 0
        ):
            raise SystemExit(
                "--min-roi-degradation-bps must be finite and non-negative"
            )
        if (
            not math.isfinite(args.min_all_in_cost_increase_bps)
            or args.min_all_in_cost_increase_bps < 0
        ):
            raise SystemExit(
                "--min-all-in-cost-increase-bps must be finite and non-negative"
            )
        if (
            not math.isfinite(args.min_stake_utilization_decline_pp)
            or not 0 <= args.min_stake_utilization_decline_pp <= 100
        ):
            raise SystemExit(
                "--min-stake-utilization-decline-pp must be finite and between 0 and 100"
            )
        if args.max_reference_age_ms is not None and args.max_reference_age_ms < 0:
            raise SystemExit("--max-reference-age-ms must be non-negative")
        rows = run_stake_sweep(
            settings.db_path,
            cutoffs,
            stakes,
            execution_latency_ms=args.latency_ms,
            max_opening_offset_ms=args.max_opening_offset_ms,
            max_reference_age_ms=args.max_reference_age_ms,
            bootstrap_samples=args.bootstrap_samples,
            bootstrap_block_size=args.bootstrap_block_size,
            seed=args.seed,
            minimum_roi_degradation=(args.min_roi_degradation_bps / 10_000),
            minimum_all_in_cost_increase_bps=(
                args.min_all_in_cost_increase_bps
            ),
            minimum_stake_utilization_decline=(
                args.min_stake_utilization_decline_pp / 100
            ),
        )
        print(format_stake_sweep(rows))
        if args.export_csv or args.export_svg:
            export_kwargs = {
                "software_version": __version__,
                "code_revision": detect_code_revision(),
                "database_digest": database_sha256(settings.db_path),
                "requested_cutoffs": cutoffs,
                "requested_stakes": stakes,
                "execution_latency_ms": args.latency_ms,
                "max_opening_offset_ms": args.max_opening_offset_ms,
                "max_reference_age_ms": args.max_reference_age_ms,
            }
            fingerprint = stake_sweep_fingerprint(rows, **export_kwargs)
            export_paths = []
            if args.export_csv:
                export_paths.append(
                    write_stake_sweep_csv(
                        rows, Path(args.export_csv), **export_kwargs
                    )
                )
            if args.export_svg:
                export_paths.append(
                    write_stake_sweep_chart(
                        rows,
                        Path(args.export_svg),
                        analysis_fingerprint=fingerprint,
                    )
                )
            print(f"exported={','.join(map(str, export_paths))} fingerprint={fingerprint}")
    elif args.command == "walk-forward":
        cutoffs = [int(x.strip()) for x in args.cutoffs.split(",") if x.strip()]
        if not cutoffs or any(x <= 0 or x >= 300 for x in cutoffs):
            raise SystemExit("cutoffs must be between 1 and 299 seconds")
        if args.latency_ms < 0:
            raise SystemExit("--latency-ms must be non-negative")
        if args.max_reference_age_ms is not None and args.max_reference_age_ms < 0:
            raise SystemExit("--max-reference-age-ms must be non-negative")
        if args.train_markets <= 0 or args.test_markets <= 0:
            raise SystemExit("train and test market counts must be positive")
        if args.bootstrap_samples <= 0:
            raise SystemExit("--bootstrap-samples must be positive")
        if args.bootstrap_block_size <= 0:
            raise SystemExit("--bootstrap-block-size must be positive")
        if args.benchmark_cutoff is not None and not 1 <= args.benchmark_cutoff < 300:
            raise SystemExit("--benchmark-cutoff must be between 1 and 299 seconds")
        if (
            not math.isfinite(args.min_roi_improvement_bps)
            or args.min_roi_improvement_bps < 0
        ):
            raise SystemExit(
                "--min-roi-improvement-bps must be finite and non-negative"
            )
        if args.min_roi_improvement_bps > 0 and args.benchmark_cutoff is None:
            raise SystemExit(
                "--min-roi-improvement-bps requires --benchmark-cutoff"
            )
        robustness_block_sizes = None
        if args.bootstrap_block_sizes is not None:
            robustness_block_sizes = [
                int(value.strip())
                for value in args.bootstrap_block_sizes.split(",")
                if value.strip()
            ]
            if not robustness_block_sizes or any(
                size <= 0 for size in robustness_block_sizes
            ):
                raise SystemExit(
                    "--bootstrap-block-sizes must contain positive integers"
                )
        sensitivity_train_sizes = None
        if args.train_market_sizes is not None:
            sensitivity_train_sizes = [
                int(value.strip())
                for value in args.train_market_sizes.split(",")
                if value.strip()
            ]
            if not sensitivity_train_sizes or any(
                size <= 0 for size in sensitivity_train_sizes
            ):
                raise SystemExit(
                    "--train-market-sizes must contain positive integers"
                )
        results = run_backtest_detailed(
            settings.db_path,
            cutoffs,
            args.stake,
            execution_latency_ms=args.latency_ms,
            max_opening_offset_ms=args.max_opening_offset_ms,
            max_reference_age_ms=args.max_reference_age_ms,
        ).results
        run = run_walk_forward(
            results,
            cutoffs,
            train_size=args.train_markets,
            test_size=args.test_markets,
            bootstrap_samples=args.bootstrap_samples,
            bootstrap_block_size=args.bootstrap_block_size,
            bootstrap_block_sizes=robustness_block_sizes,
            benchmark_cutoff=args.benchmark_cutoff,
            minimum_roi_improvement=args.min_roi_improvement_bps / 10_000,
            train_size_sensitivity=sensitivity_train_sizes,
            seed=args.seed,
        )
        print(format_walk_forward(run))
        if args.export_dir:
            manifest_path, folds_path, chart_path = write_walk_forward_export(
                run,
                Path(args.export_dir),
                software_version=__version__,
                database_digest=database_sha256(settings.db_path),
                code_revision=detect_code_revision(),
                parameters={
                    "cutoffs": list(run.candidate_cutoffs),
                    "stake": args.stake,
                    "latency_ms": args.latency_ms,
                    "max_opening_offset_ms": args.max_opening_offset_ms,
                    "max_reference_age_ms": args.max_reference_age_ms,
                    "train_markets": args.train_markets,
                    "train_market_sizes": (
                        sorted(set(sensitivity_train_sizes) | {args.train_markets})
                        if sensitivity_train_sizes is not None
                        else None
                    ),
                    "test_markets": args.test_markets,
                    "bootstrap_samples": args.bootstrap_samples,
                    "bootstrap_block_size": args.bootstrap_block_size,
                    "bootstrap_block_sizes": sorted(
                        set(robustness_block_sizes or [])
                        | {args.bootstrap_block_size}
                    ),
                    "benchmark_cutoff": args.benchmark_cutoff,
                    "minimum_roi_improvement_bps": args.min_roi_improvement_bps,
                    "seed": args.seed,
                },
            )
            influence_path = manifest_path.parent / "walk_forward_influence.csv"
            loo_path = manifest_path.parent / "walk_forward_loo.csv"
            print(
                f"exported={manifest_path},{folds_path},{influence_path},"
                f"{loo_path},{chart_path}"
            )


if __name__ == "__main__":
    main()
