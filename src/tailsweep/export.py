from __future__ import annotations

import csv
import hashlib
import hmac
import json
import math
import re
import subprocess
from dataclasses import asdict
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any

from .backtest import (
    CalibrationBin,
    LatencySweepRow,
    StakeSweepRow,
    WalkForwardFold,
    WalkForwardRun,
)

STAKE_SWEEP_V1_FIELDS = [
    "schema_version",
    "analysis_fingerprint",
    "software_version",
    "code_revision",
    "database_sha256",
    "requested_cutoffs",
    "requested_stakes",
    "execution_latency_ms",
    "max_opening_offset_ms",
    "max_reference_age_ms",
    "source_kind",
    "cutoff",
    "stake",
    "eligible_at_stake",
    "common_markets",
    "common_retention_rate",
    "full_fill_rate",
    "mean_stake_utilization",
    "share_weighted_slippage_bps",
    "cost_weighted_fee_bps",
    "pnl",
    "roi",
    "baseline_stake",
    "roi_delta",
    "roi_delta_ci_low",
    "roi_delta_ci_high",
    "minimum_roi_degradation",
    "degradation_probability",
    "bootstrap_samples",
    "bootstrap_block_size",
    "seed",
]
STAKE_SWEEP_V2_FIELDS = (
    STAKE_SWEEP_V1_FIELDS[:20]
    + ["all_in_cost_bps"]
    + STAKE_SWEEP_V1_FIELDS[20:]
)
STAKE_SWEEP_V3_FIELDS = (
    STAKE_SWEEP_V2_FIELDS[:21]
    + [
        "all_in_cost_delta_bps",
        "all_in_cost_delta_ci_low",
        "all_in_cost_delta_ci_high",
    ]
    + STAKE_SWEEP_V2_FIELDS[21:]
)
STAKE_SWEEP_V4_FIELDS = (
    STAKE_SWEEP_V3_FIELDS[:24]
    + [
        "minimum_all_in_cost_increase_bps",
        "all_in_cost_increase_probability",
    ]
    + STAKE_SWEEP_V3_FIELDS[24:]
)
STAKE_SWEEP_V5_FIELDS = (
    STAKE_SWEEP_V4_FIELDS[:17]
    + ["full_fill_rate_ci_low", "full_fill_rate_ci_high"]
    + STAKE_SWEEP_V4_FIELDS[17:]
)
STAKE_SWEEP_V6_FIELDS = (
    STAKE_SWEEP_V5_FIELDS[:20]
    + [
        "stake_utilization_delta",
        "stake_utilization_delta_ci_low",
        "stake_utilization_delta_ci_high",
    ]
    + STAKE_SWEEP_V5_FIELDS[20:]
)
STAKE_SWEEP_FIELDS = (
    STAKE_SWEEP_V6_FIELDS[:23]
    + [
        "minimum_stake_utilization_decline",
        "stake_utilization_decline_probability",
    ]
    + STAKE_SWEEP_V6_FIELDS[23:]
)
STAKE_SWEEP_SCHEMA_VERSION = 7
STAKE_SWEEP_METADATA_FIELDS = STAKE_SWEEP_FIELDS[:10]
LATENCY_SWEEP_V1_FIELDS = [
    "schema_version",
    "analysis_fingerprint",
    "software_version",
    "code_revision",
    "database_sha256",
    "requested_cutoffs",
    "requested_latencies_ms",
    "stake",
    "max_opening_offset_ms",
    "max_reference_age_ms",
    "source_kind",
    "cutoff",
    "latency_ms",
    "eligible_at_latency",
    "common_markets",
    "common_retention_rate",
    "entry_cost_per_share",
    "entry_cost_delta_bps",
    "entry_cost_delta_ci_low",
    "entry_cost_delta_ci_high",
    "minimum_entry_cost_increase_bps",
    "entry_cost_increase_probability",
    "spent",
    "pnl",
    "roi",
    "baseline_latency_ms",
    "roi_delta",
    "roi_delta_ci_low",
    "roi_delta_ci_high",
    "minimum_roi_degradation",
    "degradation_probability",
    "bootstrap_samples",
    "bootstrap_block_size",
    "seed",
]
LATENCY_SWEEP_V2_FIELDS = (
    LATENCY_SWEEP_V1_FIELDS[:16]
    + [
        "mean_stake_utilization",
        "stake_utilization_delta",
        "stake_utilization_delta_ci_low",
        "stake_utilization_delta_ci_high",
    ]
    + LATENCY_SWEEP_V1_FIELDS[16:]
)
LATENCY_SWEEP_V3_FIELDS = (
    LATENCY_SWEEP_V2_FIELDS[:20]
    + [
        "minimum_stake_utilization_decline",
        "stake_utilization_decline_probability",
    ]
    + LATENCY_SWEEP_V2_FIELDS[20:]
)
LATENCY_SWEEP_FIELDS = (
    LATENCY_SWEEP_V3_FIELDS[:37]
    + ["joint_harm_probability"]
    + LATENCY_SWEEP_V3_FIELDS[37:]
)
LATENCY_SWEEP_SCHEMA_VERSION = 4
LATENCY_SWEEP_METADATA_FIELDS = LATENCY_SWEEP_FIELDS[:10]

CALIBRATION_V1_FIELDS = [
    "schema_version",
    "software_version",
    "code_revision",
    "database_sha256",
    "requested_cutoffs",
    "stake",
    "execution_latency_ms",
    "max_opening_offset_ms",
    "max_reference_age_ms",
    "source_kind",
    "cutoff",
    "bin_index",
    "bin_count",
    "lower_probability",
    "upper_probability",
    "trades",
    "mean_implied_probability",
    "realized_hit_rate",
    "calibration_gap",
    "brier_score",
    "share_weighted_slippage_bps",
    "cost_weighted_fee_bps",
]
CALIBRATION_V2_FIELDS = (
    CALIBRATION_V1_FIELDS[:18]
    + ["realized_hit_rate_ci_low", "realized_hit_rate_ci_high"]
    + CALIBRATION_V1_FIELDS[18:]
)
CALIBRATION_FIELDS = CALIBRATION_V2_FIELDS + ["all_in_cost_bps"]
CALIBRATION_SCHEMA_VERSION = 3
CALIBRATION_MANIFEST_SCHEMA_VERSION = 1

FOLD_FIELDS = [
    "source_kind",
    "fold",
    "selected_cutoff",
    "train_markets",
    "test_markets",
    "train_start_ts",
    "train_end_ts",
    "test_start_ts",
    "test_end_ts",
    "train_roi",
    "runner_up_cutoff",
    "runner_up_train_roi",
    "selection_margin",
    "test_spent",
    "test_pnl",
    "test_roi",
    "benchmark_cutoff",
    "benchmark_test_spent",
    "benchmark_test_pnl",
    "benchmark_test_roi",
]
INFLUENCE_FIELDS = [
    "source_kind",
    "role",
    "loo_direction",
    "omitted_fold",
    "loo_rho",
    "selection_margin",
    "test_roi",
    "test_markets",
    "test_spent",
    "test_start_ts",
    "test_end_ts",
    "test_start_utc",
    "test_end_utc",
]
LOO_FIELDS = [
    "source_kind",
    "omitted_fold",
    "full_rho",
    "loo_rho",
    "absolute_shift",
    "is_max_absolute_shift",
    "is_min",
    "is_max",
    "loo_direction",
    "selection_margin",
    "test_roi",
    "test_markets",
    "test_spent",
    "test_start_ts",
    "test_end_ts",
    "test_start_utc",
    "test_end_utc",
]

CHART_WIDTH = 960
CHART_HEIGHT = 940
STAKE_CHART_HEIGHT = 620
CALIBRATION_CHART_HEIGHT = 680
SOURCE_COLORS = ["#176B87", "#9A4D00", "#5B4B8A", "#2E7D32"]
CUTOFF_COLORS = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00"]
DRAWDOWN_MARKERS = {
    "peak": ("P", "#1B5E20"),
    "trough": ("T", "#B71C1C"),
    "recovery": ("R", "#6A1B9A"),
}
WORST_FOLD_MARKER = ("W", "#7D6608")
LOO_INFLUENCE_MARKERS = {
    "min": ("#B71C1C", "4 2", 9),
    "max": ("#1B5E20", "1 2", 12),
}
MANIFEST_SCHEMA_VERSION = 37


def file_sha256(path: Path) -> str:
    """Hash a file in deterministic chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def database_sha256(path: Path) -> str:
    """Hash the exact SQLite input without exposing its contents or local path."""
    return file_sha256(path)


def stake_sweep_fingerprint(
    rows: list[StakeSweepRow],
    *,
    software_version: str,
    code_revision: str | None,
    database_digest: str,
    requested_cutoffs: list[int],
    requested_stakes: list[float],
    execution_latency_ms: int,
    max_opening_offset_ms: int | None,
    max_reference_age_ms: int | None,
    schema_version: int = STAKE_SWEEP_SCHEMA_VERSION,
) -> str:
    """Hash canonical stake-sweep inputs and aggregate results."""
    if schema_version not in {1, 2, 3, 4, 5, 6, STAKE_SWEEP_SCHEMA_VERSION}:
        raise ValueError(f"unsupported stake-sweep schema_version {schema_version}")
    ordered_rows = sorted(
        rows, key=lambda item: (item.source_kind, item.cutoff, item.stake)
    )
    serialized_rows = []
    for row in ordered_rows:
        serialized = asdict(row)
        if schema_version <= 6:
            serialized.pop("minimum_stake_utilization_decline")
            serialized.pop("stake_utilization_decline_probability")
        if schema_version <= 5:
            serialized.pop("stake_utilization_delta")
            serialized.pop("stake_utilization_delta_ci_low")
            serialized.pop("stake_utilization_delta_ci_high")
        if schema_version <= 4:
            serialized.pop("full_fill_rate_ci_low")
            serialized.pop("full_fill_rate_ci_high")
        if schema_version <= 3:
            serialized.pop("minimum_all_in_cost_increase_bps")
            serialized.pop("all_in_cost_increase_probability")
        if schema_version <= 2:
            serialized.pop("all_in_cost_delta_bps")
            serialized.pop("all_in_cost_delta_ci_low")
            serialized.pop("all_in_cost_delta_ci_high")
        if schema_version == 1:
            serialized.pop("all_in_cost_bps")
        serialized_rows.append(serialized)
    payload = {
        "schema_version": schema_version,
        "software_version": software_version,
        "code_revision": code_revision,
        "database_sha256": database_digest,
        "parameters": {
            "requested_cutoffs": sorted(set(requested_cutoffs)),
            "requested_stakes": sorted(set(requested_stakes)),
            "execution_latency_ms": execution_latency_ms,
            "max_opening_offset_ms": max_opening_offset_ms,
            "max_reference_age_ms": max_reference_age_ms,
        },
        "rows": serialized_rows,
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def latency_sweep_fingerprint(
    rows: list[LatencySweepRow],
    *,
    software_version: str,
    code_revision: str | None,
    database_digest: str,
    requested_cutoffs: list[int],
    requested_latencies_ms: list[int],
    stake: float,
    max_opening_offset_ms: int | None,
    max_reference_age_ms: int | None,
    bootstrap_samples: int,
    bootstrap_block_size: int,
    seed: int,
    minimum_roi_degradation: float,
    minimum_entry_cost_increase_bps: float,
    minimum_stake_utilization_decline: float,
    schema_version: int = LATENCY_SWEEP_SCHEMA_VERSION,
) -> str:
    """Hash canonical latency-sweep inputs and aggregate paired results."""
    if schema_version not in {1, 2, 3, LATENCY_SWEEP_SCHEMA_VERSION}:
        raise ValueError(
            f"unsupported latency fingerprint schema_version {schema_version}"
        )
    serialized_rows = []
    for row in sorted(
        rows,
        key=lambda item: (item.source_kind, item.cutoff, item.latency_ms),
    ):
        serialized = asdict(row)
        if schema_version <= 3:
            serialized.pop("joint_harm_probability")
        if schema_version <= 2:
            serialized.pop("minimum_stake_utilization_decline")
            serialized.pop("stake_utilization_decline_probability")
        if schema_version == 1:
            serialized.pop("mean_stake_utilization")
            serialized.pop("stake_utilization_delta")
            serialized.pop("stake_utilization_delta_ci_low")
            serialized.pop("stake_utilization_delta_ci_high")
        serialized_rows.append(serialized)
    parameters = {
        "requested_cutoffs": sorted(set(requested_cutoffs)),
        "requested_latencies_ms": sorted(set(requested_latencies_ms)),
        "stake": stake,
        "max_opening_offset_ms": max_opening_offset_ms,
        "max_reference_age_ms": max_reference_age_ms,
        "bootstrap_samples": bootstrap_samples,
        "bootstrap_block_size": bootstrap_block_size,
        "seed": seed,
        "minimum_roi_degradation": minimum_roi_degradation,
        "minimum_entry_cost_increase_bps": minimum_entry_cost_increase_bps,
    }
    if schema_version >= 3:
        parameters["minimum_stake_utilization_decline"] = (
            minimum_stake_utilization_decline
        )
    payload = {
        "schema_version": schema_version,
        "software_version": software_version,
        "code_revision": code_revision,
        "database_sha256": database_digest,
        "parameters": parameters,
        "rows": serialized_rows,
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def write_latency_sweep_csv(
    rows: list[LatencySweepRow],
    path: Path,
    *,
    software_version: str,
    code_revision: str | None,
    database_digest: str,
    requested_cutoffs: list[int],
    requested_latencies_ms: list[int],
    stake: float,
    max_opening_offset_ms: int | None,
    max_reference_age_ms: int | None,
    bootstrap_samples: int,
    bootstrap_block_size: int,
    seed: int,
    minimum_roi_degradation: float,
    minimum_entry_cost_increase_bps: float,
    minimum_stake_utilization_decline: float,
) -> Path:
    """Write deterministic aggregate latency-sweep rows with provenance."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fingerprint = latency_sweep_fingerprint(
        rows,
        software_version=software_version,
        code_revision=code_revision,
        database_digest=database_digest,
        requested_cutoffs=requested_cutoffs,
        requested_latencies_ms=requested_latencies_ms,
        stake=stake,
        max_opening_offset_ms=max_opening_offset_ms,
        max_reference_age_ms=max_reference_age_ms,
        bootstrap_samples=bootstrap_samples,
        bootstrap_block_size=bootstrap_block_size,
        seed=seed,
        minimum_roi_degradation=minimum_roi_degradation,
        minimum_entry_cost_increase_bps=minimum_entry_cost_increase_bps,
        minimum_stake_utilization_decline=minimum_stake_utilization_decline,
    )
    metadata = {
        "schema_version": LATENCY_SWEEP_SCHEMA_VERSION,
        "analysis_fingerprint": fingerprint,
        "software_version": software_version,
        "code_revision": code_revision or "",
        "database_sha256": database_digest,
        "requested_cutoffs": json.dumps(
            sorted(set(requested_cutoffs)), separators=(",", ":")
        ),
        "requested_latencies_ms": json.dumps(
            sorted(set(requested_latencies_ms)), separators=(",", ":")
        ),
        "stake": stake,
        "max_opening_offset_ms": (
            "" if max_opening_offset_ms is None else max_opening_offset_ms
        ),
        "max_reference_age_ms": (
            "" if max_reference_age_ms is None else max_reference_age_ms
        ),
    }
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=LATENCY_SWEEP_FIELDS, lineterminator="\n"
        )
        writer.writeheader()
        for row in sorted(
            rows,
            key=lambda item: (item.source_kind, item.cutoff, item.latency_ms),
        ):
            writer.writerow(metadata | asdict(row))
    return path


