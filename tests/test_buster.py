import json
from types import SimpleNamespace as NS

import pytest

from buster import config


@pytest.fixture(autouse=True)
def tmp_data(tmp_path, monkeypatch):
    monkeypatch.setattr(config.settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(config.settings, "site_data_dir", tmp_path / "site")
    yield tmp_path


FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/" xmlns="http://www.w3.org/2005/Atom">
 <entry><id>yt:video:abcdefghijk</id><yt:videoId>abcdefghijk</yt:videoId>
  <title>Halla Bol debate</title><link rel="alternate" href="https://www.youtube.com/watch?v=abcdefghijk"/>
  <published>2026-12-18T10:00:00+00:00</published>
  <media:group><media:description>Prime time debate</media:description></media:group></entry>
 <entry><id>yt:video:shortshortx</id><yt:videoId>shortshortx</yt:videoId>
  <title>clip</title><link rel="alternate" href="https://www.youtube.com/shorts/shortshortx"/>
  <published>2026-12-18T11:00:00+00:00</published></entry>
</feed>"""


def test_parse_youtube_feed():
    from buster.sources import parse_youtube_feed
    items = parse_youtube_feed(FEED, {"name": "Aaj Tak", "kind": "tv"})
    assert [i.video_id for i in items] == ["abcdefghijk", "shortshortx"]
    assert items[0].description == "Prime time debate"
    assert items[1].extra["is_short"] is True


def test_parse_listing():
    from buster.sources import parse_listing
    html = '<a href="/pressreleases/statement-by-national-president-on-budget">Statement by National President on budget</a>' \
           '<a href="/about">About us page link text</a><a href="/pressreleases/x">short</a>'
    items = parse_listing(html, {"name": "BJP", "list_url": "https://www.bjp.org/pressreleases", "link_pattern": "/pressreleases/"})
    assert len(items) == 1 and items[0].url.startswith("https://www.bjp.org/pressreleases/statement")


@pytest.mark.parametrize("url,vid", [
    ("https://www.youtube.com/watch?v=abcdefghijk&t=3", "abcdefghijk"),
    ("https://youtu.be/abcdefghijk", "abcdefghijk"),
    ("https://www.youtube.com/live/abcdefghijk?si=x", "abcdefghijk"),
    ("https://example.com/a", None)])
def test_youtube_id(url, vid):
    from buster.content import youtube_id_from_url
    assert youtube_id_from_url(url) == vid


def test_watch_url_and_timestamps():
    from buster.pipeline import _ts_seconds, _watch_url
    from buster.sources import Item
    assert _ts_seconds("1:02:03") == 3723 and _ts_seconds("4:05") == 245 and _ts_seconds("x") is None
    it = Item(id="yt:v", source_name="s", source_kind="tv", party=None, title="t", url="u", published="", video_id="v")
    assert _watch_url(it, "1:00") == "https://www.youtube.com/watch?v=v&t=57s"


def test_store_mentions_dedupe():
    from buster.store import Store
    s = Store()
    s.add_claim({"id": "c1", "claim_en": "x", "url": "a", "mentions": []})
    assert s.add_mention("c1", {"url": "b", "source_name": "Zee"})
    assert s.add_mention("c1", {"url": "b", "source_name": "Zee"})  # same link not added twice
    assert s.add_mention("c1", {"url": "a"})                        # original link not added
    assert not s.add_mention("nope", {"url": "c"})
    assert len(Store().by_id("c1")["mentions"]) == 1


class FakeStream:
    def __init__(self, resp): self.resp = resp
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def get_final_message(self): return self.resp


def _usage(): return NS(input_tokens=1000, output_tokens=100, cache_read_input_tokens=0,
                        cache_creation_input_tokens=0, server_tool_use=NS(web_search_requests=2))


def test_fact_check_loop_filters_unseen_sources(monkeypatch):
    from buster import llm
    search_result = NS(type="web_search_tool_result", content=[NS(url="https://mospi.gov.in/plfs")], citations=None)
    paused = NS(stop_reason="pause_turn", content=[search_result], usage=_usage(), container=None)
    verdict = NS(type="tool_use", name="submit_verdict", id="t1", citations=None, input={
        "verdict": "false", "confidence": "high", "headline": "h", "explanation": "e", "what_is_true": "w",
        "sources": [{"title": "PLFS", "url": "https://mospi.gov.in/plfs", "publisher": "MoSPI"},
                    {"title": "made up", "url": "https://invented.example/x", "publisher": "?"}],
        "prior_fact_checks": []})
    done = NS(stop_reason="tool_use", content=[verdict], usage=_usage(), container=None)
    calls = []
    responses = iter([paused, done])
    fake = NS(beta=NS(messages=NS(stream=lambda **kw: (calls.append(kw), FakeStream(next(responses)))[1])))
    monkeypatch.setattr(llm, "_client", fake)
    out = llm.fact_check({"claim_en": "Unemployment is zero"})
    assert out["verdict"] == "false"
    assert [s["url"] for s in out["sources"]] == ["https://mospi.gov.in/plfs"]
    assert len(calls) == 2 and calls[1]["messages"][-1]["role"] == "assistant"  # resumed the paused turn
    assert calls[0]["fallbacks"] == "default" and calls[0]["model"] == config.settings.model


def test_fact_check_refusal(monkeypatch):
    from buster import llm
    r = NS(stop_reason="refusal", content=[], usage=_usage(), container=None)
    monkeypatch.setattr(llm, "_client", NS(beta=NS(messages=NS(stream=lambda **kw: FakeStream(r)))))
    assert llm.fact_check({"claim_en": "x"})["verdict"] == "unverifiable"


def test_pipeline_end_to_end_offline(monkeypatch):
    """Discovery -> triage -> transcript -> extraction -> check -> store, with network and Claude faked."""
    from buster import llm, pipeline
    from buster.sources import Item
    items = [Item(id="yt:abcdefghijk", source_name="Aaj Tak", source_kind="tv", party=None, title="Debate",
                  url="https://www.youtube.com/watch?v=abcdefghijk", published="2026-12-18T10:00:00+00:00",
                  video_id="abcdefghijk")]
    monkeypatch.setattr(pipeline, "discover", lambda seen: items)
    monkeypatch.setattr(pipeline, "fetch_content", lambda it: ("[0:00] बेरोज़गारी शून्य है", "hi"))
    monkeypatch.setattr(llm, "triage", lambda c, n: [0])
    claim = llm.ExtractedClaim(quote_original="बेरोज़गारी शून्य है", claim_en="Unemployment in India is zero.",
                               speaker="Panelist", speaker_role="Spokesperson", speaker_party="Unknown",
                               timestamp="0:00", topic="jobs", check_worthiness=5, why_checkworthy="stat", duplicate_of="")
    low = claim.model_copy(update={"check_worthiness": 1, "claim_en": "trivial"})
    monkeypatch.setattr(llm, "extract_claims", lambda *a: llm.Extraction(summary_en="s", language="hi", claims=[claim, low]))
    monkeypatch.setattr(llm, "fact_check", lambda c: {"verdict": "false", "confidence": "high", "headline": "h",
                        "explanation": "e", "what_is_true": "", "sources": [], "prior_fact_checks": []})
    out = pipeline.run_daily()
    assert out["checked"] == 1 and out["picked"] == 1
    data = json.loads((config.settings.site_data_dir / "claims.json").read_text())
    assert data[0]["watch_url"].endswith("&t=0s") and data[0]["verdict"] == "false"
    assert "yt:abcdefghijk" in json.loads((config.settings.data_dir / "seen.json").read_text())
