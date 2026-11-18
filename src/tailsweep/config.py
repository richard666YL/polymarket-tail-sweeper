from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    db_path: Path
    poll_interval_ms: int
    polymarket_api_key: str | None
    polymarket_api_secret: str | None
    polymarket_api_passphrase: str | None
    chainlink_api_key: str | None

    @property
    def has_official_twap_credentials(self) -> bool:
        return all(
            (
                self.polymarket_api_key,
                self.polymarket_api_secret,
                self.polymarket_api_passphrase,
                self.chainlink_api_key,
            )
        )


def load_settings() -> Settings:
    load_dotenv()
    db_path = Path(os.getenv("TAILSWEEP_DB", "data/tailsweep.db"))
    interval = int(os.getenv("BOOK_POLL_INTERVAL_MS", "250"))
    if interval < 100:
        raise ValueError("BOOK_POLL_INTERVAL_MS must be >= 100")
    return Settings(
        db_path=db_path,
        poll_interval_ms=interval,
        polymarket_api_key=os.getenv("POLYMARKET_API_KEY") or None,
        polymarket_api_secret=os.getenv("POLYMARKET_API_SECRET") or None,
        polymarket_api_passphrase=os.getenv("POLYMARKET_API_PASSPHRASE") or None,
        chainlink_api_key=os.getenv("CHAINLINK_API_KEY") or None,
    )
