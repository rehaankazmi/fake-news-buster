"""Settings, read from environment variables with sensible defaults."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    model: str = os.environ.get("BUSTER_MODEL", "claude-opus-5-5")
    # Caps that keep the daily bill predictable.
    max_items_per_run: int = _int("BUSTER_MAX_ITEMS", 6)        # videos/articles analysed per run
    max_claims_per_item: int = _int("BUSTER_MAX_CLAIMS_PER_ITEM", 3)
    max_checks_per_run: int = _int("BUSTER_MAX_CHECKS", 12)     # fact-checks per run
    max_searches_per_check: int = _int("BUSTER_MAX_SEARCHES", 4)
    lookback_hours: int = _int("BUSTER_LOOKBACK_HOURS", 36)
    max_transcript_chars: int = _int("BUSTER_MAX_TRANSCRIPT_CHARS", 120_000)
    data_dir: Path = Path(os.environ.get("BUSTER_DATA_DIR", ROOT / "data"))
    site_data_dir: Path = Path(os.environ.get("BUSTER_SITE_DATA_DIR", ROOT / "docs" / "data"))
    sources_file: Path = Path(os.environ.get("BUSTER_SOURCES", ROOT / "config" / "sources.yaml"))
    # Optional proxy for YouTube transcripts (cloud IPs are often blocked by YouTube).
    webshare_user: str | None = os.environ.get("WEBSHARE_PROXY_USERNAME") or None
    webshare_pass: str | None = os.environ.get("WEBSHARE_PROXY_PASSWORD") or None
    http_proxy: str | None = os.environ.get("YT_PROXY_URL") or None
    sources: dict = field(default_factory=dict)

    def load_sources(self) -> dict:
        if not self.sources:
            with open(self.sources_file, encoding="utf-8") as f:
                self.sources = yaml.safe_load(f) or {}
        return self.sources


settings = Settings()
