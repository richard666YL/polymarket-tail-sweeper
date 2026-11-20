from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .backtest import WalkForwardRun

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
    "test_spent",
    "test_pnl",
    "test_roi",
]


def database_sha256(path: Path) -> str:
    """Hash the exact SQLite input without exposing its contents or local path."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_walk_forward_export(
    run: WalkForwardRun,
    output_dir: Path,
    *,
    software_version: str,
    database_digest: str,
    parameters: dict[str, Any],
) -> tuple[Path, Path]:
    """Write deterministic aggregate research artifacts; never include raw market data."""
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "walk_forward_manifest.json"
    folds_path = output_dir / "walk_forward_folds.csv"

    manifest = {
        "schema_version": 1,
        "software_version": software_version,
        "database_sha256": database_digest,
        "parameters": parameters,
        "candidate_cutoffs": list(run.candidate_cutoffs),
        "coverage": [asdict(row) for row in run.coverage],
        "summaries": [asdict(row) for row in run.summaries],
        "files": {"folds": folds_path.name},
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    with folds_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FOLD_FIELDS, lineterminator="\n")
        writer.writeheader()
        for fold in run.folds:
            writer.writerow(asdict(fold))

    return manifest_path, folds_path
