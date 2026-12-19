"""The daily scan and the on-demand checks."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import requests

from . import llm
from .config import settings
from .content import fetch_content, youtube_id_from_url
from .sources import UA, Item, discover
from .store import Store, claim_id, cost_usd, now_iso

log = logging.getLogger(__name__)


def _ts_seconds(ts: str) -> int | None:
    try:
        parts = [int(p) for p in ts.strip().split(":")]
    except ValueError:
        return None
    secs = 0
    for p in parts:
        secs = secs * 60 + p
    return secs


def _watch_url(item: Item, ts: str) -> str:
    if item.video_id:
        s = _ts_seconds(ts) if ts else None
        return f"https://www.youtube.com/watch?v={item.video_id}" + (f"&t={max(s - 3, 0)}s" if s is not None else "")
    return item.url


def process_item(store: Store, item: Item, claims_limit: int, checks_left: int, totals: dict) -> int:
    """Extract and check claims from one item. Returns how many fact-checks it used."""
    got = fetch_content(item)
    if not got:
        totals["no_content"] += 1
        return 0
    text, lang = got
    meta = item.to_dict()
    ext = llm.extract_claims(meta, text, store.recent_for_dedupe(), claims_limit)
    totals["analysed"] += 1
    if not ext:
        return 0
    used = 0
    for c in ext.claims:
        if c.check_worthiness < 3:
            continue
        base = {
            "item_id": item.id, "source_name": item.source_name, "source_kind": item.source_kind,
            "channel_party": item.party, "title": item.title, "url": item.url, "video_id": item.video_id,
            "timestamp": c.timestamp, "watch_url": _watch_url(item, c.timestamp), "published": item.published,
            "speaker": c.speaker, "speaker_role": c.speaker_role, "speaker_party": c.speaker_party,
        }
        if c.duplicate_of and store.add_mention(c.duplicate_of, {**base, "quote_original": c.quote_original}):
            totals["repeats"] += 1
            continue
        if used >= checks_left:
            break
        claim = {**base, "quote_original": c.quote_original, "claim_en": c.claim_en, "topic": c.topic,
                 "check_worthiness": c.check_worthiness, "language": ext.language or lang,
                 "item_summary": ext.summary_en, "context": c.why_checkworthy}
        log.info("Checking: %s", c.claim_en)
        verdict = llm.fact_check(claim)
        claim.update(verdict, id=claim_id(c.claim_en + item.id), checked_at=now_iso(), mentions=[])
        claim.pop("context", None)
        store.add_claim(claim)
        totals["checked"] += 1
        used += 1
    return used


def _new_totals() -> dict:
    return {"started": now_iso(), "discovered": 0, "picked": 0, "analysed": 0, "no_content": 0,
            "checked": 0, "repeats": 0}


def run_daily(dry_run: bool = False) -> dict:
    store = Store()
    items = discover(store.seen)
    totals = _new_totals()
    totals["discovered"] = len(items)
    cands = [{"idx": i, "kind": it.source_kind, "source": it.source_name, "title": it.title,
              "description": it.description} for i, it in enumerate(items)]
    if dry_run:
        for c in cands:
            print(f'{c["idx"]:3d} [{c["kind"]:10s}] {c["source"]:25s} {c["title"][:90]}')
        return totals
    # Pick extra candidates: some videos have no captions or are blocked, so we move down the list
    # until max_items_per_run items have actually been analysed.
    picks = llm.triage(cands, settings.max_items_per_run * 3) if cands else []
    totals["picked"] = len(picks)
    checks_left = settings.max_checks_per_run
    for idx in picks:
        if checks_left <= 0 or totals["analysed"] >= settings.max_items_per_run:
            break
        try:
            checks_left -= process_item(store, items[idx], settings.max_claims_per_item, checks_left, totals)
        except Exception:
            log.exception("Failed on %s", items[idx].url)
    store.seen.update(it.id for it in items)  # don't re-triage what we've already seen
    store.save()
    return _finish(store, totals)


def _finish(store: Store, totals: dict) -> dict:
    totals["finished"] = now_iso()
    totals["usage"] = dict(llm.USAGE)
    totals["est_cost_usd"] = cost_usd(totals["usage"])
    store.log_run(totals)
    log.info("Run summary: %s", totals)
    return totals


def check_url(url: str, claims_limit: int = 5) -> dict:
    store = Store()
    vid = youtube_id_from_url(url)
    title, author = url, "Submitted link"
    if vid:
        try:
            r = requests.get("https://www.youtube.com/oembed", params={"url": url, "format": "json"},
                             headers=UA, timeout=15)
            r.raise_for_status()
            title, author = r.json().get("title", url), r.json().get("author_name", author)
        except requests.RequestException:
            pass
    item = Item(id=f"yt:{vid}" if vid else f"web:{url}", source_name=author, source_kind="submitted",
                party=None, title=title, url=url, published=datetime.now(timezone.utc).isoformat(), video_id=vid)
    totals = _new_totals()
    totals["discovered"] = totals["picked"] = 1
    process_item(store, item, claims_limit, claims_limit, totals)
    store.seen.add(item.id)
    store.save()
    return _finish(store, totals)


def check_claim(text: str) -> dict:
    store = Store()
    claim = {"claim_en": text, "quote_original": text, "speaker": "Submitted by a reader",
             "speaker_role": "", "speaker_party": "Unknown", "source_name": "Reader submission",
             "source_kind": "submitted", "channel_party": None, "title": "Reader-submitted claim", "url": "",
             "video_id": None, "timestamp": "", "watch_url": "", "published": now_iso(), "topic": "other",
             "check_worthiness": 3, "language": "auto", "item_summary": ""}
    verdict = llm.fact_check(claim)
    totals = _new_totals()
    claim.update(verdict, id=claim_id(text), checked_at=now_iso(), mentions=[], item_id="manual")
    store.add_claim(claim)
    totals["checked"] = 1
    return _finish(store, totals)