def write_stake_sweep_csv(
    rows: list[StakeSweepRow],
    path: Path,
    *,
    software_version: str,
    code_revision: str | None,
    database_digest: str,
    requested_cutoffs: list[int],
    requested_stakes: list[float],
    execution_latency_ms: int,
    max_opening_offset_ms: int | None,
    max_reference_age_ms: int | None,
) -> Path:
    """Write deterministic aggregate stake-sweep rows with input provenance."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fingerprint = stake_sweep_fingerprint(
        rows,
        software_version=software_version,
        code_revision=code_revision,
        database_digest=database_digest,
        requested_cutoffs=requested_cutoffs,
        requested_stakes=requested_stakes,
        execution_latency_ms=execution_latency_ms,
        max_opening_offset_ms=max_opening_offset_ms,
        max_reference_age_ms=max_reference_age_ms,
    )
    metadata = {
        "schema_version": STAKE_SWEEP_SCHEMA_VERSION,
        "analysis_fingerprint": fingerprint,
        "software_version": software_version,
        "code_revision": code_revision or "",
        "database_sha256": database_digest,
        "requested_cutoffs": json.dumps(
            sorted(set(requested_cutoffs)), separators=(",", ":")
        ),
        "requested_stakes": json.dumps(
            sorted(set(requested_stakes)), separators=(",", ":")
        ),
        "execution_latency_ms": execution_latency_ms,
        "max_opening_offset_ms": (
            "" if max_opening_offset_ms is None else max_opening_offset_ms
        ),
        "max_reference_age_ms": (
            "" if max_reference_age_ms is None else max_reference_age_ms
        ),
    }
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=STAKE_SWEEP_FIELDS, lineterminator="\n"
        )
        writer.writeheader()
        for row in sorted(
            rows, key=lambda item: (item.source_kind, item.cutoff, item.stake)
        ):
            writer.writerow(metadata | asdict(row))
    return path


def _stake_csv_int(value: str, field: str, *, optional: bool = False) -> int | None:
    if optional and value == "":
        return None
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"invalid integer field {field}") from exc


def _stake_csv_float(
    value: str, field: str, *, optional: bool = False
) -> int | float | None:
    if optional and value == "":
        return None
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    try:
        parsed = float(value)
    except ValueError as exc:
        raise ValueError(f"invalid numeric field {field}") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"non-finite numeric field {field}")
    return parsed


def verify_latency_sweep_csv(
    path: Path, *, database_path: Path | None = None
) -> tuple[str, bool]:
    """Verify a latency-sweep CSV fingerprint and optional database snapshot."""
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames == LATENCY_SWEEP_FIELDS:
                csv_schema_version = LATENCY_SWEEP_SCHEMA_VERSION
            elif reader.fieldnames == LATENCY_SWEEP_V3_FIELDS:
                csv_schema_version = 3
            elif reader.fieldnames == LATENCY_SWEEP_V2_FIELDS:
                csv_schema_version = 2
            elif reader.fieldnames == LATENCY_SWEEP_V1_FIELDS:
                csv_schema_version = 1
            else:
                raise ValueError("latency-sweep CSV schema mismatch")
            raw_rows = list(reader)
    except (OSError, UnicodeError, csv.Error) as exc:
        raise ValueError(f"cannot read latency-sweep CSV: {exc}") from exc
    if not raw_rows:
        raise ValueError("latency-sweep CSV has no result rows")
    if any(
        None in raw or any(value is None for value in raw.values())
        for raw in raw_rows
    ):
        raise ValueError("latency-sweep CSV has malformed row width")

    metadata = {
        field: raw_rows[0][field] for field in LATENCY_SWEEP_METADATA_FIELDS
    }
    for row_number, raw in enumerate(raw_rows[1:], start=3):
        if any(
            raw[field] != metadata[field]
            for field in LATENCY_SWEEP_METADATA_FIELDS
        ):
            raise ValueError(f"inconsistent provenance metadata at row {row_number}")

    schema_version = _stake_csv_int(metadata["schema_version"], "schema_version")
    if schema_version != csv_schema_version:
        raise ValueError("latency-sweep schema_version does not match the CSV columns")
    fingerprint = metadata["analysis_fingerprint"]
    if re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None:
        raise ValueError("invalid analysis_fingerprint")
    database_digest = metadata["database_sha256"]
    if re.fullmatch(r"[0-9a-f]{64}", database_digest) is None:
        raise ValueError("invalid database_sha256")
    if not metadata["software_version"]:
        raise ValueError("software_version must not be empty")

    try:
        requested_cutoffs = json.loads(metadata["requested_cutoffs"])
        requested_latencies = json.loads(metadata["requested_latencies_ms"])
    except json.JSONDecodeError as exc:
        raise ValueError("invalid requested cutoff/latency JSON") from exc
    if (
        not isinstance(requested_cutoffs, list)
        or not requested_cutoffs
        or any(
            not isinstance(value, int)
            or isinstance(value, bool)
            or not 1 <= value < 300
            for value in requested_cutoffs
        )
    ):
        raise ValueError("requested_cutoffs must contain integers from 1 to 299")
    if (
        not isinstance(requested_latencies, list)
        or not requested_latencies
        or any(
            not isinstance(value, int)
            or isinstance(value, bool)
            or value < 0
            for value in requested_latencies
        )
    ):
        raise ValueError("requested_latencies_ms must contain non-negative integers")
    if metadata["requested_cutoffs"] != json.dumps(
        sorted(set(requested_cutoffs)), separators=(",", ":")
    ) or metadata["requested_latencies_ms"] != json.dumps(
        sorted(set(requested_latencies)), separators=(",", ":")
    ):
        raise ValueError("requested cutoff/latency metadata is not canonical")

    stake = _stake_csv_float(metadata["stake"], "stake")
    max_opening_offset_ms = _stake_csv_int(
        metadata["max_opening_offset_ms"],
        "max_opening_offset_ms",
        optional=True,
    )
    max_reference_age_ms = _stake_csv_int(
        metadata["max_reference_age_ms"],
        "max_reference_age_ms",
        optional=True,
    )
    if stake is None or stake <= 0:
        raise ValueError("stake must be positive")
    if max_opening_offset_ms is not None and max_opening_offset_ms < 0:
        raise ValueError("max_opening_offset_ms must be non-negative")
    if max_reference_age_ms is not None and max_reference_age_ms < 0:
        raise ValueError("max_reference_age_ms must be non-negative")

    parsed_rows = [
        LatencySweepRow(
            source_kind=raw["source_kind"],
            cutoff=_stake_csv_int(raw["cutoff"], "cutoff"),
            latency_ms=_stake_csv_int(raw["latency_ms"], "latency_ms"),
            eligible_at_latency=_stake_csv_int(
                raw["eligible_at_latency"], "eligible_at_latency"
            ),
            common_markets=_stake_csv_int(raw["common_markets"], "common_markets"),
            common_retention_rate=_stake_csv_float(
                raw["common_retention_rate"],
                "common_retention_rate",
                optional=True,
            ),
            mean_stake_utilization=(
                _stake_csv_float(
                    raw["mean_stake_utilization"],
                    "mean_stake_utilization",
                    optional=True,
                )
                if csv_schema_version >= 2
                else None
            ),
            stake_utilization_delta=(
                _stake_csv_float(
                    raw["stake_utilization_delta"],
                    "stake_utilization_delta",
                    optional=True,
                )
                if csv_schema_version >= 2
                else None
            ),
            stake_utilization_delta_ci_low=(
                _stake_csv_float(
                    raw["stake_utilization_delta_ci_low"],
                    "stake_utilization_delta_ci_low",
                    optional=True,
                )
                if csv_schema_version >= 2
                else None
            ),
            stake_utilization_delta_ci_high=(
                _stake_csv_float(
                    raw["stake_utilization_delta_ci_high"],
                    "stake_utilization_delta_ci_high",
                    optional=True,
                )
                if csv_schema_version >= 2
                else None
            ),
            minimum_stake_utilization_decline=(
                _stake_csv_float(
                    raw["minimum_stake_utilization_decline"],
                    "minimum_stake_utilization_decline",
                )
                if csv_schema_version >= 3
                else 0.0
            ),
            stake_utilization_decline_probability=(
                _stake_csv_float(
                    raw["stake_utilization_decline_probability"],
                    "stake_utilization_decline_probability",
                    optional=True,
                )
                if csv_schema_version >= 3
                else None
            ),
            entry_cost_per_share=_stake_csv_float(
                raw["entry_cost_per_share"], "entry_cost_per_share", optional=True
            ),
            entry_cost_delta_bps=_stake_csv_float(
                raw["entry_cost_delta_bps"], "entry_cost_delta_bps", optional=True
            ),
            entry_cost_delta_ci_low=_stake_csv_float(
                raw["entry_cost_delta_ci_low"],
                "entry_cost_delta_ci_low",
                optional=True,
            ),
            entry_cost_delta_ci_high=_stake_csv_float(
                raw["entry_cost_delta_ci_high"],
                "entry_cost_delta_ci_high",
                optional=True,
            ),
            minimum_entry_cost_increase_bps=_stake_csv_float(
                raw["minimum_entry_cost_increase_bps"],
                "minimum_entry_cost_increase_bps",
            ),
            entry_cost_increase_probability=_stake_csv_float(
                raw["entry_cost_increase_probability"],
                "entry_cost_increase_probability",
                optional=True,
            ),
            spent=_stake_csv_float(raw["spent"], "spent"),
            pnl=_stake_csv_float(raw["pnl"], "pnl"),
            roi=_stake_csv_float(raw["roi"], "roi", optional=True),
            baseline_latency_ms=_stake_csv_int(
                raw["baseline_latency_ms"], "baseline_latency_ms"
            ),
            roi_delta=_stake_csv_float(
                raw["roi_delta"], "roi_delta", optional=True
            ),
            roi_delta_ci_low=_stake_csv_float(
                raw["roi_delta_ci_low"], "roi_delta_ci_low", optional=True
            ),
            roi_delta_ci_high=_stake_csv_float(
                raw["roi_delta_ci_high"], "roi_delta_ci_high", optional=True
            ),
            minimum_roi_degradation=_stake_csv_float(
                raw["minimum_roi_degradation"], "minimum_roi_degradation"
            ),
            degradation_probability=_stake_csv_float(
                raw["degradation_probability"],
                "degradation_probability",
                optional=True,
            ),
            joint_harm_probability=(
                _stake_csv_float(
                    raw["joint_harm_probability"],
                    "joint_harm_probability",
                    optional=True,
                )
                if csv_schema_version >= 4
                else None
            ),
            bootstrap_samples=_stake_csv_int(
                raw["bootstrap_samples"], "bootstrap_samples"
            ),
            bootstrap_block_size=_stake_csv_int(
                raw["bootstrap_block_size"], "bootstrap_block_size"
            ),
            seed=_stake_csv_int(raw["seed"], "seed"),
        )
        for raw in raw_rows
    ]

    first = parsed_rows[0]
    expected_key: tuple[str, int, int] | None = None
    probability_fields = (
        "common_retention_rate",
        "stake_utilization_decline_probability",
        "entry_cost_increase_probability",
        "degradation_probability",
        "joint_harm_probability",
    )
    for row_number, row in enumerate(parsed_rows, start=2):
        key = (row.source_kind, row.cutoff, row.latency_ms)
        if not row.source_kind:
            raise ValueError(f"empty source_kind at row {row_number}")
        if row.cutoff not in requested_cutoffs or row.latency_ms not in requested_latencies:
            raise ValueError(f"row outside requested grid at row {row_number}")
        if expected_key is not None and key <= expected_key:
            raise ValueError(
                f"latency rows are not strictly sorted and unique at row {row_number}"
            )
        expected_key = key
        if row.eligible_at_latency < 0 or not 0 <= row.common_markets <= row.eligible_at_latency:
            raise ValueError(f"invalid market counts at row {row_number}")
        expected_retention = (
            None
            if row.eligible_at_latency == 0
            else row.common_markets / row.eligible_at_latency
        )
        if (
            expected_retention is None
            and row.common_retention_rate is not None
        ) or (
            expected_retention is not None
            and (
                row.common_retention_rate is None
                or not math.isclose(
                    row.common_retention_rate,
                    expected_retention,
                    rel_tol=1e-12,
                    abs_tol=1e-12,
                )
            )
        ):
            raise ValueError(f"invalid common_retention_rate at row {row_number}")
        for field in probability_fields:
            value = getattr(row, field)
            if value is not None and not 0 <= value <= 1:
                raise ValueError(f"invalid {field} at row {row_number}")
        if row.mean_stake_utilization is not None and not 0 <= row.mean_stake_utilization <= 1:
            raise ValueError(f"invalid mean_stake_utilization at row {row_number}")
        if not 0 <= row.minimum_stake_utilization_decline <= 1:
            raise ValueError(f"invalid stake-utilization hurdle at row {row_number}")
        if csv_schema_version >= 4 and (
            (row.common_markets == 0) != (row.joint_harm_probability is None)
        ):
            raise ValueError(f"invalid joint_harm_probability presence at row {row_number}")
        if row.spent < 0 or row.bootstrap_samples <= 0 or row.bootstrap_block_size <= 0:
            raise ValueError(f"invalid non-negative configuration at row {row_number}")
        if (
            row.minimum_roi_degradation < 0
            or row.minimum_entry_cost_increase_bps < 0
        ):
            raise ValueError(f"invalid economic hurdle at row {row_number}")
        if row.baseline_latency_ms != min(requested_latencies):
            raise ValueError(f"invalid baseline latency at row {row_number}")
        if (
            row.bootstrap_samples != first.bootstrap_samples
            or row.bootstrap_block_size != first.bootstrap_block_size
            or row.seed != first.seed
            or row.minimum_roi_degradation != first.minimum_roi_degradation
            or row.minimum_entry_cost_increase_bps
            != first.minimum_entry_cost_increase_bps
            or row.minimum_stake_utilization_decline
            != first.minimum_stake_utilization_decline
        ):
            raise ValueError(f"inconsistent experiment configuration at row {row_number}")
        for value, low, high, name in (
            (
                row.stake_utilization_delta,
                row.stake_utilization_delta_ci_low,
                row.stake_utilization_delta_ci_high,
                "stake-utilization interval",
            ),
            (
                row.entry_cost_delta_bps,
                row.entry_cost_delta_ci_low,
                row.entry_cost_delta_ci_high,
                "entry-cost interval",
            ),
            (row.roi_delta, row.roi_delta_ci_low, row.roi_delta_ci_high, "ROI interval"),
        ):
            interval_presence = (value is not None, low is not None, high is not None)
            if any(interval_presence) and not all(interval_presence):
                raise ValueError(f"incomplete {name} at row {row_number}")
            if all(interval_presence) and not low <= value <= high:
                raise ValueError(f"invalid {name} at row {row_number}")

    if {row.cutoff for row in parsed_rows} != set(requested_cutoffs) or {
        row.latency_ms for row in parsed_rows
    } != set(requested_latencies):
        raise ValueError("export rows do not cover the requested grid")
    calculated = latency_sweep_fingerprint(
        parsed_rows,
        software_version=metadata["software_version"],
        code_revision=metadata["code_revision"] or None,
        database_digest=database_digest,
        requested_cutoffs=requested_cutoffs,
        requested_latencies_ms=requested_latencies,
        stake=stake,
        max_opening_offset_ms=max_opening_offset_ms,
        max_reference_age_ms=max_reference_age_ms,
        bootstrap_samples=first.bootstrap_samples,
        bootstrap_block_size=first.bootstrap_block_size,
        seed=first.seed,
        minimum_roi_degradation=first.minimum_roi_degradation,
        minimum_entry_cost_increase_bps=first.minimum_entry_cost_increase_bps,
        minimum_stake_utilization_decline=(
            first.minimum_stake_utilization_decline
        ),
        schema_version=schema_version,
    )
    if not hmac.compare_digest(fingerprint, calculated):
        raise ValueError("analysis_fingerprint mismatch")

    database_verified = database_path is not None
    if database_path is not None:
        try:
            observed_database_digest = database_sha256(database_path)
        except OSError as exc:
            raise ValueError(f"cannot read database snapshot: {exc}") from exc
        if not hmac.compare_digest(database_digest, observed_database_digest):
            raise ValueError("database_sha256 mismatch")
    return fingerprint, database_verified


def verify_stake_sweep_csv(
    path: Path, *, database_path: Path | None = None
) -> tuple[str, bool]:
    """Verify a stake-sweep CSV fingerprint and optional database snapshot."""
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames == STAKE_SWEEP_FIELDS:
                csv_schema_version = STAKE_SWEEP_SCHEMA_VERSION
            elif reader.fieldnames == STAKE_SWEEP_V6_FIELDS:
                csv_schema_version = 6
            elif reader.fieldnames == STAKE_SWEEP_V5_FIELDS:
                csv_schema_version = 5
            elif reader.fieldnames == STAKE_SWEEP_V4_FIELDS:
                csv_schema_version = 4
            elif reader.fieldnames == STAKE_SWEEP_V3_FIELDS:
                csv_schema_version = 3
            elif reader.fieldnames == STAKE_SWEEP_V2_FIELDS:
                csv_schema_version = 2
            elif reader.fieldnames == STAKE_SWEEP_V1_FIELDS:
                csv_schema_version = 1
            else:
                raise ValueError("stake-sweep CSV schema mismatch")
            raw_rows = list(reader)
    except (OSError, UnicodeError, csv.Error) as exc:
        raise ValueError(f"cannot read stake-sweep CSV: {exc}") from exc
    if not raw_rows:
        raise ValueError("stake-sweep CSV has no result rows")

    metadata = {field: raw_rows[0][field] for field in STAKE_SWEEP_METADATA_FIELDS}
    for row_number, raw_row in enumerate(raw_rows[1:], start=3):
        if any(raw_row[field] != metadata[field] for field in STAKE_SWEEP_METADATA_FIELDS):
            raise ValueError(f"inconsistent provenance metadata at row {row_number}")

    schema_version = _stake_csv_int(metadata["schema_version"], "schema_version")
    if schema_version != csv_schema_version:
        raise ValueError(
            "stake-sweep schema_version does not match the CSV columns"
        )
    fingerprint = metadata["analysis_fingerprint"]
    if re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None:
        raise ValueError("invalid analysis_fingerprint")
    database_digest = metadata["database_sha256"]
    if re.fullmatch(r"[0-9a-f]{64}", database_digest) is None:
        raise ValueError("invalid database_sha256")

    try:
        requested_cutoffs = json.loads(metadata["requested_cutoffs"])
        requested_stakes = json.loads(metadata["requested_stakes"])
    except json.JSONDecodeError as exc:
        raise ValueError("invalid requested cutoff/stake JSON") from exc
    if (
        not isinstance(requested_cutoffs, list)
        or not requested_cutoffs
        or any(
            not isinstance(value, int) or isinstance(value, bool)
            for value in requested_cutoffs
        )
    ):
        raise ValueError("requested_cutoffs must be a non-empty integer list")
    if (
        not isinstance(requested_stakes, list)
        or not requested_stakes
        or any(
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(float(value))
            for value in requested_stakes
        )
    ):
        raise ValueError("requested_stakes must be a non-empty finite numeric list")
    if metadata["requested_cutoffs"] != json.dumps(
        sorted(set(requested_cutoffs)), separators=(",", ":")
    ) or metadata["requested_stakes"] != json.dumps(
        sorted(set(requested_stakes)), separators=(",", ":")
    ):
        raise ValueError("requested cutoff/stake metadata is not canonical")

    parsed_rows = [
        StakeSweepRow(
            source_kind=raw["source_kind"],
            cutoff=_stake_csv_int(raw["cutoff"], "cutoff"),
            stake=_stake_csv_float(raw["stake"], "stake"),
            eligible_at_stake=_stake_csv_int(
                raw["eligible_at_stake"], "eligible_at_stake"
            ),
            common_markets=_stake_csv_int(raw["common_markets"], "common_markets"),
            common_retention_rate=_stake_csv_float(
                raw["common_retention_rate"], "common_retention_rate", optional=True
            ),
            full_fill_rate=_stake_csv_float(
                raw["full_fill_rate"], "full_fill_rate", optional=True
            ),
            full_fill_rate_ci_low=(
                _stake_csv_float(
                    raw["full_fill_rate_ci_low"],
                    "full_fill_rate_ci_low",
                    optional=True,
                )
                if csv_schema_version >= 5
                else None
            ),
            full_fill_rate_ci_high=(
                _stake_csv_float(
                    raw["full_fill_rate_ci_high"],
                    "full_fill_rate_ci_high",
                    optional=True,
                )
                if csv_schema_version >= 5
                else None
            ),
            mean_stake_utilization=_stake_csv_float(
                raw["mean_stake_utilization"], "mean_stake_utilization", optional=True
            ),
            stake_utilization_delta=(
                _stake_csv_float(
                    raw["stake_utilization_delta"],
                    "stake_utilization_delta",
                    optional=True,
                )
                if csv_schema_version >= 6
                else None
            ),
            stake_utilization_delta_ci_low=(
                _stake_csv_float(
                    raw["stake_utilization_delta_ci_low"],
                    "stake_utilization_delta_ci_low",
                    optional=True,
                )
                if csv_schema_version >= 6
                else None
            ),
            stake_utilization_delta_ci_high=(
                _stake_csv_float(
                    raw["stake_utilization_delta_ci_high"],
                    "stake_utilization_delta_ci_high",
                    optional=True,
                )
                if csv_schema_version >= 6
                else None
            ),
            minimum_stake_utilization_decline=(
                _stake_csv_float(
                    raw["minimum_stake_utilization_decline"],
                    "minimum_stake_utilization_decline",
                )
                if csv_schema_version >= 7
                else 0.0
            ),
            stake_utilization_decline_probability=(
                _stake_csv_float(
                    raw["stake_utilization_decline_probability"],
                    "stake_utilization_decline_probability",
                    optional=True,
                )
                if csv_schema_version >= 7
                else None
            ),
            share_weighted_slippage_bps=_stake_csv_float(
                raw["share_weighted_slippage_bps"],
                "share_weighted_slippage_bps",
                optional=True,
            ),
            cost_weighted_fee_bps=_stake_csv_float(
                raw["cost_weighted_fee_bps"], "cost_weighted_fee_bps", optional=True
            ),
            all_in_cost_bps=(
                _stake_csv_float(
                    raw["all_in_cost_bps"], "all_in_cost_bps", optional=True
                )
                if csv_schema_version >= 2
                else None
            ),
            all_in_cost_delta_bps=(
                _stake_csv_float(
                    raw["all_in_cost_delta_bps"],
                    "all_in_cost_delta_bps",
                    optional=True,
                )
                if csv_schema_version >= 3
                else None
            ),
            all_in_cost_delta_ci_low=(
                _stake_csv_float(
                    raw["all_in_cost_delta_ci_low"],
                    "all_in_cost_delta_ci_low",
                    optional=True,
                )
                if csv_schema_version >= 3
                else None
            ),
            all_in_cost_delta_ci_high=(
                _stake_csv_float(
                    raw["all_in_cost_delta_ci_high"],
                    "all_in_cost_delta_ci_high",
                    optional=True,
                )
                if csv_schema_version >= 3
                else None
            ),
            minimum_all_in_cost_increase_bps=(
                _stake_csv_float(
                    raw["minimum_all_in_cost_increase_bps"],
                    "minimum_all_in_cost_increase_bps",
                )
                if csv_schema_version >= 4
                else 0.0
            ),
            all_in_cost_increase_probability=(
                _stake_csv_float(
                    raw["all_in_cost_increase_probability"],
                    "all_in_cost_increase_probability",
                    optional=True,
                )
                if csv_schema_version >= 4
                else None
            ),
            pnl=_stake_csv_float(raw["pnl"], "pnl"),
            roi=_stake_csv_float(raw["roi"], "roi", optional=True),
            baseline_stake=_stake_csv_float(raw["baseline_stake"], "baseline_stake"),
            roi_delta=_stake_csv_float(raw["roi_delta"], "roi_delta", optional=True),
            roi_delta_ci_low=_stake_csv_float(
                raw["roi_delta_ci_low"], "roi_delta_ci_low", optional=True
            ),
            roi_delta_ci_high=_stake_csv_float(
                raw["roi_delta_ci_high"], "roi_delta_ci_high", optional=True
            ),
            minimum_roi_degradation=_stake_csv_float(
                raw["minimum_roi_degradation"], "minimum_roi_degradation"
            ),
            degradation_probability=_stake_csv_float(
                raw["degradation_probability"],
                "degradation_probability",
                optional=True,
            ),
            bootstrap_samples=_stake_csv_int(
                raw["bootstrap_samples"], "bootstrap_samples"
            ),
            bootstrap_block_size=_stake_csv_int(
                raw["bootstrap_block_size"], "bootstrap_block_size"
            ),
            seed=_stake_csv_int(raw["seed"], "seed"),
        )
        for raw in raw_rows
    ]
    calculated = stake_sweep_fingerprint(
        parsed_rows,
        software_version=metadata["software_version"],
        code_revision=metadata["code_revision"] or None,
        database_digest=database_digest,
        requested_cutoffs=requested_cutoffs,
        requested_stakes=requested_stakes,
        execution_latency_ms=_stake_csv_int(
            metadata["execution_latency_ms"], "execution_latency_ms"
        ),
        max_opening_offset_ms=_stake_csv_int(
            metadata["max_opening_offset_ms"],
            "max_opening_offset_ms",
            optional=True,
        ),
        max_reference_age_ms=_stake_csv_int(
            metadata["max_reference_age_ms"],
            "max_reference_age_ms",
            optional=True,
        ),
        schema_version=csv_schema_version,
    )
    if any(
        value is not None and value < 0
        for row in parsed_rows
        for value in (
            row.share_weighted_slippage_bps,
            row.cost_weighted_fee_bps,
            row.all_in_cost_bps,
        )
    ):
        raise ValueError("stake-sweep execution costs must be non-negative")
    for row in parsed_rows:
        utilization_delta_interval = (
            row.stake_utilization_delta,
            row.stake_utilization_delta_ci_low,
            row.stake_utilization_delta_ci_high,
        )
        if csv_schema_version >= 6 and (
            any(value is None for value in utilization_delta_interval)
            != (row.mean_stake_utilization is None)
        ):
            raise ValueError("incomplete stake-sweep utilization delta interval")
        if all(value is not None for value in utilization_delta_interval) and not (
            row.stake_utilization_delta_ci_low
            <= row.stake_utilization_delta
            <= row.stake_utilization_delta_ci_high
        ):
            raise ValueError("invalid stake-sweep utilization delta interval")
        if not 0 <= row.minimum_stake_utilization_decline <= 1:
            raise ValueError("stake-sweep utilization decline hurdle must be in [0, 1]")
        if row.stake_utilization_decline_probability is not None and not (
            0 <= row.stake_utilization_decline_probability <= 1
        ):
            raise ValueError("invalid stake-sweep utilization decline probability")
        if csv_schema_version >= 7 and (
            (row.mean_stake_utilization is None)
            != (row.stake_utilization_decline_probability is None)
        ):
            raise ValueError("incomplete stake-sweep utilization decline probability")
        full_fill_interval = (
            row.full_fill_rate,
            row.full_fill_rate_ci_low,
            row.full_fill_rate_ci_high,
        )
        if csv_schema_version >= 5 and (
            (row.full_fill_rate is None and any(
                value is not None for value in full_fill_interval[1:]
            ))
            or (
                row.full_fill_rate is not None
                and (
                    row.full_fill_rate_ci_low is None
                    or row.full_fill_rate_ci_high is None
                    or not (
                        0
                        <= row.full_fill_rate_ci_low
                        <= row.full_fill_rate
                        <= row.full_fill_rate_ci_high
                        <= 1
                    )
                )
            )
        ):
            raise ValueError("invalid stake-sweep full-fill interval")
        delta_interval = (
            row.all_in_cost_delta_bps,
            row.all_in_cost_delta_ci_low,
            row.all_in_cost_delta_ci_high,
        )
        if any(value is not None for value in delta_interval) and (
            any(value is None for value in delta_interval)
            or not (
                row.all_in_cost_delta_ci_low
                <= row.all_in_cost_delta_bps
                <= row.all_in_cost_delta_ci_high
            )
        ):
            raise ValueError("invalid stake-sweep all-in cost delta interval")
        if row.minimum_all_in_cost_increase_bps < 0:
            raise ValueError("stake-sweep all-in cost hurdle must be non-negative")
        if row.all_in_cost_increase_probability is not None and not (
            0 <= row.all_in_cost_increase_probability <= 1
        ):
            raise ValueError("invalid stake-sweep all-in cost increase probability")
    if not hmac.compare_digest(fingerprint, calculated):
        raise ValueError("analysis_fingerprint mismatch")

    database_verified = False
    if database_path is not None:
        try:
            actual_database_digest = database_sha256(database_path)
        except OSError as exc:
            raise ValueError(f"cannot read database snapshot: {exc}") from exc
        if not hmac.compare_digest(database_digest, actual_database_digest):
            raise ValueError("database_sha256 mismatch")
        database_verified = True
    return fingerprint, database_verified


def detect_code_revision(root: Path | None = None) -> str | None:
    """Return Git HEAD with a dirty suffix, or None when provenance is unavailable."""
    repository_root = root or Path(__file__).resolve().parents[2]
    try:
        revision_result = subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=repository_root,
            capture_output=True,
            text=True,
            check=False,
            timeout=2,
        )
        status_result = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=repository_root,
            capture_output=True,
            text=True,
            check=False,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    revision = revision_result.stdout.strip().lower()
    if (
        revision_result.returncode != 0
        or status_result.returncode != 0
        or re.fullmatch(r"[0-9a-f]{40}", revision) is None
    ):
        return None
    return f"{revision}-dirty" if status_result.stdout.strip() else revision


def analysis_fingerprint(
    *,
    software_version: str,
    database_digest: str,
    parameters: dict[str, Any],
    candidate_cutoffs: tuple[int, ...],
    code_revision: str | None = None,
    artifacts: dict[str, str] | None = None,
) -> str:
    """Hash canonical experiment inputs for comparison across deterministic exports."""
    payload = {
        "manifest_schema_version": MANIFEST_SCHEMA_VERSION,
        "software_version": software_version,
        "database_sha256": database_digest,
        "parameters": parameters,
        "candidate_cutoffs": list(candidate_cutoffs),
        "code_revision": code_revision,
        "artifacts": artifacts or {},
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def verify_walk_forward_manifest(
    manifest_path: Path, *, database_path: Path | None = None
) -> tuple[str, bool]:
    """Verify manifest fingerprint and optionally the referenced database snapshot."""
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read manifest: {exc}") from exc
    if not isinstance(manifest, dict):
        raise TypeError("manifest root must be a JSON object")
    required = {
        "schema_version",
        "analysis_fingerprint",
        "software_version",
        "code_revision",
        "database_sha256",
        "parameters",
        "candidate_cutoffs",
        "files",
        "artifacts",
    }
    missing = sorted(required - manifest.keys())
    if missing:
        raise ValueError(f"manifest missing required fields: {', '.join(missing)}")
    if manifest["schema_version"] != MANIFEST_SCHEMA_VERSION:
        raise ValueError(
            "unsupported manifest schema: "
            f"expected {MANIFEST_SCHEMA_VERSION}, got {manifest['schema_version']}"
        )
    fingerprint = manifest["analysis_fingerprint"]
    software_version = manifest["software_version"]
    code_revision = manifest["code_revision"]
    database_digest = manifest["database_sha256"]
    parameters = manifest["parameters"]
    candidate_cutoffs = manifest["candidate_cutoffs"]
    files = manifest["files"]
    artifacts = manifest["artifacts"]
    if not isinstance(fingerprint, str) or re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None:
        raise ValueError("analysis_fingerprint must be 64 lowercase hexadecimal characters")
    if not isinstance(software_version, str):
        raise TypeError("software_version must be a string")
    if code_revision is not None and not isinstance(code_revision, str):
        raise TypeError("code_revision must be a string or null")
    if not isinstance(database_digest, str) or re.fullmatch(r"[0-9a-f]{64}", database_digest) is None:
        raise ValueError("database_sha256 must be 64 lowercase hexadecimal characters")
    if not isinstance(parameters, dict):
        raise TypeError("parameters must be a JSON object")
    if not isinstance(candidate_cutoffs, list) or not all(
        isinstance(cutoff, int) and not isinstance(cutoff, bool)
        for cutoff in candidate_cutoffs
    ):
        raise TypeError("candidate_cutoffs must be an integer list")
    if (
        not isinstance(files, dict)
        or set(files) != {"chart", "folds", "influence", "loo"}
        or not all(isinstance(name, str) for name in files.values())
    ):
        raise TypeError(
            "files must map chart, folds, influence, and loo to filenames"
        )
    expected_artifact_names = set(files.values())
    if (
        not isinstance(artifacts, dict)
        or set(artifacts) != expected_artifact_names
        or not all(
            isinstance(digest, str)
            and re.fullmatch(r"[0-9a-f]{64}", digest) is not None
            for digest in artifacts.values()
        )
    ):
        raise ValueError("artifacts must map exported filenames to SHA-256 digests")
    if any(
        not name or Path(name).name != name or name in {".", ".."}
        for name in expected_artifact_names
    ):
        raise ValueError("artifact paths must be plain filenames")
    try:
        expected = analysis_fingerprint(
            software_version=software_version,
            database_digest=database_digest,
            parameters=parameters,
            candidate_cutoffs=tuple(candidate_cutoffs),
            code_revision=code_revision,
            artifacts=artifacts,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(f"manifest fingerprint inputs are not canonical JSON: {exc}") from exc
    if not hmac.compare_digest(fingerprint, expected):
        raise ValueError("analysis_fingerprint mismatch")
    for name, recorded_digest in artifacts.items():
        artifact_path = manifest_path.parent / name
        if artifact_path.is_symlink():
            raise ValueError(f"artifact must not be a symbolic link: {name}")
        try:
            observed_digest = file_sha256(artifact_path)
        except OSError as exc:
            raise ValueError(f"cannot read artifact {name}: {exc}") from exc
        if not hmac.compare_digest(recorded_digest, observed_digest):
            raise ValueError(f"artifact SHA-256 mismatch: {name}")
    database_verified = database_path is not None
    if database_path is not None:
        try:
            observed_digest = database_sha256(database_path)
        except OSError as exc:
            raise ValueError(f"cannot read database snapshot: {exc}") from exc
        if not hmac.compare_digest(database_digest, observed_digest):
            raise ValueError("database_sha256 mismatch")
    return fingerprint, database_verified


def _format_number(value: float) -> str:
    return f"{value:.2f}"


def _format_utc_timestamp(epoch_seconds: int) -> str:
    return datetime.fromtimestamp(epoch_seconds, tz=UTC).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def _selection_context(fold: WalkForwardFold) -> str:
    if (
        fold.runner_up_cutoff is None
        or fold.runner_up_train_roi is None
        or fold.selection_margin is None
    ):
        return f"training ROI {fold.train_roi:.2%}, runner-up n/a, selection margin n/a"
    return (
        f"training ROI {fold.train_roi:.2%}, runner-up cutoff "
        f"{fold.runner_up_cutoff}s at {fold.runner_up_train_roi:.2%}, selection margin "
        f"{fold.selection_margin:.2%}"
    )


def _selection_data_attributes(fold: WalkForwardFold) -> str:
    attributes = [f'data-train-roi="{fold.train_roi:.12g}"']
    if (
        fold.runner_up_cutoff is None
        or fold.runner_up_train_roi is None
        or fold.selection_margin is None
    ):
        attributes.extend(
            [
                'data-runner-up-cutoff="n/a"',
                'data-runner-up-train-roi="n/a"',
                'data-selection-margin="n/a"',
            ]
        )
    else:
        attributes.extend(
            [
                f'data-runner-up-cutoff="{fold.runner_up_cutoff}"',
                f'data-runner-up-train-roi="{fold.runner_up_train_roi:.12g}"',
                f'data-selection-margin="{fold.selection_margin:.12g}"',
            ]
        )
    return " ".join(attributes)


def write_calibration_chart(rows: list[CalibrationBin], path: Path) -> Path:
    """Render a deterministic execution-price reliability diagram."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(
        rows, key=lambda row: (row.source_kind, row.cutoff, row.bin_index)
    )
    title = "Execution-price reliability by fixed probability bin"
    description = (
        "Mean paper-trading fill probability versus realized hit rate. The diagonal "
        "is ideal calibration; marker area increases with observed market count."
    )
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{CHART_WIDTH}" '
            f'height="{CALIBRATION_CHART_HEIGHT}" viewBox="0 0 {CHART_WIDTH} '
            f'{CALIBRATION_CHART_HEIGHT}" role="img" '
            'aria-labelledby="calibration-title calibration-desc">'
        ),
        f'<title id="calibration-title">{escape(title)}</title>',
        f'<desc id="calibration-desc">{escape(description)}</desc>',
        '<rect width="100%" height="100%" fill="#FFFFFF"/>',
        (
            '<text x="60" y="43" font-family="sans-serif" font-size="23" '
            f'font-weight="700" fill="#17202A">{escape(title)}</text>'
        ),
        (
            '<text x="60" y="69" font-family="sans-serif" font-size="12" '
            f'fill="#566573">{escape(description)}</text>'
        ),
    ]
    if not ordered:
        lines.extend(
            [
                (
                    '<rect x="60" y="110" width="840" height="430" rx="8" '
                    'fill="#F7F9F9" stroke="#CCD1D1"/>'
                ),
                (
                    '<text x="480" y="310" text-anchor="middle" '
                    'font-family="sans-serif" font-size="18" fill="#566573">'
                    "No observed calibration bins</text>"
                ),
                (
                    '<text x="480" y="340" text-anchor="middle" '
                    'font-family="sans-serif" font-size="13" fill="#7B7D7D">'
                    "No outcomes or probabilities were imputed.</text>"
                ),
                "</svg>",
            ]
        )
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    plot_left, plot_right = 110.0, 620.0
    plot_top, plot_bottom = 110.0, 560.0

    def x_position(value: float) -> float:
        return plot_left + value * (plot_right - plot_left)

    def y_position(value: float) -> float:
        return plot_bottom - value * (plot_bottom - plot_top)

    for tick_index in range(6):
        value = tick_index / 5
        x_value, y_value = x_position(value), y_position(value)
        lines.extend(
            [
                (
                    f'<line x1="{x_value:.2f}" y1="{plot_top:.2f}" '
                    f'x2="{x_value:.2f}" y2="{plot_bottom:.2f}" '
                    'stroke="#E5E7E9" stroke-width="1"/>'
                ),
                (
                    f'<line x1="{plot_left:.2f}" y1="{y_value:.2f}" '
                    f'x2="{plot_right:.2f}" y2="{y_value:.2f}" '
                    'stroke="#E5E7E9" stroke-width="1"/>'
                ),
                (
                    f'<text x="{x_value:.2f}" y="{plot_bottom + 22:.2f}" '
                    'text-anchor="middle" font-family="sans-serif" font-size="11" '
                    f'fill="#566573">{value:.1f}</text>'
                ),
                (
                    f'<text x="{plot_left - 12:.2f}" y="{y_value + 4:.2f}" '
                    'text-anchor="end" font-family="sans-serif" font-size="11" '
                    f'fill="#566573">{value:.1f}</text>'
                ),
            ]
        )
    lines.extend(
        [
            (
                f'<line x1="{plot_left:.2f}" y1="{plot_bottom:.2f}" '
                f'x2="{plot_right:.2f}" y2="{plot_top:.2f}" '
                'stroke="#5D6D7E" stroke-width="1.5" stroke-dasharray="6 4"/>'
            ),
            (
                f'<line x1="{plot_left:.2f}" y1="{plot_top:.2f}" '
                f'x2="{plot_left:.2f}" y2="{plot_bottom:.2f}" '
                'stroke="#34495E" stroke-width="1.5"/>'
            ),
            (
                f'<line x1="{plot_left:.2f}" y1="{plot_bottom:.2f}" '
                f'x2="{plot_right:.2f}" y2="{plot_bottom:.2f}" '
                'stroke="#34495E" stroke-width="1.5"/>'
            ),
            (
                '<text x="365" y="614" text-anchor="middle" '
                'font-family="sans-serif" font-size="13" fill="#34495E">'
                "Mean execution-implied probability</text>"
            ),
            (
                '<text x="25" y="335" text-anchor="middle" '
                'font-family="sans-serif" font-size="13" fill="#34495E" '
                'transform="rotate(-90 25 335)">Realized hit rate</text>'
            ),
        ]
    )
    groups: dict[tuple[str, int], list[CalibrationBin]] = {}
    for row in ordered:
        groups.setdefault((row.source_kind, row.cutoff), []).append(row)
    for group_index, (key, group_rows) in enumerate(sorted(groups.items())):
        source_kind, cutoff = key
        color = CUTOFF_COLORS[group_index % len(CUTOFF_COLORS)]
        legend_y = 125 + group_index * 24
        lines.extend(
            [
                (
                    f'<circle cx="674" cy="{legend_y}" r="5" fill="{color}"/>'
                ),
                (
                    f'<text x="687" y="{legend_y + 4}" font-family="sans-serif" '
                    'font-size="12" fill="#34495E">'
                    f"{escape(source_kind)} · {cutoff}s</text>"
                ),
            ]
        )
        points = " ".join(
            f"{x_position(row.mean_implied_probability):.2f},"
            f"{y_position(row.realized_hit_rate):.2f}"
            for row in group_rows
        )
        lines.append(
            f'<polyline points="{points}" fill="none" stroke="{color}" '
            'stroke-width="1.5" stroke-opacity="0.55"/>'
        )
        for row in group_rows:
            x_value = x_position(row.mean_implied_probability)
            y_value = y_position(row.realized_hit_rate)
            interval_low_y = y_position(row.realized_hit_rate_ci_low)
            interval_high_y = y_position(row.realized_hit_rate_ci_high)
            radius = min(13.0, 4.0 + math.sqrt(row.trades))
            right_bracket = "]" if row.bin_index == row.bin_count - 1 else ")"
            bin_label = (
                f"[{row.lower_probability:.2f}, {row.upper_probability:.2f}"
                f"{right_bracket}"
            )
            tooltip = (
                f"{source_kind} cutoff {cutoff}s; bin {bin_label}; markets "
                f"{row.trades}; mean fill probability "
                f"{row.mean_implied_probability:.1%}; realized hit "
                f"{row.realized_hit_rate:.1%}; Wilson 95% interval "
                f"[{row.realized_hit_rate_ci_low:.1%}, "
                f"{row.realized_hit_rate_ci_high:.1%}]; "
                f"gap {row.calibration_gap:.1%}; "
                f"Brier {row.brier_score:.3f}; "
                f"all-in cost {row.all_in_cost_bps:.1f} bps"
            )
            lines.extend(
                [
                    (
                        f'<g data-source-kind="{escape(source_kind)}" '
                        f'data-cutoff="{cutoff}" data-bin-index="{row.bin_index}" '
                        f'data-trades="{row.trades}" '
                        f'data-mean-fill-p="{row.mean_implied_probability:.12g}" '
                        f'data-realized-hit="{row.realized_hit_rate:.12g}" '
                        f'data-hit-ci-low="{row.realized_hit_rate_ci_low:.12g}" '
                        f'data-hit-ci-high="{row.realized_hit_rate_ci_high:.12g}" '
                        f'data-all-in-bps="{row.all_in_cost_bps:.12g}">'
                    ),
                    f"<title>{escape(tooltip)}</title>",
                    (
                        f'<line x1="{x_value:.2f}" y1="{interval_high_y:.2f}" '
                        f'x2="{x_value:.2f}" y2="{interval_low_y:.2f}" '
                        f'stroke="{color}" stroke-width="2" stroke-opacity="0.8"/>'
                    ),
                    (
                        f'<circle cx="{x_value:.2f}" cy="{y_value:.2f}" '
                        f'r="{radius:.2f}" fill="{color}" fill-opacity="0.78" '
                        'stroke="#FFFFFF" stroke-width="1.5"/>'
                    ),
                    "</g>",
                ]
            )
    lines.extend(
        [
            (
                '<text x="60" y="653" font-family="sans-serif" font-size="11" '
                'fill="#7B7D7D">Fixed ten-bin, market-weighted paper-trading '
                "diagnostic; sparse bins are descriptive, not significance tests.</text>"
            ),
            "</svg>",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_calibration_csv(
    rows: list[CalibrationBin],
    path: Path,
    *,
    software_version: str,
    code_revision: str | None,
    database_digest: str,
    requested_cutoffs: list[int],
    stake: float,
    execution_latency_ms: int,
    max_opening_offset_ms: int | None,
    max_reference_age_ms: int | None,
) -> Path:
    """Write deterministic fixed-bin diagnostics with aggregate provenance."""
    if re.fullmatch(r"[0-9a-f]{64}", database_digest) is None:
        raise ValueError("database_digest must be 64 lowercase hex characters")
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(
        rows, key=lambda row: (row.source_kind, row.cutoff, row.bin_index)
    )
    metadata: dict[str, Any] = {
        "schema_version": CALIBRATION_SCHEMA_VERSION,
        "software_version": software_version,
        "code_revision": code_revision or "",
        "database_sha256": database_digest,
        "requested_cutoffs": json.dumps(
            sorted(set(requested_cutoffs)), separators=(",", ":")
        ),
        "stake": format(stake, ".17g"),
        "execution_latency_ms": execution_latency_ms,
        "max_opening_offset_ms": (
            "" if max_opening_offset_ms is None else max_opening_offset_ms
        ),
        "max_reference_age_ms": (
            "" if max_reference_age_ms is None else max_reference_age_ms
        ),
    }
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CALIBRATION_FIELDS)
        writer.writeheader()
        for row in ordered:
            raw = asdict(row)
            exported = metadata.copy()
            exported.update(
                {
                    field: (
                        format(raw[field], ".17g")
                        if isinstance(raw[field], float)
                        else raw[field]
                    )
                    for field in CALIBRATION_FIELDS
                    if field not in metadata
                }
            )
            writer.writerow(exported)
    manifest = {
        "schema_version": CALIBRATION_MANIFEST_SCHEMA_VERSION,
        "artifact": {
            "format": "calibration_csv",
            "rows": len(ordered),
            "sha256": file_sha256(path),
        },
        "software_version": software_version,
        "code_revision": code_revision,
        "database_sha256": database_digest,
        "parameters": {
            "requested_cutoffs": sorted(set(requested_cutoffs)),
            "stake": stake,
            "execution_latency_ms": execution_latency_ms,
            "max_opening_offset_ms": max_opening_offset_ms,
            "max_reference_age_ms": max_reference_age_ms,
        },
    }
    manifest_path = path.with_suffix(path.suffix + ".manifest.json")
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path


def verify_calibration_export(
    path: Path, *, database_path: Path | None = None
) -> tuple[int, bool]:
    """Verify calibration CSV integrity, provenance, and optional database bytes."""
    manifest_path = path.with_suffix(path.suffix + ".manifest.json")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read calibration manifest: {exc}") from exc
    if not isinstance(manifest, dict):
        raise TypeError("calibration manifest root must be a JSON object")
    required = {
        "schema_version",
        "artifact",
        "software_version",
        "code_revision",
        "database_sha256",
        "parameters",
    }
    missing = sorted(required - manifest.keys())
    if missing:
        raise ValueError(
            f"calibration manifest missing required fields: {', '.join(missing)}"
        )
    if manifest["schema_version"] != CALIBRATION_MANIFEST_SCHEMA_VERSION:
        raise ValueError(
            "unsupported calibration manifest schema_version "
            f"{manifest['schema_version']}"
        )
    artifact = manifest["artifact"]
    parameters = manifest["parameters"]
    if not isinstance(artifact, dict) or set(artifact) != {"format", "rows", "sha256"}:
        raise TypeError("artifact must contain format, rows, and sha256")
    if artifact["format"] != "calibration_csv":
        raise ValueError("unsupported calibration artifact format")
    row_count = artifact["rows"]
    if not isinstance(row_count, int) or isinstance(row_count, bool) or row_count < 0:
        raise ValueError("artifact rows must be a non-negative integer")
    csv_digest = artifact["sha256"]
    if not isinstance(csv_digest, str) or re.fullmatch(r"[0-9a-f]{64}", csv_digest) is None:
        raise ValueError("artifact sha256 must be 64 lowercase hexadecimal characters")
    software_version = manifest["software_version"]
    code_revision = manifest["code_revision"]
    database_digest = manifest["database_sha256"]
    if not isinstance(software_version, str):
        raise TypeError("software_version must be a string")
    if code_revision is not None and not isinstance(code_revision, str):
        raise TypeError("code_revision must be a string or null")
    if not isinstance(database_digest, str) or re.fullmatch(
        r"[0-9a-f]{64}", database_digest
    ) is None:
        raise ValueError("database_sha256 must be 64 lowercase hexadecimal characters")
    parameter_fields = {
        "requested_cutoffs",
        "stake",
        "execution_latency_ms",
        "max_opening_offset_ms",
        "max_reference_age_ms",
    }
    if not isinstance(parameters, dict) or set(parameters) != parameter_fields:
        raise TypeError("parameters must contain the calibration experiment settings")
    requested_cutoffs = parameters["requested_cutoffs"]
    if (
        not isinstance(requested_cutoffs, list)
        or not requested_cutoffs
        or any(
            not isinstance(value, int) or isinstance(value, bool) or value <= 0
            for value in requested_cutoffs
        )
        or requested_cutoffs != sorted(set(requested_cutoffs))
    ):
        raise ValueError("requested_cutoffs must be a canonical positive integer list")
    stake = parameters["stake"]
    if (
        not isinstance(stake, (int, float))
        or isinstance(stake, bool)
        or not math.isfinite(float(stake))
        or stake <= 0
    ):
        raise ValueError("stake must be a positive finite number")
    latency = parameters["execution_latency_ms"]
    if not isinstance(latency, int) or isinstance(latency, bool) or latency < 0:
        raise ValueError("execution_latency_ms must be a non-negative integer")
    for field in ("max_opening_offset_ms", "max_reference_age_ms"):
        value = parameters[field]
        if value is not None and (
            not isinstance(value, int) or isinstance(value, bool) or value < 0
        ):
            raise ValueError(f"{field} must be a non-negative integer or null")
    if path.is_symlink():
        raise ValueError("calibration CSV must not be a symbolic link")
    try:
        observed_digest = file_sha256(path)
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames == CALIBRATION_FIELDS:
                csv_schema_version = CALIBRATION_SCHEMA_VERSION
            elif reader.fieldnames == CALIBRATION_V2_FIELDS:
                csv_schema_version = 2
            elif reader.fieldnames == CALIBRATION_V1_FIELDS:
                csv_schema_version = 1
            else:
                raise ValueError("calibration CSV schema mismatch")
            raw_rows = list(reader)
    except (OSError, UnicodeError, csv.Error) as exc:
        raise ValueError(f"cannot read calibration CSV: {exc}") from exc
    if not hmac.compare_digest(csv_digest, observed_digest):
        raise ValueError("calibration CSV SHA-256 mismatch")
    if len(raw_rows) != row_count:
        raise ValueError("calibration CSV row count mismatch")
    expected_metadata = {
        "schema_version": str(csv_schema_version),
        "software_version": software_version,
        "code_revision": code_revision or "",
        "database_sha256": database_digest,
        "requested_cutoffs": json.dumps(
            requested_cutoffs, separators=(",", ":")
        ),
        "stake": format(float(stake), ".17g"),
        "execution_latency_ms": str(latency),
        "max_opening_offset_ms": (
            "" if parameters["max_opening_offset_ms"] is None
            else str(parameters["max_opening_offset_ms"])
        ),
        "max_reference_age_ms": (
            "" if parameters["max_reference_age_ms"] is None
            else str(parameters["max_reference_age_ms"])
        ),
    }
    for row_number, raw_row in enumerate(raw_rows, start=2):
        if any(raw_row[field] != value for field, value in expected_metadata.items()):
            raise ValueError(f"inconsistent calibration provenance at row {row_number}")
    previous_key: tuple[str, int, int] | None = None
    for row_number, raw_row in enumerate(raw_rows, start=2):
        source_kind = raw_row["source_kind"]
        cutoff = _stake_csv_int(raw_row["cutoff"], "cutoff")
        bin_index = _stake_csv_int(raw_row["bin_index"], "bin_index")
        bin_count = _stake_csv_int(raw_row["bin_count"], "bin_count")
        trades = _stake_csv_int(raw_row["trades"], "trades")
        if not source_kind:
            raise ValueError(f"empty source_kind at row {row_number}")
        if cutoff <= 0 or bin_count <= 0 or not 0 <= bin_index < bin_count:
            raise ValueError(f"invalid calibration bin coordinates at row {row_number}")
        if trades <= 0:
            raise ValueError(f"trades must be positive at row {row_number}")
        lower_probability = _stake_csv_float(
            raw_row["lower_probability"], "lower_probability"
        )
        upper_probability = _stake_csv_float(
            raw_row["upper_probability"], "upper_probability"
        )
        mean_probability = _stake_csv_float(
            raw_row["mean_implied_probability"], "mean_implied_probability"
        )
        hit_rate = _stake_csv_float(
            raw_row["realized_hit_rate"], "realized_hit_rate"
        )
        calibration_gap = _stake_csv_float(
            raw_row["calibration_gap"], "calibration_gap"
        )
        brier_score = _stake_csv_float(raw_row["brier_score"], "brier_score")
        slippage_bps = _stake_csv_float(
            raw_row["share_weighted_slippage_bps"],
            "share_weighted_slippage_bps",
        )
        fee_bps = _stake_csv_float(
            raw_row["cost_weighted_fee_bps"], "cost_weighted_fee_bps"
        )
        all_in_bps = (
            _stake_csv_float(raw_row["all_in_cost_bps"], "all_in_cost_bps")
            if csv_schema_version >= 3
            else None
        )
        if not math.isclose(
            lower_probability, bin_index / bin_count, abs_tol=1e-12
        ) or not math.isclose(
            upper_probability, (bin_index + 1) / bin_count, abs_tol=1e-12
        ):
            raise ValueError(f"calibration bin boundaries are inconsistent at row {row_number}")
        if not lower_probability <= mean_probability <= upper_probability:
            raise ValueError(f"mean probability falls outside its bin at row {row_number}")
        if not 0 <= hit_rate <= 1 or not 0 <= brier_score <= 1:
            raise ValueError(f"calibration metric outside [0,1] at row {row_number}")
        if not math.isclose(
            calibration_gap, hit_rate - mean_probability, abs_tol=1e-12
        ):
            raise ValueError(f"calibration_gap is inconsistent at row {row_number}")
        if slippage_bps < 0 or fee_bps < 0 or (
            all_in_bps is not None and all_in_bps < 0
        ):
            raise ValueError(f"execution cost must be non-negative at row {row_number}")
        if csv_schema_version >= 2:
            hit_ci_low = _stake_csv_float(
                raw_row["realized_hit_rate_ci_low"],
                "realized_hit_rate_ci_low",
            )
            hit_ci_high = _stake_csv_float(
                raw_row["realized_hit_rate_ci_high"],
                "realized_hit_rate_ci_high",
            )
            if not 0 <= hit_ci_low <= hit_rate <= hit_ci_high <= 1:
                raise ValueError(f"invalid hit-rate interval at row {row_number}")
        key = (source_kind, cutoff, bin_index)
        if previous_key is not None and key <= previous_key:
            raise ValueError(
                f"calibration rows are not strictly sorted and unique at row {row_number}"
            )
        previous_key = key
    database_verified = database_path is not None
    if database_path is not None:
        try:
            observed_database_digest = database_sha256(database_path)
        except OSError as exc:
            raise ValueError(f"cannot read database snapshot: {exc}") from exc
        if not hmac.compare_digest(database_digest, observed_database_digest):
            raise ValueError("database_sha256 mismatch")
    return row_count, database_verified


def write_latency_sweep_chart(
    rows: list[LatencySweepRow],
    path: Path,
    *,
    analysis_fingerprint: str | None = None,
) -> Path:
    """Render deterministic paired ROI effects across execution latencies."""
    if analysis_fingerprint is not None and re.fullmatch(
        r"[0-9a-f]{64}", analysis_fingerprint
    ) is None:
        raise ValueError("analysis_fingerprint must be 64 lowercase hex characters")
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(rows, key=lambda row: (row.source_kind, row.cutoff, row.latency_ms))
    plottable = [row for row in ordered if row.roi_delta is not None]
    title = "Execution-latency sensitivity on common market support"
    description = (
        "ROI change versus the minimum predeclared latency. Vertical bars are paired "
        "95% circular moving-block bootstrap intervals; all values are paper-trading."
    )
    fingerprint = analysis_fingerprint or "not_recorded"
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{CHART_WIDTH}" '
            f'height="{STAKE_CHART_HEIGHT}" viewBox="0 0 {CHART_WIDTH} '
            f'{STAKE_CHART_HEIGHT}" role="img" '
            f'data-analysis-fingerprint="{fingerprint}" '
            'aria-labelledby="latency-title latency-desc">'
        ),
        f'<title id="latency-title">{escape(title)}</title>',
        f'<desc id="latency-desc">{escape(description)}</desc>',
        '<rect width="100%" height="100%" fill="#FFFFFF"/>',
        (
            '<text x="60" y="42" font-family="sans-serif" font-size="23" '
            f'font-weight="700" fill="#17202A">{escape(title)}</text>'
        ),
        (
            '<text x="60" y="68" font-family="sans-serif" font-size="12" '
            f'fill="#566573">{escape(description)}</text>'
        ),
    ]
    if not plottable:
        lines.extend(
            [
                (
                    '<rect x="60" y="110" width="840" height="360" rx="8" '
                    'fill="#F7F9F9" stroke="#CCD1D1"/>'
                ),
                (
                    '<text x="480" y="275" text-anchor="middle" '
                    'font-family="sans-serif" font-size="18" fill="#566573">'
                    "No paired latency effects available</text>"
                ),
                (
                    '<text x="480" y="306" text-anchor="middle" '
                    'font-family="sans-serif" font-size="13" fill="#7B7D7D">'
                    "No result values were imputed.</text>"
                ),
                "</svg>",
            ]
        )
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    groups: dict[tuple[str, int], list[LatencySweepRow]] = {}
    for row in plottable:
        groups.setdefault((row.source_kind, row.cutoff), []).append(row)
    group_keys = sorted(groups)
    latencies = sorted({row.latency_ms for row in plottable})
    plot_left, plot_right = 100.0, 900.0
    plot_top, plot_bottom = 145.0, 500.0
    if len(latencies) == 1:
        x_positions = {latencies[0]: (plot_left + plot_right) / 2}
    else:
        x_positions = {
            latency: plot_left
            + index * (plot_right - plot_left) / (len(latencies) - 1)
            for index, latency in enumerate(latencies)
        }
    y_values = [0.0]
    for row in plottable:
        y_values.append(row.roi_delta * 10_000)
        if row.roi_delta_ci_low is not None:
            y_values.append(row.roi_delta_ci_low * 10_000)
        if row.roi_delta_ci_high is not None:
            y_values.append(row.roi_delta_ci_high * 10_000)
    raw_min, raw_max = min(y_values), max(y_values)
    span = max(raw_max - raw_min, 10.0)
    y_min, y_max = raw_min - span * 0.12, raw_max + span * 0.12

    def y_position(value: float) -> float:
        return plot_bottom - (value - y_min) * (plot_bottom - plot_top) / (y_max - y_min)

    for tick_index in range(5):
        tick_value = y_max - tick_index * (y_max - y_min) / 4
        tick_y = y_position(tick_value)
        lines.extend(
            [
                (
                    f'<line x1="{plot_left:.2f}" y1="{tick_y:.2f}" '
                    f'x2="{plot_right:.2f}" y2="{tick_y:.2f}" '
                    'stroke="#E5E7E9" stroke-width="1"/>'
                ),
                (
                    f'<text x="90" y="{tick_y + 4:.2f}" text-anchor="end" '
                    'font-family="sans-serif" font-size="11" fill="#566573">'
                    f"{tick_value:.1f}</text>"
                ),
            ]
        )
    zero_y = y_position(0.0)
    lines.extend(
        [
            (
                f'<line x1="{plot_left:.2f}" y1="{zero_y:.2f}" '
                f'x2="{plot_right:.2f}" y2="{zero_y:.2f}" '
                'stroke="#5D6D7E" stroke-width="1.5" stroke-dasharray="5 3"/>'
            ),
            (
                f'<line x1="{plot_left:.2f}" y1="{plot_top:.2f}" '
                f'x2="{plot_left:.2f}" y2="{plot_bottom:.2f}" '
                'stroke="#34495E" stroke-width="1.5"/>'
            ),
            (
                f'<line x1="{plot_left:.2f}" y1="{plot_bottom:.2f}" '
                f'x2="{plot_right:.2f}" y2="{plot_bottom:.2f}" '
                'stroke="#34495E" stroke-width="1.5"/>'
            ),
        ]
    )
    for latency in latencies:
        x_value = x_positions[latency]
        lines.extend(
            [
                (
                    f'<line x1="{x_value:.2f}" y1="{plot_bottom:.2f}" '
                    f'x2="{x_value:.2f}" y2="{plot_bottom + 6:.2f}" '
                    'stroke="#34495E"/>'
                ),
                (
                    f'<text x="{x_value:.2f}" y="{plot_bottom + 23:.2f}" '
                    'text-anchor="middle" font-family="sans-serif" font-size="11" '
                    f'fill="#566573">{latency}</text>'
                ),
            ]
        )
    lines.extend(
        [
            (
                '<text x="500" y="548" text-anchor="middle" '
                'font-family="sans-serif" font-size="13" fill="#34495E">'
                "Execution latency (ms)</text>"
            ),
            (
                '<text x="24" y="323" text-anchor="middle" '
                'font-family="sans-serif" font-size="13" fill="#34495E" '
                'transform="rotate(-90 24 323)">ROI delta vs baseline (bps)</text>'
            ),
        ]
    )
    for group_index, key in enumerate(group_keys):
        source_kind, cutoff = key
        color = CUTOFF_COLORS[group_index % len(CUTOFF_COLORS)]
        group_rows = sorted(groups[key], key=lambda row: row.latency_ms)
        points = " ".join(
            f"{x_positions[row.latency_ms]:.2f},"
            f"{y_position(row.roi_delta * 10_000):.2f}"
            for row in group_rows
        )
        lines.append(
            f'<polyline points="{points}" fill="none" stroke="{color}" '
            'stroke-width="2"/>'
        )
        legend_x = 100 + (group_index % 3) * 265
        legend_y = 94 + (group_index // 3) * 20
        lines.extend(
            [
                (
                    f'<line x1="{legend_x}" y1="{legend_y}" '
                    f'x2="{legend_x + 24}" y2="{legend_y}" '
                    f'stroke="{color}" stroke-width="3"/>'
                ),
                (
                    f'<text x="{legend_x + 31}" y="{legend_y + 4}" '
                    'font-family="sans-serif" font-size="11" fill="#34495E">'
                    f"{escape(source_kind)} · {cutoff}s</text>"
                ),
            ]
        )
        for row in group_rows:
            x_value = x_positions[row.latency_ms]
            point_y = y_position(row.roi_delta * 10_000)
            low = row.roi_delta_ci_low if row.roi_delta_ci_low is not None else row.roi_delta
            high = (
                row.roi_delta_ci_high if row.roi_delta_ci_high is not None else row.roi_delta
            )
            low_y, high_y = y_position(low * 10_000), y_position(high * 10_000)
            stake_use = f"{row.mean_stake_utilization:.1%}"
            stake_use_delta = f"{row.stake_utilization_delta:.1%}"
            stake_use_ci = (
                f"[{row.stake_utilization_delta_ci_low:.1%}, "
                f"{row.stake_utilization_delta_ci_high:.1%}]"
            )
            p_use_down = (
                "n/a"
                if row.stake_utilization_decline_probability is None
                else f"{row.stake_utilization_decline_probability:.3f}"
            )
            entry_cost = (
                "n/a" if row.entry_cost_per_share is None else f"{row.entry_cost_per_share:.4f}"
            )
            entry_delta = (
                "n/a" if row.entry_cost_delta_bps is None else f"{row.entry_cost_delta_bps:.1f} bps"
            )
            entry_ci = (
                "n/a"
                if row.entry_cost_delta_ci_low is None
                or row.entry_cost_delta_ci_high is None
                else f"[{row.entry_cost_delta_ci_low:.1f}, {row.entry_cost_delta_ci_high:.1f}] bps"
            )
            p_cost = (
                "n/a"
                if row.entry_cost_increase_probability is None
                else f"{row.entry_cost_increase_probability:.3f}"
            )
            p_degrade = (
                "n/a"
                if row.degradation_probability is None
                else f"{row.degradation_probability:.3f}"
            )
            p_joint = (
                "n/a"
                if row.joint_harm_probability is None
                else f"{row.joint_harm_probability:.3f}"
            )
            tooltip = (
                f"{source_kind} cutoff {cutoff}s; latency {row.latency_ms} ms; "
                f"ROI delta {row.roi_delta * 10_000:.1f} bps; 95% CI "
                f"[{low * 10_000:.1f}, {high * 10_000:.1f}] bps; common markets "
                f"{row.common_markets}; stake use {stake_use}; use delta "
                f"{stake_use_delta}; use-delta 95% CI {stake_use_ci}; p_use_down "
                f"{p_use_down} beyond "
                f"{row.minimum_stake_utilization_decline * 100:g} pp; entry cost "
                f"{entry_cost}; entry delta "
                f"{entry_delta}; entry-delta 95% CI {entry_ci}; p_cost_up {p_cost} "
                f"above {row.minimum_entry_cost_increase_bps:g} bps; p_degrade "
                f"{p_degrade} above {row.minimum_roi_degradation * 10_000:g} bps; "
                f"p_joint {p_joint} crossing all three hurdles in the same resample"
            )
            lines.extend(
                [
                    (
                        f'<g data-source-kind="{escape(source_kind)}" '
                        f'data-cutoff="{cutoff}" data-latency-ms="{row.latency_ms}" '
                        f'data-roi-delta="{row.roi_delta:.12g}" '
                        f'data-common-markets="{row.common_markets}" '
                        f'data-stake-use="{row.mean_stake_utilization:.12g}" '
                        f'data-stake-use-delta="{row.stake_utilization_delta:.12g}" '
                        f'data-stake-use-delta-ci-low="'
                        f'{row.stake_utilization_delta_ci_low:.12g}" '
                        f'data-stake-use-delta-ci-high="'
                        f'{row.stake_utilization_delta_ci_high:.12g}" '
                        f'data-stake-use-decline-hurdle-pp="'
                        f'{row.minimum_stake_utilization_decline * 100:.12g}" '
                        f'data-stake-use-decline-probability="'
                        f'{row.stake_utilization_decline_probability:.12g}" '
                        f'data-entry-cost-delta-bps="{row.entry_cost_delta_bps:.12g}" '
                        f'data-entry-cost-increase-probability="'
                        f'{row.entry_cost_increase_probability:.12g}" '
                        f'data-roi-degradation-probability="'
                        f'{row.degradation_probability:.12g}" '
                        f'data-joint-harm-probability="'
                        f'{row.joint_harm_probability:.12g}" '
                        f'data-bootstrap-samples="{row.bootstrap_samples}" '
                        f'data-bootstrap-block-size="{row.bootstrap_block_size}" '
                        f'data-seed="{row.seed}">'
                    ),
                    f"<title>{escape(tooltip)}</title>",
                    (
                        f'<line x1="{x_value:.2f}" y1="{high_y:.2f}" '
                        f'x2="{x_value:.2f}" y2="{low_y:.2f}" '
                        f'stroke="{color}" stroke-width="1.5"/>'
                    ),
                    (
                        f'<line x1="{x_value - 5:.2f}" y1="{high_y:.2f}" '
                        f'x2="{x_value + 5:.2f}" y2="{high_y:.2f}" '
                        f'stroke="{color}" stroke-width="1.5"/>'
                    ),
                    (
                        f'<line x1="{x_value - 5:.2f}" y1="{low_y:.2f}" '
                        f'x2="{x_value + 5:.2f}" y2="{low_y:.2f}" '
                        f'stroke="{color}" stroke-width="1.5"/>'
                    ),
                    (
                        f'<circle cx="{x_value:.2f}" cy="{point_y:.2f}" r="4" '
                        f'fill="{color}" stroke="#FFFFFF" stroke-width="1"/>'
                    ),
                    "</g>",
                ]
            )
    lines.append("</svg>")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_stake_sweep_chart(
    rows: list[StakeSweepRow],
    path: Path,
    *,
    analysis_fingerprint: str | None = None,
) -> Path:
    """Render deterministic paired ROI effects across paper-stake levels."""
    if analysis_fingerprint is not None and re.fullmatch(
        r"[0-9a-f]{64}", analysis_fingerprint
    ) is None:
        raise ValueError("analysis_fingerprint must be 64 lowercase hex characters")
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(rows, key=lambda row: (row.source_kind, row.cutoff, row.stake))
    plottable = [row for row in ordered if row.roi_delta is not None]
    fingerprint = analysis_fingerprint or "not_recorded"
    title = "Paper-stake sensitivity on common market support"
    description = (
        "ROI change versus the smallest predeclared stake. Vertical bars are paired "
        "95% circular moving-block bootstrap intervals; negative values indicate "
        "worse paper-trading ROI at the larger stake."
    )
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{CHART_WIDTH}" '
            f'height="{STAKE_CHART_HEIGHT}" viewBox="0 0 {CHART_WIDTH} '
            f'{STAKE_CHART_HEIGHT}" role="img" '
            f'data-analysis-fingerprint="{fingerprint}" '
            'aria-labelledby="stake-title stake-desc">'
        ),
        f'<title id="stake-title">{escape(title)}</title>',
        f'<desc id="stake-desc">{escape(description)}</desc>',
        '<rect width="100%" height="100%" fill="#FFFFFF"/>',
        (
            '<text x="60" y="42" font-family="sans-serif" font-size="23" '
            f'font-weight="700" fill="#17202A">{escape(title)}</text>'
        ),
        (
            '<text x="60" y="68" font-family="sans-serif" font-size="12" '
            f'fill="#566573">{escape(description)}</text>'
        ),
    ]
    if not plottable:
        lines.extend(
            [
                (
                    '<rect x="60" y="110" width="840" height="360" rx="8" '
                    'fill="#F7F9F9" stroke="#CCD1D1"/>'
                ),
                (
                    '<text x="480" y="275" text-anchor="middle" '
                    'font-family="sans-serif" font-size="18" fill="#566573">'
                    "No paired stake effects available</text>"
                ),
                (
                    '<text x="480" y="306" text-anchor="middle" '
                    'font-family="sans-serif" font-size="13" fill="#7B7D7D">'
                    "No result values were imputed.</text>"
                ),
                "</svg>",
            ]
        )
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    groups: dict[tuple[str, int], list[StakeSweepRow]] = {}
    for row in plottable:
        groups.setdefault((row.source_kind, row.cutoff), []).append(row)
    group_keys = sorted(groups)
    stakes = sorted({row.stake for row in plottable})
    plot_left, plot_right = 100.0, 900.0
    plot_top, plot_bottom = 145.0, 500.0
    if len(stakes) == 1:
        x_positions = {stakes[0]: (plot_left + plot_right) / 2}
    else:
        x_positions = {
            stake: plot_left
            + index * (plot_right - plot_left) / (len(stakes) - 1)
            for index, stake in enumerate(stakes)
        }
    y_values = [0.0]
    for row in plottable:
        y_values.append(row.roi_delta * 10_000)
        if row.roi_delta_ci_low is not None:
            y_values.append(row.roi_delta_ci_low * 10_000)
        if row.roi_delta_ci_high is not None:
            y_values.append(row.roi_delta_ci_high * 10_000)
    raw_min, raw_max = min(y_values), max(y_values)
    span = max(raw_max - raw_min, 10.0)
    y_min, y_max = raw_min - span * 0.12, raw_max + span * 0.12

    def y_position(value: float) -> float:
        return plot_bottom - (value - y_min) * (plot_bottom - plot_top) / (y_max - y_min)

    for tick_index in range(5):
        tick_value = y_max - tick_index * (y_max - y_min) / 4
        tick_y = y_position(tick_value)
        lines.extend(
            [
                (
                    f'<line x1="{plot_left:.2f}" y1="{tick_y:.2f}" '
                    f'x2="{plot_right:.2f}" y2="{tick_y:.2f}" '
                    'stroke="#E5E7E9" stroke-width="1"/>'
                ),
                (
                    f'<text x="90" y="{tick_y + 4:.2f}" text-anchor="end" '
                    'font-family="sans-serif" font-size="11" fill="#566573">'
                    f"{tick_value:.1f}</text>"
                ),
            ]
        )
    zero_y = y_position(0.0)
    lines.append(
        f'<line x1="{plot_left:.2f}" y1="{zero_y:.2f}" '
        f'x2="{plot_right:.2f}" y2="{zero_y:.2f}" '
        'stroke="#5D6D7E" stroke-width="1.5" stroke-dasharray="5 3"/>'
    )
    lines.extend(
        [
            (
                f'<line x1="{plot_left:.2f}" y1="{plot_top:.2f}" '
                f'x2="{plot_left:.2f}" y2="{plot_bottom:.2f}" '
                'stroke="#34495E" stroke-width="1.5"/>'
            ),
            (
                f'<line x1="{plot_left:.2f}" y1="{plot_bottom:.2f}" '
                f'x2="{plot_right:.2f}" y2="{plot_bottom:.2f}" '
                'stroke="#34495E" stroke-width="1.5"/>'
            ),
        ]
    )
    for stake in stakes:
        x_value = x_positions[stake]
        lines.extend(
            [
                (
                    f'<line x1="{x_value:.2f}" y1="{plot_bottom:.2f}" '
                    f'x2="{x_value:.2f}" y2="{plot_bottom + 6:.2f}" '
                    'stroke="#34495E"/>'
                ),
                (
                    f'<text x="{x_value:.2f}" y="{plot_bottom + 23:.2f}" '
                    'text-anchor="middle" font-family="sans-serif" font-size="11" '
                    f'fill="#566573">{stake:g}</text>'
                ),
            ]
        )
    lines.extend(
        [
            (
                '<text x="500" y="548" text-anchor="middle" '
                'font-family="sans-serif" font-size="13" fill="#34495E">'
                "Paper stake (USDC)</text>"
            ),
            (
                '<text x="24" y="323" text-anchor="middle" '
                'font-family="sans-serif" font-size="13" fill="#34495E" '
                'transform="rotate(-90 24 323)">ROI delta vs baseline (bps)</text>'
            ),
        ]
    )
    for group_index, key in enumerate(group_keys):
        source_kind, cutoff = key
        color = CUTOFF_COLORS[group_index % len(CUTOFF_COLORS)]
        group_rows = sorted(groups[key], key=lambda row: row.stake)
        points = " ".join(
            f"{x_positions[row.stake]:.2f},{y_position(row.roi_delta * 10_000):.2f}"
            for row in group_rows
        )
        lines.append(
            f'<polyline points="{points}" fill="none" stroke="{color}" '
            'stroke-width="2"/>'
        )
        legend_x = 100 + (group_index % 3) * 265
        legend_y = 94 + (group_index // 3) * 20
        lines.extend(
            [
                (
                    f'<line x1="{legend_x}" y1="{legend_y}" '
                    f'x2="{legend_x + 24}" y2="{legend_y}" '
                    f'stroke="{color}" stroke-width="3"/>'
                ),
                (
                    f'<text x="{legend_x + 31}" y="{legend_y + 4}" '
                    'font-family="sans-serif" font-size="11" fill="#34495E">'
                    f"{escape(source_kind)} · {cutoff}s</text>"
                ),
            ]
        )
        for row in group_rows:
            x_value = x_positions[row.stake]
            point_y = y_position(row.roi_delta * 10_000)
            low = row.roi_delta_ci_low if row.roi_delta_ci_low is not None else row.roi_delta
            high = (
                row.roi_delta_ci_high if row.roi_delta_ci_high is not None else row.roi_delta
            )
            low_y, high_y = y_position(low * 10_000), y_position(high * 10_000)
            full_fill = "n/a" if row.full_fill_rate is None else f"{row.full_fill_rate:.1%}"
            full_fill_ci = (
                "n/a"
                if row.full_fill_rate_ci_low is None
                or row.full_fill_rate_ci_high is None
                else (
                    f"[{row.full_fill_rate_ci_low:.1%}, "
                    f"{row.full_fill_rate_ci_high:.1%}]"
                )
            )
            full_fill_ci_low_attribute = (
                "n/a"
                if row.full_fill_rate_ci_low is None
                else f"{row.full_fill_rate_ci_low:.12g}"
            )
            full_fill_ci_high_attribute = (
                "n/a"
                if row.full_fill_rate_ci_high is None
                else f"{row.full_fill_rate_ci_high:.12g}"
            )
            utilization = (
                "n/a"
                if row.mean_stake_utilization is None
                else f"{row.mean_stake_utilization:.1%}"
            )
            utilization_delta = (
                "n/a"
                if row.stake_utilization_delta is None
                else f"{row.stake_utilization_delta:.1%}"
            )
            utilization_delta_ci = (
                "n/a"
                if row.stake_utilization_delta_ci_low is None
                or row.stake_utilization_delta_ci_high is None
                else (
                    f"[{row.stake_utilization_delta_ci_low:.1%}, "
                    f"{row.stake_utilization_delta_ci_high:.1%}]"
                )
            )
            utilization_delta_attribute = (
                "n/a"
                if row.stake_utilization_delta is None
                else f"{row.stake_utilization_delta:.12g}"
            )
            utilization_delta_low_attribute = (
                "n/a"
                if row.stake_utilization_delta_ci_low is None
                else f"{row.stake_utilization_delta_ci_low:.12g}"
            )
            utilization_delta_high_attribute = (
                "n/a"
                if row.stake_utilization_delta_ci_high is None
                else f"{row.stake_utilization_delta_ci_high:.12g}"
            )
            utilization_decline_probability = (
                "n/a"
                if row.stake_utilization_decline_probability is None
                else f"{row.stake_utilization_decline_probability:.3f}"
            )
            utilization_decline_probability_attribute = (
                "n/a"
                if row.stake_utilization_decline_probability is None
                else f"{row.stake_utilization_decline_probability:.12g}"
            )
            degradation = (
                "n/a"
                if row.degradation_probability is None
                else f"{row.degradation_probability:.3f}"
            )
            cost_increase_probability = (
                "n/a"
                if row.all_in_cost_increase_probability is None
                else f"{row.all_in_cost_increase_probability:.3f}"
            )
            cost_increase_probability_attribute = (
                "n/a"
                if row.all_in_cost_increase_probability is None
                else f"{row.all_in_cost_increase_probability:.12g}"
            )
            all_in = (
                "n/a"
                if row.all_in_cost_bps is None
                else f"{row.all_in_cost_bps:.1f} bps"
            )
            all_in_attribute = (
                "n/a"
                if row.all_in_cost_bps is None
                else f"{row.all_in_cost_bps:.12g}"
            )
            all_in_delta = (
                "n/a"
                if row.all_in_cost_delta_bps is None
                else f"{row.all_in_cost_delta_bps:.1f} bps"
            )
            all_in_delta_ci = (
                "n/a"
                if row.all_in_cost_delta_ci_low is None
                or row.all_in_cost_delta_ci_high is None
                else (
                    f"[{row.all_in_cost_delta_ci_low:.1f}, "
                    f"{row.all_in_cost_delta_ci_high:.1f}] bps"
                )
            )
            all_in_delta_attribute = (
                "n/a"
                if row.all_in_cost_delta_bps is None
                else f"{row.all_in_cost_delta_bps:.12g}"
            )
            all_in_delta_low_attribute = (
                "n/a"
                if row.all_in_cost_delta_ci_low is None
                else f"{row.all_in_cost_delta_ci_low:.12g}"
            )
            all_in_delta_high_attribute = (
                "n/a"
                if row.all_in_cost_delta_ci_high is None
                else f"{row.all_in_cost_delta_ci_high:.12g}"
            )
            tooltip = (
                f"{source_kind} cutoff {cutoff}s; stake {row.stake:g} USDC; "
                f"ROI delta {row.roi_delta * 10_000:.1f} bps; 95% CI "
                f"[{low * 10_000:.1f}, {high * 10_000:.1f}] bps; common markets "
                f"{row.common_markets}; full fill {full_fill}; full-fill 95% CI "
                f"{full_fill_ci}; stake use {utilization}; use delta "
                f"{utilization_delta}; use-delta 95% CI {utilization_delta_ci}; "
                f"p_use_down {utilization_decline_probability} above "
                f"{row.minimum_stake_utilization_decline * 100:g} pp; "
                f"all-in cost {all_in}; all-in cost delta {all_in_delta}; "
                f"all-in delta 95% CI {all_in_delta_ci}; p_cost_up "
                f"{cost_increase_probability} above "
                f"{row.minimum_all_in_cost_increase_bps:g} bps; "
                f"p_degrade {degradation}"
            )
            lines.extend(
                [
                    (
                        f'<g data-source-kind="{escape(source_kind)}" '
                        f'data-cutoff="{cutoff}" data-stake="{row.stake:.12g}" '
                        f'data-roi-delta="{row.roi_delta:.12g}" '
                        f'data-common-markets="{row.common_markets}" '
                        f'data-full-fill-ci-low="{full_fill_ci_low_attribute}" '
                        f'data-full-fill-ci-high="{full_fill_ci_high_attribute}" '
                        f'data-stake-use-delta="{utilization_delta_attribute}" '
                        f'data-stake-use-delta-ci-low="'
                        f'{utilization_delta_low_attribute}" '
                        f'data-stake-use-delta-ci-high="'
                        f'{utilization_delta_high_attribute}" '
                        f'data-stake-use-decline-hurdle-pp="'
                        f'{row.minimum_stake_utilization_decline * 100:.12g}" '
                        f'data-stake-use-decline-probability="'
                        f'{utilization_decline_probability_attribute}" '
                        f'data-all-in-bps="{all_in_attribute}" '
                        f'data-all-in-delta-bps="{all_in_delta_attribute}" '
                        f'data-all-in-delta-ci-low="{all_in_delta_low_attribute}" '
                        f'data-all-in-delta-ci-high="{all_in_delta_high_attribute}" '
                        f'data-all-in-increase-hurdle-bps="'
                        f'{row.minimum_all_in_cost_increase_bps:.12g}" '
                        f'data-all-in-increase-probability="'
                        f'{cost_increase_probability_attribute}">'
                    ),
                    f"<title>{escape(tooltip)}</title>",
                    (
                        f'<line x1="{x_value:.2f}" y1="{high_y:.2f}" '
                        f'x2="{x_value:.2f}" y2="{low_y:.2f}" '
                        f'stroke="{color}" stroke-width="1.5"/>'
                    ),
                    (
                        f'<line x1="{x_value - 5:.2f}" y1="{high_y:.2f}" '
                        f'x2="{x_value + 5:.2f}" y2="{high_y:.2f}" '
                        f'stroke="{color}" stroke-width="1.5"/>'
                    ),
                    (
                        f'<line x1="{x_value - 5:.2f}" y1="{low_y:.2f}" '
                        f'x2="{x_value + 5:.2f}" y2="{low_y:.2f}" '
                        f'stroke="{color}" stroke-width="1.5"/>'
                    ),
                    (
                        f'<circle cx="{x_value:.2f}" cy="{point_y:.2f}" r="4" '
                        f'fill="{color}" stroke="#FFFFFF" stroke-width="1"/>'
                    ),
                    "</g>",
                ]
            )
    lines.extend(
        [
            (
                '<text x="60" y="590" font-family="sans-serif" font-size="11" '
                'fill="#7B7D7D">Paired common-support estimates from static '
                "paper-trading snapshots; not evidence of live execution.</text>"
            ),
            "</svg>",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_walk_forward_chart(run: WalkForwardRun, path: Path) -> None:
    """Render a dependency-free, deterministic SVG of aggregate OOS fold results."""
    folds = sorted(run.folds, key=lambda row: (row.source_kind, row.fold))
    title = "Paper-trading walk-forward: OOS path, fold ROI, and selection margin"
    description = (
        "Top: cumulative non-overlapping test-fold PnL. Middle: each fold ROI, "
        "normalized by test spend; hollow squares show a fixed benchmark when configured. "
        "Bottom: training selection margin versus next-fold OOS ROI. Marker color shows "
        "the cutoff selected using the preceding training window."
    )
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{CHART_WIDTH}" '
            f'height="{CHART_HEIGHT}" viewBox="0 0 {CHART_WIDTH} {CHART_HEIGHT}" '
            'role="img" aria-labelledby="chart-title chart-desc">'
        ),
        f'<title id="chart-title">{escape(title)}</title>',
        f'<desc id="chart-desc">{escape(description)}</desc>',
        '<rect width="100%" height="100%" fill="#FFFFFF"/>',
        (
            '<text x="60" y="48" font-family="sans-serif" font-size="24" '
            f'font-weight="700" fill="#17202A">{escape(title)}</text>'
        ),
        (
            '<text x="60" y="76" font-family="sans-serif" font-size="13" '
            f'fill="#566573">{escape(description)}</text>'
        ),
    ]

    if not folds:
        lines.extend(
            [
                (
                    '<rect x="60" y="120" width="840" height="310" rx="8" '
                    'fill="#F7F9F9" stroke="#CCD1D1"/>'
                ),
                (
                    '<text x="480" y="270" text-anchor="middle" '
                    'font-family="sans-serif" font-size="18" fill="#566573">'
                    "No eligible walk-forward folds</text>"
                ),
                (
                    '<text x="480" y="302" text-anchor="middle" '
                    'font-family="sans-serif" font-size="13" fill="#7B7D7D">'
                    "No results were generated or filled in.</text>"
                ),
                '</svg>',
            ]
        )
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return

    series: dict[str, list[tuple[int, float, int, float, float]]] = {}
    fold_rows = {(fold.source_kind, fold.fold): fold for fold in folds}
    cumulative_by_source: dict[str, float] = {}
    for fold in folds:
        cumulative = cumulative_by_source.get(fold.source_kind, 0.0) + fold.test_pnl
        cumulative_by_source[fold.source_kind] = cumulative
        series.setdefault(fold.source_kind, []).append(
            (
                fold.fold,
                cumulative,
                fold.selected_cutoff,
                fold.test_pnl,
                fold.test_roi,
            )
        )

    left, right, top, bottom = 90.0, 925.0, 110.0, 390.0
    plot_width = right - left
    plot_height = bottom - top
    max_fold = max(row.fold for row in folds)
    values = [0.0] + [point[1] for points in series.values() for point in points]
    y_min, y_max = min(values), max(values)
    if y_min == y_max:
        padding = max(1.0, abs(y_min) * 0.1)
    else:
        padding = (y_max - y_min) * 0.1
    y_min -= padding
    y_max += padding

    def x_position(fold_number: int) -> float:
        return left + (fold_number / max_fold) * plot_width

    def y_position(value: float) -> float:
        return bottom - ((value - y_min) / (y_max - y_min)) * plot_height

    lines.append(
        f'<rect x="{left:.1f}" y="{top:.1f}" width="{plot_width:.1f}" '
        f'height="{plot_height:.1f}" fill="#FBFCFC" stroke="#D5D8DC"/>'
    )
    for tick in range(5):
        value = y_min + tick * (y_max - y_min) / 4
        y = y_position(value)
        lines.append(
            f'<line x1="{left:.1f}" y1="{y:.1f}" x2="{right:.1f}" y2="{y:.1f}" '
            'stroke="#E5E7E9" stroke-width="1"/>'
        )
        lines.append(
            f'<text x="{left - 10:.1f}" y="{y + 4:.1f}" text-anchor="end" '
            f'font-family="sans-serif" font-size="11" fill="#5D6D7E">{_format_number(value)}</text>'
        )
    if y_min <= 0 <= y_max:
        zero_y = y_position(0)
        lines.append(
            f'<line x1="{left:.1f}" y1="{zero_y:.1f}" x2="{right:.1f}" '
            f'y2="{zero_y:.1f}" stroke="#7B7D7D" stroke-width="1.2"/>'
        )

    tick_step = max(1, (max_fold + 5) // 6)
    x_ticks = list(range(0, max_fold + 1, tick_step))
    if x_ticks[-1] != max_fold:
        x_ticks.append(max_fold)
    for fold_number in x_ticks:
        x = x_position(fold_number)
        lines.append(
            f'<line x1="{x:.1f}" y1="{bottom:.1f}" x2="{x:.1f}" y2="{bottom + 5:.1f}" '
            'stroke="#5D6D7E"/>'
        )
        lines.append(
            f'<text x="{x:.1f}" y="{bottom + 20:.1f}" text-anchor="middle" '
            f'font-family="sans-serif" font-size="11" fill="#5D6D7E">{fold_number}</text>'
        )

    source_colors = {
        source: SOURCE_COLORS[index % len(SOURCE_COLORS)]
        for index, source in enumerate(sorted(series))
    }
    cutoff_colors = {
        cutoff: CUTOFF_COLORS[index % len(CUTOFF_COLORS)]
        for index, cutoff in enumerate(run.candidate_cutoffs)
    }
    summaries = {row.source_kind: row for row in run.summaries}
    has_drawdown_markers = False
    has_worst_fold_markers = False
    for source in sorted(series):
        points = series[source]
        coordinates = [(left, y_position(0.0))] + [
            (x_position(fold), y_position(cumulative))
            for fold, cumulative, _, _, _ in points
        ]
        points_text = " ".join(f"{x:.1f},{y:.1f}" for x, y in coordinates)
        lines.append(
            f'<polyline points="{points_text}" fill="none" '
            f'stroke="{source_colors[source]}" stroke-width="2.5"/>'
        )
        for fold_number, cumulative, cutoff, fold_pnl, fold_roi in points:
            x = x_position(fold_number)
            y = y_position(cumulative)
            fold_row = fold_rows[(source, fold_number)]
            test_window = (
                f"{_format_utc_timestamp(fold_row.test_start_ts)} to "
                f"{_format_utc_timestamp(fold_row.test_end_ts)}"
            )
            selection_context = _selection_context(fold_row)
            tooltip = (
                f"{source} fold {fold_number}: cutoff {cutoff}s, fold PnL "
                f"{_format_number(fold_pnl)} USDC, fold ROI {fold_roi:.2%}, cumulative "
                f"{_format_number(cumulative)} USDC, test markets "
                f"{fold_row.test_markets}, spent "
                f"{_format_number(fold_row.test_spent)} USDC, {selection_context}, "
                f"test window {test_window}"
            )
            lines.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" '
                f'fill="{cutoff_colors[cutoff]}" stroke="{source_colors[source]}" '
                f'stroke-width="2" data-test-start-ts="{fold_row.test_start_ts}" '
                f'data-test-end-ts="{fold_row.test_end_ts}" '
                f'data-test-markets="{fold_row.test_markets}" '
                f'data-test-spent="{fold_row.test_spent:.12g}" '
                f'{_selection_data_attributes(fold_row)}>'
                f'<title>{escape(tooltip)}</title></circle>'
            )
        summary = summaries.get(source)
        if summary is None:
            continue
        cumulative_by_fold = {0: 0.0} | {
            fold_number: cumulative
            for fold_number, cumulative, _, _, _ in points
        }
        if summary.max_drawdown > 0:
            marker_folds = [
                ("peak", summary.drawdown_peak_fold),
                ("trough", summary.drawdown_trough_fold),
                ("recovery", summary.drawdown_recovery_fold),
            ]
            for role, fold_number in marker_folds:
                if fold_number is None:
                    continue
                has_drawdown_markers = True
                label, color = DRAWDOWN_MARKERS[role]
                cumulative = cumulative_by_fold[fold_number]
                x = x_position(fold_number)
                y = y_position(cumulative)
                tooltip = (
                    f"{source} maximum drawdown {role}: fold {fold_number}, "
                    f"cumulative PnL {_format_number(cumulative)} USDC"
                )
                lines.append(
                    f'<circle cx="{x:.1f}" cy="{y:.1f}" r="9" fill="#FFFFFF" '
                    f'stroke="{color}" stroke-width="2.5" data-drawdown="{role}">'
                    f'<title>{escape(tooltip)}</title></circle>'
                )
                lines.append(
                    f'<text x="{x:.1f}" y="{y + 3.5:.1f}" text-anchor="middle" '
                    f'font-family="sans-serif" font-size="9" font-weight="700" '
                    f'fill="{color}" pointer-events="none">{label}</text>'
                )

        worst_fold = summary.worst_fold
        worst_point = next(
            (
                (cumulative, fold_pnl)
                for fold_number, cumulative, _, fold_pnl, _ in points
                if fold_number == worst_fold
            ),
            None,
        )
        if worst_point is not None:
            has_worst_fold_markers = True
            cumulative, fold_pnl = worst_point
            label, color = WORST_FOLD_MARKER
            x = x_position(worst_fold)
            y = y_position(cumulative)
            worst_row = fold_rows[(source, worst_fold)]
            test_window = (
                f"{_format_utc_timestamp(worst_row.test_start_ts)} to "
                f"{_format_utc_timestamp(worst_row.test_end_ts)}"
            )
            selection_context = _selection_context(worst_row)
            tooltip = (
                f"{source} worst OOS test fold: fold {worst_fold}, fold ROI "
                f"{summary.worst_fold_roi:.2%}, fold PnL "
                f"{_format_number(fold_pnl)} USDC, cumulative PnL "
                f"{_format_number(cumulative)} USDC, test markets "
                f"{worst_row.test_markets}, spent "
                f"{_format_number(worst_row.test_spent)} USDC, {selection_context}, "
                f"test window {test_window}"
            )
            lines.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="13" fill="none" '
                f'stroke="{color}" stroke-width="2.5" stroke-dasharray="3 2" '
                f'data-worst-fold="true" data-test-start-ts="{worst_row.test_start_ts}" '
                f'data-test-end-ts="{worst_row.test_end_ts}" '
                f'data-test-markets="{worst_row.test_markets}" '
                f'data-test-spent="{worst_row.test_spent:.12g}" '
                f'{_selection_data_attributes(worst_row)}>'
                f'<title>{escape(tooltip)}</title></circle>'
            )
            lines.append(
                f'<text x="{x + 11:.1f}" y="{y - 9:.1f}" text-anchor="middle" '
                f'font-family="sans-serif" font-size="9" font-weight="700" '
                f'fill="{color}" pointer-events="none">{label}</text>'
            )

    roi_top, roi_bottom = 475.0, 600.0
    roi_values = (
        [0.0]
        + [point[4] for points in series.values() for point in points]
        + [
            fold.benchmark_test_roi
            for fold in folds
            if fold.benchmark_test_roi is not None
        ]
    )
    roi_min, roi_max = min(roi_values), max(roi_values)
    if roi_min == roi_max:
        roi_padding = max(0.01, abs(roi_min) * 0.1)
    else:
        roi_padding = (roi_max - roi_min) * 0.1
    roi_min -= roi_padding
    roi_max += roi_padding

    def roi_y_position(value: float) -> float:
        return roi_bottom - (
            (value - roi_min) / (roi_max - roi_min)
        ) * (roi_bottom - roi_top)

    lines.append(
        f'<rect x="{left:.1f}" y="{roi_top:.1f}" width="{plot_width:.1f}" '
        f'height="{roi_bottom - roi_top:.1f}" fill="#FBFCFC" stroke="#D5D8DC"/>'
    )
    roi_ticks = sorted({roi_min, 0.0, roi_max})
    for value in roi_ticks:
        y = roi_y_position(value)
        is_zero = value == 0.0
        lines.append(
            f'<line x1="{left:.1f}" y1="{y:.1f}" x2="{right:.1f}" y2="{y:.1f}" '
            f'stroke="{"#7B7D7D" if is_zero else "#E5E7E9"}" '
            f'stroke-width="{1.2 if is_zero else 1}"/>'
        )
        lines.append(
            f'<text x="{left - 10:.1f}" y="{y + 4:.1f}" text-anchor="end" '
            f'font-family="sans-serif" font-size="11" fill="#5D6D7E">{value:.1%}</text>'
        )
    source_names = sorted(series)
    zero_roi_y = roi_y_position(0.0)
    has_benchmark_markers = False
    for source_index, source in enumerate(source_names):
        offset = (source_index - (len(source_names) - 1) / 2) * 8
        for fold_number, _, cutoff, fold_pnl, fold_roi in series[source]:
            x = x_position(fold_number) + offset
            y = roi_y_position(fold_roi)
            fold_row = fold_rows[(source, fold_number)]
            benchmark_cutoff = fold_row.benchmark_cutoff
            benchmark_spent = fold_row.benchmark_test_spent
            benchmark_pnl = fold_row.benchmark_test_pnl
            benchmark_roi = fold_row.benchmark_test_roi
            test_window = (
                f"{_format_utc_timestamp(fold_row.test_start_ts)} to "
                f"{_format_utc_timestamp(fold_row.test_end_ts)}"
            )
            selection_context = _selection_context(fold_row)
            tooltip = (
                f"{source} fold {fold_number}: fold ROI {fold_roi:.2%}, fold PnL "
                f"{_format_number(fold_pnl)} USDC, cutoff {cutoff}s, test markets "
                f"{fold_row.test_markets}, spent "
                f"{_format_number(fold_row.test_spent)} USDC, {selection_context}, "
                f"test window {test_window}"
            )
            lines.append(
                f'<line x1="{x:.1f}" y1="{zero_roi_y:.1f}" x2="{x:.1f}" '
                f'y2="{y:.1f}" stroke="{source_colors[source]}" stroke-width="1.5"/>'
            )
            if (
                benchmark_cutoff is not None
                and benchmark_spent is not None
                and benchmark_pnl is not None
                and benchmark_roi is not None
            ):
                has_benchmark_markers = True
                benchmark_x = x + 8
                benchmark_y = roi_y_position(benchmark_roi)
                roi_delta = fold_roi - benchmark_roi
                benchmark_tooltip = (
                    f"{source} fold {fold_number} fixed benchmark: cutoff "
                    f"{benchmark_cutoff}s, fold ROI {benchmark_roi:.2%}, fold PnL "
                    f"{_format_number(benchmark_pnl)} USDC, test markets "
                    f"{fold_row.test_markets}, spent "
                    f"{_format_number(benchmark_spent)} USDC, adaptive - fixed "
                    f"{roi_delta:.2%}, adaptive {selection_context}, test window "
                    f"{test_window}"
                )
                lines.append(
                    f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{benchmark_x:.1f}" '
                    f'y2="{benchmark_y:.1f}" stroke="{source_colors[source]}" '
                    'stroke-width="1.5" stroke-dasharray="2 2" '
                    f'data-roi-pair="true"><title>{escape(benchmark_tooltip)}</title></line>'
                )
                lines.append(
                    f'<rect x="{benchmark_x - 4:.1f}" y="{benchmark_y - 4:.1f}" '
                    'width="8" height="8" fill="#FFFFFF" '
                    f'stroke="{source_colors[source]}" stroke-width="2" '
                    f'data-benchmark-roi="{benchmark_roi:.12g}" '
                    f'data-roi-delta="{roi_delta:.12g}" data-source="{escape(source)}" '
                    f'data-test-start-ts="{fold_row.test_start_ts}" '
                    f'data-test-end-ts="{fold_row.test_end_ts}" '
                    f'data-test-markets="{fold_row.test_markets}" '
                    f'data-test-spent="{benchmark_spent:.12g}">'
                    f'<title>{escape(benchmark_tooltip)}</title></rect>'
                )
            lines.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" '
                f'fill="{cutoff_colors[cutoff]}" stroke="{source_colors[source]}" '
                f'stroke-width="2" data-fold-roi="{fold_roi:.12g}" '
                f'data-source="{escape(source)}" '
                f'data-test-start-ts="{fold_row.test_start_ts}" '
                f'data-test-end-ts="{fold_row.test_end_ts}" '
                f'data-test-markets="{fold_row.test_markets}" '
                f'data-test-spent="{fold_row.test_spent:.12g}" '
                f'{_selection_data_attributes(fold_row)}>'
                f'<title>{escape(tooltip)}</title></circle>'
            )

    margin_pairs = [fold for fold in folds if fold.selection_margin is not None]
    has_loo_influence_markers = False
    margin_top, margin_bottom = 665.0, 800.0
    margin_height = margin_bottom - margin_top
    lines.append(
        f'<rect x="{left:.1f}" y="{margin_top:.1f}" width="{plot_width:.1f}" '
        f'height="{margin_height:.1f}" fill="#FBFCFC" stroke="#D5D8DC"/>'
    )
    lines.append(
        '<text x="90" y="650" font-family="sans-serif" font-size="12" '
        'font-weight="700" fill="#34495E">Selection margin vs next-fold OOS ROI</text>'
    )
    if margin_pairs:
        margin_values = [0.0] + [
            fold.selection_margin
            for fold in margin_pairs
            if fold.selection_margin is not None
        ]
        margin_min, margin_max = min(margin_values), max(margin_values)
        if margin_min == margin_max:
            margin_padding = max(0.01, abs(margin_min) * 0.1)
        else:
            margin_padding = (margin_max - margin_min) * 0.1
        margin_min -= margin_padding
        margin_max += margin_padding
        scatter_roi_values = [0.0] + [fold.test_roi for fold in margin_pairs]
        scatter_roi_min = min(scatter_roi_values)
        scatter_roi_max = max(scatter_roi_values)
        if scatter_roi_min == scatter_roi_max:
            scatter_roi_padding = max(0.01, abs(scatter_roi_min) * 0.1)
        else:
            scatter_roi_padding = (scatter_roi_max - scatter_roi_min) * 0.1
        scatter_roi_min -= scatter_roi_padding
        scatter_roi_max += scatter_roi_padding

        def margin_x_position(value: float) -> float:
            return left + (
                (value - margin_min) / (margin_max - margin_min)
            ) * plot_width

        def scatter_roi_y_position(value: float) -> float:
            return margin_bottom - (
                (value - scatter_roi_min)
                / (scatter_roi_max - scatter_roi_min)
            ) * margin_height

        for value in sorted({margin_min, 0.0, margin_max}):
            x = margin_x_position(value)
            is_zero = value == 0.0
            lines.append(
                f'<line x1="{x:.1f}" y1="{margin_top:.1f}" x2="{x:.1f}" '
                f'y2="{margin_bottom:.1f}" '
                f'stroke="{"#7B7D7D" if is_zero else "#E5E7E9"}" '
                f'stroke-width="{1.2 if is_zero else 1}"/>'
            )
            lines.append(
                f'<text x="{x:.1f}" y="{margin_bottom + 16:.1f}" text-anchor="middle" '
                f'font-family="sans-serif" font-size="10" fill="#5D6D7E">{value:.1%}</text>'
            )
        for value in sorted({scatter_roi_min, 0.0, scatter_roi_max}):
            y = scatter_roi_y_position(value)
            is_zero = value == 0.0
            lines.append(
                f'<line x1="{left:.1f}" y1="{y:.1f}" x2="{right:.1f}" y2="{y:.1f}" '
                f'stroke="{"#7B7D7D" if is_zero else "#E5E7E9"}" '
                f'stroke-width="{1.2 if is_zero else 1}"/>'
            )
            lines.append(
                f'<text x="{left - 10:.1f}" y="{y + 4:.1f}" text-anchor="end" '
                f'font-family="sans-serif" font-size="10" fill="#5D6D7E">{value:.1%}</text>'
            )

        for source_index, source in enumerate(source_names):
            source_pairs = [
                fold for fold in margin_pairs if fold.source_kind == source
            ]
            source_summary = summaries.get(source)
            offset = (source_index - (len(source_names) - 1) / 2) * 5
            for fold in source_pairs:
                selection_margin = fold.selection_margin
                if selection_margin is None:
                    continue
                x = margin_x_position(selection_margin) + offset
                y = scatter_roi_y_position(fold.test_roi)
                test_window = (
                    f"{_format_utc_timestamp(fold.test_start_ts)} to "
                    f"{_format_utc_timestamp(fold.test_end_ts)}"
                )
                tooltip = (
                    f"{source} fold {fold.fold}: selection margin "
                    f"{selection_margin:.2%}, next-fold OOS ROI {fold.test_roi:.2%}, "
                    f"cutoff {fold.selected_cutoff}s, test markets {fold.test_markets}, "
                    f"spent {_format_number(fold.test_spent)} USDC, test window "
                    f"{test_window}"
                )
                lines.append(
                    f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" '
                    f'fill="{cutoff_colors[fold.selected_cutoff]}" '
                    f'stroke="{source_colors[source]}" stroke-width="2" '
                    f'data-margin-roi-pair="true" data-fold="{fold.fold}" '
                    f'data-source="{escape(source)}" '
                    f'data-selection-margin="{selection_margin:.12g}" '
                    f'data-fold-roi="{fold.test_roi:.12g}" '
                    f'data-test-start-ts="{fold.test_start_ts}" '
                    f'data-test-end-ts="{fold.test_end_ts}" '
                    f'data-test-markets="{fold.test_markets}" '
                    f'data-test-spent="{fold.test_spent:.12g}">'
                    f'<title>{escape(tooltip)}</title></circle>'
                )
                influence_markers: list[tuple[str, float]] = []
                if source_summary is not None:
                    if (
                        fold.fold
                        == source_summary.selection_margin_roi_loo_min_omitted_fold
                        and source_summary.selection_margin_roi_loo_min is not None
                    ):
                        influence_markers.append(
                            ("min", source_summary.selection_margin_roi_loo_min)
                        )
                    if (
                        fold.fold
                        == source_summary.selection_margin_roi_loo_max_omitted_fold
                        and source_summary.selection_margin_roi_loo_max is not None
                    ):
                        influence_markers.append(
                            ("max", source_summary.selection_margin_roi_loo_max)
                        )
                for role, loo_rho in influence_markers:
                    has_loo_influence_markers = True
                    color, dash_pattern, radius = LOO_INFLUENCE_MARKERS[role]
                    influence_tooltip = (
                        f"Omitting {source} fold {fold.fold} gives {role} "
                        f"leave-one-fold-out Spearman rho {loo_rho:.3f}; test markets "
                        f"{fold.test_markets}, spent {_format_number(fold.test_spent)} "
                        f"USDC, test window {test_window}"
                    )
                    lines.append(
                        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{radius}" '
                        f'fill="none" stroke="{color}" stroke-width="2" '
                        f'stroke-dasharray="{dash_pattern}" '
                        f'data-loo-influence="{role}" data-loo-rho="{loo_rho:.12g}" '
                        f'data-fold="{fold.fold}" data-source="{escape(source)}" '
                        f'data-test-start-ts="{fold.test_start_ts}" '
                        f'data-test-end-ts="{fold.test_end_ts}" '
                        f'data-test-markets="{fold.test_markets}" '
                        f'data-test-spent="{fold.test_spent:.12g}">'
                        f'<title>{escape(influence_tooltip)}</title></circle>'
                    )
                lines.append(
                    f'<text x="{x + 8:.1f}" y="{y - 7:.1f}" '
                    'font-family="sans-serif" font-size="9" font-weight="700" '
                    f'fill="{source_colors[source]}" pointer-events="none">'
                    f'F{fold.fold}</text>'
                )
    else:
        lines.append(
            '<text x="507.5" y="735" text-anchor="middle" '
            'font-family="sans-serif" font-size="15" fill="#566573">'
            'No paired selection margins available</text>'
        )
        lines.append(
            '<text x="507.5" y="759" text-anchor="middle" '
            'font-family="sans-serif" font-size="11" fill="#7B7D7D">'
            'Single-candidate folds have no runner-up margin.</text>'
        )

    margin_summary_parts = []
    for source in source_names:
        summary = summaries.get(source)
        if summary is None:
            continue
        rho = (
            "n/a"
            if summary.selection_margin_roi_spearman is None
            else f"{summary.selection_margin_roi_spearman:.3f}"
        )
        loo_range = (
            "n/a"
            if summary.selection_margin_roi_loo_min is None
            or summary.selection_margin_roi_loo_max is None
            else (
                f"[{summary.selection_margin_roi_loo_min:.3f},"
                f"{summary.selection_margin_roi_loo_max:.3f}]"
            )
        )
        loo_omitted_folds = (
            "n/a"
            if summary.selection_margin_roi_loo_min_omitted_fold is None
            or summary.selection_margin_roi_loo_max_omitted_fold is None
            else (
                f"F{summary.selection_margin_roi_loo_min_omitted_fold}/"
                f"F{summary.selection_margin_roi_loo_max_omitted_fold}"
            )
        )
        loo_max_abs_shift = (
            "n/a"
            if summary.selection_margin_roi_loo_max_abs_shift is None
            or summary.selection_margin_roi_loo_max_abs_shift_omitted_fold is None
            else (
                f"{summary.selection_margin_roi_loo_max_abs_shift:.3f} "
                f"at F{summary.selection_margin_roi_loo_max_abs_shift_omitted_fold}"
            )
        )
        margin_summary_parts.append(
            f"{source} rho={rho} (n={summary.selection_margin_roi_pairs}), "
            f"LOO={loo_range} "
            f"({summary.selection_margin_roi_loo_valid}/"
            f"{summary.selection_margin_roi_pairs}; "
            f"min/max omit={loo_omitted_folds}; "
            f"direction={summary.selection_margin_roi_loo_direction}), "
            f"max |shift|={loo_max_abs_shift}"
        )
    if margin_summary_parts:
        lines.append(
            '<text x="925" y="650" text-anchor="end" '
            'font-family="sans-serif" font-size="10" fill="#566573">'
            f'{escape("; ".join(margin_summary_parts))}</text>'
        )

    lines.extend(
        [
            (
                '<text x="508" y="432" text-anchor="middle" '
                'font-family="sans-serif" font-size="12" fill="#34495E">'
                "Test fold</text>"
            ),
            (
                '<text x="22" y="270" text-anchor="middle" '
                'font-family="sans-serif" font-size="12" fill="#34495E" '
                'transform="rotate(-90 22 270)">Cumulative OOS PnL (USDC)</text>'
            ),
            (
                '<text x="22" y="538" text-anchor="middle" '
                'font-family="sans-serif" font-size="12" fill="#34495E" '
                'transform="rotate(-90 22 538)">Fold OOS ROI</text>'
            ),
            (
                '<text x="22" y="732" text-anchor="middle" '
                'font-family="sans-serif" font-size="12" fill="#34495E" '
                'transform="rotate(-90 22 732)">Next-fold OOS ROI</text>'
            ),
            (
                '<text x="508" y="835" text-anchor="middle" '
                'font-family="sans-serif" font-size="12" fill="#34495E">'
                "Training selection margin</text>"
            ),
            (
                '<text x="90" y="462" font-family="sans-serif" font-size="12" '
                'font-weight="700" fill="#34495E">Fold ROI normalized by test spend</text>'
            ),
        ]
    )
    legend_x = 90
    for index, source in enumerate(sorted(series)):
        x = legend_x + index * 150
        lines.append(
            f'<line x1="{x}" y1="860" x2="{x + 24}" y2="860" '
            f'stroke="{source_colors[source]}" stroke-width="3"/>'
        )
        lines.append(
            f'<text x="{x + 30}" y="864" font-family="sans-serif" font-size="11" '
            f'fill="#34495E">{escape(source)}</text>'
        )
    cutoff_start = 420
    for index, cutoff in enumerate(run.candidate_cutoffs):
        x = cutoff_start + index * 105
        lines.append(
            f'<circle cx="{x}" cy="860" r="5" fill="{cutoff_colors[cutoff]}"/>'
        )
        lines.append(
            f'<text x="{x + 10}" y="864" font-family="sans-serif" font-size="11" '
            f'fill="#34495E">cutoff {cutoff}s</text>'
        )
    if has_drawdown_markers:
        marker_legend = [
            ("peak", "P peak", 90),
            ("trough", "T trough", 185),
            ("recovery", "R recovery", 300),
        ]
        for role, text, x in marker_legend:
            label, color = DRAWDOWN_MARKERS[role]
            lines.append(
                f'<circle cx="{x}" cy="885" r="8" fill="#FFFFFF" '
                f'stroke="{color}" stroke-width="2"/>'
            )
            lines.append(
                f'<text x="{x}" y="888" text-anchor="middle" '
                f'font-family="sans-serif" font-size="8" font-weight="700" '
                f'fill="{color}">{label}</text>'
            )
            lines.append(
                f'<text x="{x + 12}" y="889" font-family="sans-serif" '
                f'font-size="10" fill="#34495E">{text}</text>'
            )
    if has_worst_fold_markers:
        label, color = WORST_FOLD_MARKER
        lines.append(
            '<circle cx="425" cy="885" r="9" fill="none" '
            f'stroke="{color}" stroke-width="2" stroke-dasharray="3 2"/>'
        )
        lines.append(
            '<text x="425" y="888" text-anchor="middle" '
            'font-family="sans-serif" font-size="8" font-weight="700" '
            f'fill="{color}">{label}</text>'
        )
        lines.append(
            '<text x="439" y="889" font-family="sans-serif" '
            'font-size="10" fill="#34495E">W worst fold ROI</text>'
        )
    if has_benchmark_markers:
        lines.append(
            '<rect x="650" y="880" width="10" height="10" fill="#FFFFFF" '
            'stroke="#34495E" stroke-width="2"/>'
        )
        lines.append(
            '<text x="666" y="889" font-family="sans-serif" font-size="10" '
            'fill="#34495E">fixed benchmark</text>'
        )
    if has_loo_influence_markers:
        min_color, min_dash, _ = LOO_INFLUENCE_MARKERS["min"]
        max_color, max_dash, _ = LOO_INFLUENCE_MARKERS["max"]
        lines.append(
            '<circle cx="775" cy="885" r="7" fill="none" '
            f'stroke="{min_color}" stroke-width="2" stroke-dasharray="{min_dash}"/>'
        )
        lines.append(
            '<text x="787" y="889" font-family="sans-serif" font-size="10" '
            'fill="#34495E">LOO min omit</text>'
        )
        lines.append(
            '<circle cx="868" cy="885" r="8" fill="none" '
            f'stroke="{max_color}" stroke-width="2" stroke-dasharray="{max_dash}"/>'
        )
        lines.append(
            '<text x="881" y="889" font-family="sans-serif" font-size="10" '
            'fill="#34495E">LOO max omit</text>'
        )
    lines.append(
        '<text x="480" y="925" text-anchor="middle" font-family="sans-serif" '
        'font-size="11" fill="#7B7D7D">Observed fold results; no confidence bands. '
        'Selection-margin scatter is descriptive; exploratory until validated on sufficient real markets.</text>'
    )
    lines.append('</svg>')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_walk_forward_influence(run: WalkForwardRun, path: Path) -> None:
    """Write deterministic fold-level LOO influence evidence without raw market data."""
    fold_lookup = {(fold.source_kind, fold.fold): fold for fold in run.folds}
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=INFLUENCE_FIELDS, lineterminator="\n"
        )
        writer.writeheader()
        for summary in sorted(run.summaries, key=lambda row: row.source_kind):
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
            for role, fold_number, loo_rho in influence_rows:
                if fold_number is None or loo_rho is None:
                    continue
                fold = fold_lookup[(summary.source_kind, fold_number)]
                writer.writerow(
                    {
                        "source_kind": summary.source_kind,
                        "role": role,
                        "loo_direction": summary.selection_margin_roi_loo_direction,
                        "omitted_fold": fold_number,
                        "loo_rho": loo_rho,
                        "selection_margin": fold.selection_margin,
                        "test_roi": fold.test_roi,
                        "test_markets": fold.test_markets,
                        "test_spent": fold.test_spent,
                        "test_start_ts": fold.test_start_ts,
                        "test_end_ts": fold.test_end_ts,
                        "test_start_utc": _format_utc_timestamp(fold.test_start_ts),
                        "test_end_utc": _format_utc_timestamp(fold.test_end_ts),
                    }
                )


