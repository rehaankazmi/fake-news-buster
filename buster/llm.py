"""Claude calls: triage new items, extract claims, and fact-check each claim with web search."""
from __future__ import annotations

import json
import logging
import os
from typing import Literal

import anthropic
from pydantic import BaseModel

from .config import settings

log = logging.getLogger(__name__)
FALLBACK_BETA = "server-side-fallback-2026-07-01"
_client: anthropic.Anthropic | None = None
USAGE = {"input_tokens": 0, "output_tokens": 0, "searches": 0}  # running total for this process


def _track(resp) -> None:
    u = resp.usage
    USAGE["input_tokens"] += (u.input_tokens or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0) \
        + (getattr(u, "cache_creation_input_tokens", 0) or 0)
    USAGE["output_tokens"] += u.output_tokens or 0
    stu = getattr(u, "server_tool_use", None)
    USAGE["searches"] += (getattr(stu, "web_search_requests", 0) or 0) if stu else 0


def client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip().strip('"').strip("'")
        if os.environ.get("GITHUB_ACTIONS") and not key.startswith("sk-ant-api"):
            log.error("ANTHROPIC_API_KEY doesn't look like an API key (they start with sk-ant-api). "
                      "Create one at console.anthropic.com -> API keys.")
        _client = anthropic.Anthropic(api_key=key or None, max_retries=4)
    return _client


# ---------------------------------------------------------------- triage

class Pick(BaseModel):
    idx: int
    reason: str


class Triage(BaseModel):
    picks: list[Pick]


TRIAGE_SYSTEM = """You help an independent, non-partisan Indian fact-checking service decide which new
videos and articles to analyse today. You see titles and descriptions only.
Pick the items most likely to contain specific, checkable factual claims made by politicians or on
national TV: speeches, rallies, press conferences, parliament speeches, prime-time debates, interviews.
Prefer full-length speeches and debates over clips, trailers, horoscope, sports, entertainment,
weather or crime-scene reports. Spread picks across parties and channels so no side is over-represented.
Never pick more than the number you are asked for."""


def triage(candidates: list[dict], limit: int) -> list[int]:
    if len(candidates) <= limit:
        return [c["idx"] for c in candidates]
    listing = "\n".join(
        f'{c["idx"]}. [{c["kind"]} | {c["source"]}] {c["title"]} :: {c["description"][:200]}'
        for c in candidates)
    resp = client().beta.messages.parse(
        model=settings.model, max_tokens=4000,
        output_config={"effort": "low"},
        betas=[FALLBACK_BETA], fallbacks="default",
        system=TRIAGE_SYSTEM,
        messages=[{"role": "user", "content": f"Pick up to {limit} items.\n\n{listing}"}],
        output_format=Triage,
    )
    _track(resp)
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        log.warning("Triage declined; falling back to newest items")
        return [c["idx"] for c in candidates[:limit]]
    valid = {c["idx"] for c in candidates}
    picks = [p.idx for p in resp.parsed_output.picks if p.idx in valid]
    return list(dict.fromkeys(picks))[:limit]


# ---------------------------------------------------------------- extraction

class ExtractedClaim(BaseModel):
    quote_original: str
    claim_en: str
    speaker: str
    speaker_role: str
    speaker_party: str
    timestamp: str
    topic: str
    check_worthiness: int
    why_checkworthy: str
    duplicate_of: str


class Extraction(BaseModel):
    summary_en: str
    language: str
    claims: list[ExtractedClaim]


EXTRACT_SYSTEM = """You extract check-worthy factual claims from Indian political speeches, press releases
and TV news debates for an independent, non-partisan fact-checking service. Content is often in Hindi
or Hinglish; read it in its original language.

A check-worthy claim is a specific statement of fact that can be verified against public evidence:
statistics, money amounts, dates, rankings, what a law or scheme does, what someone said or did,
historical events, comparisons ("highest ever", "doubled since 2014"). Skip opinions, promises about
the future, slogans, insults, rhetorical questions and vague praise or criticism.

For each claim:
- quote_original: the words as spoken or written, in the original language and script (short).
- claim_en: a single self-contained English sentence that someone could fact-check without the video.
  Name who/what and the time period. Keep the speaker's meaning; do not strengthen or soften it.
- speaker / speaker_role / speaker_party: who made the claim. Auto-captions do not label speakers, so in
  debates infer from context (anchor introductions, "X ji, aap bataiye"). If you cannot tell who said it,
  use "Unidentified speaker" and party "Unknown". Never guess a named person. The anchor is "Anchor".
  For party-channel speeches the main speaker is usually named in the title.
- timestamp: the nearest [m:ss] or [h:mm:ss] marker before the claim, without brackets; "" for articles.
- topic: one of economy, jobs, prices, agriculture, health, education, infrastructure, security,
  foreign-policy, religion-communal, caste, elections, governance, law-courts, history, environment, other.
- check_worthiness: 1-5; 5 = specific, consequential, widely repeated or likely false; 1 = trivial.
- duplicate_of: if the claim says the same thing as one in RECENTLY CHECKED CLAIMS, that claim's id; else "".

Return at most the requested number of claims, highest check_worthiness first. Return an empty list if
there are no check-worthy claims. Be even-handed: apply the same bar to every party and channel."""


