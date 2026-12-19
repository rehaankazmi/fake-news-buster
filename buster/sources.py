"""Discover new videos and articles from configured sources."""
from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin

import feedparser
import requests
from bs4 import BeautifulSoup

from .config import settings

log = logging.getLogger(__name__)
UA = {"User-Agent": "Mozilla/5.0 (compatible; FakeNewsBuster/0.1)", "Accept-Language": "en-IN,en;q=0.9,hi;q=0.8"}
CHANNEL_ID_RE = re.compile(r'"(?:externalId|channelId|browseId)":"(UC[\w-]{22})"')
CANONICAL_RE = re.compile(r'youtube\.com/channel/(UC[\w-]{22})')


@dataclass
class Item:
    """A video or article that may contain claims."""
    id: str                    # "yt:<videoId>" or "web:<url>"
    source_name: str
    source_kind: str           # politician | tv
    party: str | None
    title: str
    url: str
    published: str             # ISO 8601
    description: str = ""
    video_id: str | None = None
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


# ---------- YouTube ----------

def _channel_cache_path():
    return settings.data_dir / "channel_ids.json"


def resolve_channel_id(handle: str, session: requests.Session | None = None) -> str | None:
    """Turn '@aajtak' into 'UC…' by reading the channel page. Results are cached."""
    cache_file = _channel_cache_path()
    cache = json.loads(cache_file.read_text()) if cache_file.exists() else {}
    if handle in cache:
        return cache[handle]
    s = session or requests.Session()
    try:
        r = s.get(f"https://www.youtube.com/{handle}", headers=UA, timeout=20,
                  cookies={"CONSENT": "YES+1"})
        r.raise_for_status()
    except requests.RequestException as e:
        log.warning("Could not load YouTube page for %s: %s", handle, e)
        return None
    m = CANONICAL_RE.search(r.text) or CHANNEL_ID_RE.search(r.text)
    if not m:
        log.warning("No channel id found on page for %s", handle)
        return None
    cache[handle] = m.group(1)
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(cache, indent=2, sort_keys=True))
    return m.group(1)


def parse_youtube_feed(xml: str | bytes, src: dict) -> list[Item]:
    feed = feedparser.parse(xml)
    items = []
    for e in feed.entries:
        vid = e.get("yt_videoid")
        if not vid:
            continue
        link = e.get("link") or f"https://www.youtube.com/watch?v={vid}"
        items.append(Item(
            id=f"yt:{vid}",
            source_name=src["name"],
            source_kind=src.get("kind", "tv"),
            party=src.get("party"),
            title=e.get("title", ""),
            url=link,
            published=e.get("published", ""),
            description=(e.get("media_description") or e.get("summary") or "")[:1500],
            video_id=vid,
            extra={"is_short": "/shorts/" in link},
        ))
    return items


def youtube_items(src: dict, session: requests.Session) -> list[Item]:
    cid = src.get("channel_id") or resolve_channel_id(src["handle"], session)
    if not cid:
        return []
    try:
        r = session.get(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}", headers=UA, timeout=20)
        r.raise_for_status()
    except requests.RequestException as e:
        log.warning("Feed failed for %s: %s", src["name"], e)
        return []
    return parse_youtube_feed(r.content, src)


# ---------- Party / channel websites ----------

def parse_listing(html: str, src: dict) -> list[Item]:
    soup = BeautifulSoup(html, "html.parser")
    pat = re.compile(src["link_pattern"])
    seen, items = set(), []
    for a in soup.find_all("a", href=True):
        href = urljoin(src["list_url"], a["href"])
        title = " ".join(a.get_text(" ").split())
        if not pat.search(href) or href.rstrip("/") == src["list_url"].rstrip("/") or href in seen or len(title) < 15:
            continue
        seen.add(href)
        items.append(Item(id=f"web:{href}", source_name=src["name"], source_kind=src.get("kind", "politician"),
                          party=src.get("party"), title=title, url=href,
                          published=datetime.now(timezone.utc).isoformat()))
    return items[:20]


def web_items(src: dict, session: requests.Session) -> list[Item]:
    try:
        r = session.get(src["list_url"], headers=UA, timeout=25)
        r.raise_for_status()
    except requests.RequestException as e:
        log.warning("Listing failed for %s: %s", src["name"], e)
        return []
    return parse_listing(r.text, src)


# ---------- Discovery ----------

def _is_recent(published: str, hours: int) -> bool:
    if not published:
        return True
    try:
        dt = datetime.fromisoformat(published.replace("Z", "+00:00"))
    except ValueError:
        return True
    return dt >= datetime.now(timezone.utc) - timedelta(hours=hours)


def discover(seen: set[str]) -> list[Item]:
    cfg = settings.load_sources()
    session = requests.Session()
    found: list[Item] = []
    for src in cfg.get("youtube", []):
        if src.get("enabled", True):
            found += youtube_items(src, session)
    for src in cfg.get("web", []):
        if src.get("enabled", True):
            found += web_items(src, session)
    fresh = [i for i in found if i.id not in seen and _is_recent(i.published, settings.lookback_hours)
             and not i.extra.get("is_short")]
    log.info("Discovered %d items, %d new and recent", len(found), len(fresh))
    return fresh