def _write_walk_forward_loo(run: WalkForwardRun, path: Path) -> None:
    """Write every valid fold-level LOO re-estimate in deterministic order."""
    fold_lookup = {(fold.source_kind, fold.fold): fold for fold in run.folds}
    summary_lookup = {summary.source_kind: summary for summary in run.summaries}
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LOO_FIELDS, lineterminator="\n")
        writer.writeheader()
        for estimate in sorted(
            run.loo_estimates, key=lambda row: (row.source_kind, row.omitted_fold)
        ):
            fold = fold_lookup[(estimate.source_kind, estimate.omitted_fold)]
            summary = summary_lookup[estimate.source_kind]
            writer.writerow(
                {
                    "source_kind": estimate.source_kind,
                    "omitted_fold": estimate.omitted_fold,
                    "full_rho": f"{summary.selection_margin_roi_spearman:.12g}",
                    "loo_rho": f"{estimate.loo_rho:.12g}",
                    "absolute_shift": (
                        f"{abs(estimate.loo_rho - summary.selection_margin_roi_spearman):.12g}"
                    ),
                    "is_max_absolute_shift": (
                        estimate.omitted_fold
                        == summary.selection_margin_roi_loo_max_abs_shift_omitted_fold
                    ),
                    "is_min": (
                        estimate.omitted_fold
                        == summary.selection_margin_roi_loo_min_omitted_fold
                    ),
                    "is_max": (
                        estimate.omitted_fold
                        == summary.selection_margin_roi_loo_max_omitted_fold
                    ),
                    "loo_direction": summary.selection_margin_roi_loo_direction,
                    "selection_margin": fold.selection_margin,
                    "test_roi": fold.test_roi,
                    "test_markets": fold.test_markets,
                    "test_spent": fold.test_spent,
                    "test_start_ts": fold.test_start_ts,
                    "test_end_ts": fold.test_end_ts,
                    "test_start_utc": _format_utc_timestamp(fold.test_start_ts),
                    "test_end_utc": _format_utc_timestamp(fold.test_end_ts),
                }
            )


