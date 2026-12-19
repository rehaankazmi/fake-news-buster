"""JSON-file storage. Everything lives in the repo so the static site can read it."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from .config import settings

PRICE_IN, PRICE_OUT, PRICE_SEARCH = 4.0, 20.0, 0.01  # USD per 1M tokens / per search (Opus 5.5)


def _read(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def claim_id(text: str) -> str:
    return "c" + datetime.now(timezone.utc).strftime("%y%m%d") + hashlib.sha1(text.encode()).hexdigest()[:6]


class Store:
    def __init__(self):
        self.claims_path = settings.site_data_dir / "claims.json"
        self.meta_path = settings.site_data_dir / "meta.json"
        self.seen_path = settings.data_dir / "seen.json"
        self.runs_path = settings.data_dir / "runs.jsonl"
        self.claims: list[dict] = _read(self.claims_path, [])
        self.seen: set[str] = set(_read(self.seen_path, []))

    # claims
    def by_id(self, cid: str) -> dict | None:
        return next((c for c in self.claims if c["id"] == cid), None)

    def recent_for_dedupe(self, n: int = 150) -> list[dict]:
        return [{"id": c["id"], "claim_en": c["claim_en"]} for c in self.claims[:n]]

    def add_claim(self, claim: dict) -> None:
        self.claims.insert(0, claim)
        self.save()

    def add_mention(self, cid: str, mention: dict) -> bool:
        c = self.by_id(cid)
        if not c:
            return False
        if any(m.get("url") == mention.get("url") for m in c.setdefault("mentions", [])) or c.get("url") == mention.get("url"):
            return True
        c["mentions"].append(mention)
        c["last_seen"] = mention.get("published") or now_iso()
        self.save()
        return True

    def save(self) -> None:
        self.claims = self.claims[:5000]
        _write(self.claims_path, self.claims)
        _write(self.seen_path, sorted(self.seen)[-20000:])

    # runs
    def log_run(self, summary: dict) -> None:
        self.runs_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.runs_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(summary, ensure_ascii=False) + "\n")
        _write(self.meta_path, {"last_run": summary, "total_claims": len(self.claims), "updated": now_iso()})


def cost_usd(usage: dict) -> float:
    return round(usage.get("input_tokens", 0) / 1e6 * PRICE_IN + usage.get("output_tokens", 0) / 1e6 * PRICE_OUT
                 + usage.get("searches", 0) * PRICE_SEARCH, 4)