def extract_claims(item_meta: dict, text: str, recent: list[dict], limit: int) -> Extraction | None:
    recent_block = "\n".join(f'{r["id"]}: {r["claim_en"]}' for r in recent[-150:]) or "(none)"
    user = (
        f"SOURCE: {item_meta['source_name']} ({item_meta['source_kind']})\n"
        f"TITLE: {item_meta['title']}\nURL: {item_meta['url']}\nPUBLISHED: {item_meta['published']}\n"
        f"DESCRIPTION: {item_meta.get('description', '')[:800]}\n\n"
        f"RECENTLY CHECKED CLAIMS:\n{recent_block}\n\n"
        f"Extract up to {limit} claims from this content:\n<content>\n{text}\n</content>"
    )
    with client().beta.messages.stream(
        model=settings.model, max_tokens=16000,
        output_config={"effort": "medium"},
        betas=[FALLBACK_BETA], fallbacks="default",
        system=EXTRACT_SYSTEM,
        messages=[{"role": "user", "content": user}],
        output_format=Extraction,
    ) as stream:
        resp = stream.get_final_message()
    _track(resp)
    if resp.stop_reason == "refusal":
        log.warning("Extraction declined for %s", item_meta["id"])
        return None
    out = resp.parsed_output
    if out:
        out.claims = sorted(out.claims, key=lambda c: -c.check_worthiness)[:limit]
    return out


# ---------------------------------------------------------------- fact-checking

Verdict = Literal["true", "mostly_true", "misleading", "false", "unverifiable"]

VERDICT_TOOL = {
    "name": "submit_verdict",
    "description": "Submit the final fact-check verdict once research is complete. Call exactly once.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["verdict", "confidence", "headline", "explanation", "what_is_true",
                     "sources", "prior_fact_checks"],
        "properties": {
            "verdict": {"type": "string", "enum": ["true", "mostly_true", "misleading", "false", "unverifiable"]},
            "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
            "headline": {"type": "string", "description": "One plain sentence, at most 20 words, a reader can share."},
            "explanation": {"type": "string", "description": "2-4 sentences: what the evidence shows and why the verdict."},
            "what_is_true": {"type": "string", "description": "The accurate figure or fact, if different from the claim; else empty."},
            "sources": {
                "type": "array",
                "description": "Pages you actually read in search results, best first (max 6).",
                "items": {"type": "object", "additionalProperties": False,
                          "required": ["title", "url", "publisher"],
                          "properties": {"title": {"type": "string"}, "url": {"type": "string"},
                                         "publisher": {"type": "string"}}},
            },
            "prior_fact_checks": {
                "type": "array",
                "description": "Existing fact-checks of this claim by established fact-checkers, if found.",
                "items": {"type": "object", "additionalProperties": False,
                          "required": ["publisher", "url", "verdict"],
                          "properties": {"publisher": {"type": "string"}, "url": {"type": "string"},
                                         "verdict": {"type": "string"}}},
            },
        },
    },
}

