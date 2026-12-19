"""Fetch the words spoken in a video (transcript) or written in an article."""
from __future__ import annotations

import logging
import re
from urllib.parse import parse_qs, urlparse

import requests
from bs4 import BeautifulSoup
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import RequestBlocked
from youtube_transcript_api.proxies import GenericProxyConfig, WebshareProxyConfig

from .config import settings
from .sources import UA, Item

log = logging.getLogger(__name__)
LANGS = ["hi", "en", "en-IN", "hi-IN", "mr", "bn", "ta", "te", "gu", "kn", "ml", "pa", "ur"]


def _ytt() -> YouTubeTranscriptApi:
    if settings.webshare_user and settings.webshare_pass:
        return YouTubeTranscriptApi(proxy_config=WebshareProxyConfig(
            proxy_username=settings.webshare_user, proxy_password=settings.webshare_pass))
    if settings.http_proxy:
        return YouTubeTranscriptApi(proxy_config=GenericProxyConfig(
            http_url=settings.http_proxy, https_url=settings.http_proxy))
    return YouTubeTranscriptApi()


def fmt_ts(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:d}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:d}:{s % 60:02d}"


def video_transcript(video_id: str) -> tuple[str, str] | None:
    """Return (timestamped transcript, language code) or None if YouTube has none."""
    try:
        tlist = _ytt().list(video_id)
        try:
            t = tlist.find_transcript(LANGS)
        except Exception:
            t = next(iter(tlist))
        fetched = t.fetch()
    except RequestBlocked:
        log.warning("YouTube blocked the transcript request for %s. Set WEBSHARE_PROXY_USERNAME/PASSWORD "
                    "(see README) or run the scan from a home connection.", video_id)
        return None
    except Exception as e:  # library raises many specific types; any failure means "no transcript"
        log.warning("No transcript for %s: %s", video_id, type(e).__name__)
        return None
    lines, last_mark = [], -999.0
    buf: list[str] = []
    for snip in fetched:
        if snip.start - last_mark >= 30:  # timestamp roughly every 30 seconds keeps it compact
            if buf:
                lines.append(" ".join(buf))
                buf = []
            buf.append(f"[{fmt_ts(snip.start)}]")
            last_mark = snip.start
        buf.append(snip.text.replace("\n", " "))
    if buf:
        lines.append(" ".join(buf))
    text = "\n".join(lines)
    return text[: settings.max_transcript_chars], t.language_code


def article_text(url: str) -> str | None:
    try:
        r = requests.get(url, headers=UA, timeout=25)
        r.raise_for_status()
    except requests.RequestException as e:
        log.warning("Article fetch failed %s: %s", url, e)
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form", "noscript"]):
        tag.decompose()
    main = soup.find("article") or soup.find("main") or soup.body or soup
    text = re.sub(r"\n{3,}", "\n\n", main.get_text("\n", strip=True))
    return text[: settings.max_transcript_chars] if len(text) > 200 else None


def youtube_id_from_url(url: str) -> str | None:
    u = urlparse(url)
    if u.hostname and u.hostname.endswith("youtu.be"):
        return u.path.lstrip("/").split("/")[0] or None
    if u.hostname and "youtube.com" in u.hostname:
        if u.path == "/watch":
            return parse_qs(u.query).get("v", [None])[0]
        m = re.match(r"/(?:shorts|live|embed)/([\w-]{11})", u.path)
        if m:
            return m.group(1)
    return None


def fetch_content(item: Item) -> tuple[str, str] | None:
    """Return (text, language) for an item, or None if nothing usable."""
    if item.video_id:
        return video_transcript(item.video_id)
    text = article_text(item.url)
    return (text, "auto") if text else None