def write_walk_forward_export(
    run: WalkForwardRun,
    output_dir: Path,
    *,
    software_version: str,
    database_digest: str,
    parameters: dict[str, Any],
    code_revision: str | None = None,
) -> tuple[Path, Path, Path]:
    """Write deterministic aggregate research artifacts; never include raw market data."""
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "walk_forward_manifest.json"
    folds_path = output_dir / "walk_forward_folds.csv"
    influence_path = output_dir / "walk_forward_influence.csv"
    loo_path = output_dir / "walk_forward_loo.csv"
    chart_path = output_dir / "walk_forward_oos.svg"

    write_walk_forward_chart(run, chart_path)
    _write_walk_forward_influence(run, influence_path)
    _write_walk_forward_loo(run, loo_path)

    with folds_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FOLD_FIELDS, lineterminator="\n")
        writer.writeheader()
        for fold in run.folds:
            writer.writerow(asdict(fold))

    artifacts = {
        chart_path.name: file_sha256(chart_path),
        folds_path.name: file_sha256(folds_path),
        influence_path.name: file_sha256(influence_path),
        loo_path.name: file_sha256(loo_path),
    }

    fingerprint = analysis_fingerprint(
        software_version=software_version,
        database_digest=database_digest,
        parameters=parameters,
        candidate_cutoffs=run.candidate_cutoffs,
        code_revision=code_revision,
        artifacts=artifacts,
    )

    manifest = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "analysis_fingerprint": fingerprint,
        "code_revision": code_revision,
        "software_version": software_version,
        "database_sha256": database_digest,
        "parameters": parameters,
        "candidate_cutoffs": list(run.candidate_cutoffs),
        "coverage": [asdict(row) for row in run.coverage],
        "summaries": [asdict(row) for row in run.summaries],
        "selection_stability": [asdict(row) for row in run.selection_stability],
        "train_size_sensitivity": [
            asdict(row) for row in run.train_size_sensitivity
        ],
        "block_size_robustness": [asdict(row) for row in run.robustness],
        "benchmarks": [asdict(row) for row in run.benchmarks],
        "files": {
            "chart": chart_path.name,
            "folds": folds_path.name,
            "influence": influence_path.name,
            "loo": loo_path.name,
        },
        "artifacts": artifacts,
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    return manifest_path, folds_path, chart_path