FACTCHECK_SYSTEM = """You are a careful, non-partisan fact-checker for Indian politics and news. Check one claim.

Method:
1. Search for primary evidence first: official data and documents (MoSPI, RBI, PIB, Union Budget,
   ministry dashboards, data.gov.in, Census, NFHS, NCRB, PLFS, CMIE, Election Commission, Lok Sabha /
   Rajya Sabha Q&A, court judgments, gazette notifications), then reputable reporting.
2. Look for existing fact-checks by IFCN-signatory or established Indian fact-checkers (Alt News, BOOM,
   Factly, Newschecker, PTI Fact Check, India Today Fact Check, Vishvas News, The Quint WebQoof,
   Logically Facts, NewsMobile, PIB Fact Check for government-related rumours) and weigh them on their evidence.
3. Judge the claim as the speaker meant it, in the time frame they meant.

Verdicts:
- true: accurate, nothing important missing.
- mostly_true: accurate but needs a small clarification or the numbers are slightly off.
- misleading: contains some truth but omits context, cherry-picks, or implies something false.
- false: contradicted by reliable evidence.
- unverifiable: no reliable public evidence either way (say what is missing). Use it rather than guess.

Rules: Apply exactly the same standard whatever the party, channel or ideology. Cite only pages you saw in
search results; never invent URLs. Write plainly for a general Indian reader. When done, call
submit_verdict once; do not write a separate answer."""


def _seen_urls(content) -> set[str]:
    urls: set[str] = set()
    for b in content:
        t = getattr(b, "type", "")
        if t == "web_search_tool_result" and isinstance(getattr(b, "content", None), list):
            urls.update(r.url for r in b.content if getattr(r, "url", None))
        for c in getattr(b, "citations", None) or []:
            if getattr(c, "url", None):
                urls.add(c.url)
    return urls


def fact_check(claim: dict) -> dict:
    """Research one claim. Returns the verdict dict plus bookkeeping fields."""
    user = (f"CLAIM: {claim['claim_en']}\n"
            f"ORIGINAL WORDS: {claim.get('quote_original', '')}\n"
            f"SAID BY: {claim.get('speaker', '')} ({claim.get('speaker_role', '')}, {claim.get('speaker_party', '')})\n"
            f"WHERE / WHEN: {claim.get('source_name', '')}, {claim.get('published', '')[:10]}\n"
            f"CONTEXT: {claim.get('context', '')}")
    tools = [
        {"type": "web_search_20260318", "name": "web_search", "max_uses": settings.max_searches_per_check,
         "user_location": {"type": "approximate", "country": "IN", "timezone": "Asia/Kolkata"}},
        VERDICT_TOOL,
    ]
    messages: list[dict] = [{"role": "user", "content": user}]
    seen: set[str] = set()
    container_id = None
    for _ in range(8):
        kwargs = dict(model=settings.model, max_tokens=16000, output_config={"effort": "medium"},
                      betas=[FALLBACK_BETA], fallbacks="default", system=FACTCHECK_SYSTEM,
                      tools=tools, tool_choice={"type": "auto"}, messages=messages)
        if container_id:
            kwargs["container"] = container_id
        with client().beta.messages.stream(**kwargs) as stream:
            resp = stream.get_final_message()
        _track(resp)
        if getattr(resp, "container", None):
            container_id = resp.container.id
        if resp.stop_reason == "refusal":
            return _unverifiable("The automated checker declined to assess this claim.")
        seen |= _seen_urls(resp.content)
        verdict_call = next((b for b in resp.content if b.type == "tool_use" and b.name == "submit_verdict"), None)
        if verdict_call:
            v = verdict_call.input if isinstance(verdict_call.input, dict) else json.loads(verdict_call.input)
            return _clean(v, seen)
        messages.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason in ("pause_turn",):
            continue  # server-side search loop paused; resend so it resumes
        tool_uses = [b for b in resp.content if b.type == "tool_use"]
        follow = [{"type": "tool_result", "tool_use_id": b.id, "is_error": True,
                   "content": "Unknown tool."} for b in tool_uses]
        follow.append({"type": "text", "text": "Please call submit_verdict now with your verdict."})
        messages.append({"role": "user", "content": follow})
    return _unverifiable("The checker did not reach a verdict.")


def _clean(v: dict, seen: set[str]) -> dict:
    srcs = v.get("sources") or []
    if seen:  # keep only links that really appeared in search results
        srcs = [s for s in srcs if s.get("url") in seen]
    pfc = [p for p in (v.get("prior_fact_checks") or []) if not seen or p.get("url") in seen]
    v.update(sources=srcs[:6], prior_fact_checks=pfc[:4])
    return v


def _unverifiable(reason: str) -> dict:
    return {"verdict": "unverifiable", "confidence": "low", "headline": reason, "explanation": reason,
            "what_is_true": "", "sources": [], "prior_fact_checks": []}
