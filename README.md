# Fake News Buster (prototype)

Every morning this app reads new speeches, press releases and TV debates from Indian party, leader and
news channels, pulls out specific factual claims (Hindi, English and other Indian languages), fact-checks
each one on the web, and publishes the results to a simple mobile-friendly website you can share on WhatsApp.

```
YouTube channel feeds ─┐                    ┌─ claims.json ─► website (GitHub Pages)
Party press releases ──┼► AI triage ► transcript ► claim extraction ► web-search fact-check
(config/sources.yaml) ─┘   (picks the best 6)   (Hindi OK)   (with timestamps)   (verdict + sources)
```

## What you need

| Thing | Why | Cost |
|---|---|---|
| GitHub account | Stores the code, runs the daily job (GitHub Actions), hosts the website (GitHub Pages) | Free for a public repo; private repo + Pages needs GitHub Pro (US$4/month) |
| Anthropic API key ([console.anthropic.com](https://console.anthropic.com) → API keys) | The AI that picks videos, extracts claims and fact-checks with web search | Pay as you go, see below |
| Webshare proxy (optional, [webshare.io](https://www.webshare.io), "Residential" plan) | YouTube often blocks transcript downloads from cloud servers like GitHub's. Add this only if the daily run logs lots of "No transcript" lines | About US$3–6/month |

### Running cost (defaults)
Defaults: 6 videos/articles a day, up to 3 claims each, at most 12 fact-checks a day, up to 4 web searches per check,
model Claude Opus 5.5. Expect roughly **US$3–5 a day (about ₹8,000–14,000 a month)**. Every run writes its token usage and an
estimated cost to `data/runs.jsonl` (and `docs/data/meta.json`), so you will see the real number after a few days.
To spend less, set the repository variables below (for example `BUSTER_MAX_CHECKS=10`), or set `BUSTER_MODEL=claude-sonnet-5-5`,
which costs about half as much per token.

## Set up (about 20 minutes)

1. **Create the repository.** Create a new GitHub repository and upload everything in this folder (or let Claude push it for you once GitHub is connected).
2. **Add your API key.** Repository → Settings → Secrets and variables → Actions → *New repository secret*:
   `ANTHROPIC_API_KEY` = your key. Optional: `WEBSHARE_PROXY_USERNAME`, `WEBSHARE_PROXY_PASSWORD`.
3. **Optional knobs** (same page, *Variables* tab): `BUSTER_MODEL`, `BUSTER_MAX_ITEMS`, `BUSTER_MAX_CHECKS`.
4. **Turn on the website.** Settings → Pages → *Deploy from a branch* → branch `main`, folder `/docs`. Your site will be at
   `https://<your-username>.github.io/<repo-name>/`.
5. **Run it once now.** Actions tab → *Daily fact-check scan* → *Run workflow*. After that it runs by itself every day at 6:00 AM IST.

Until the first run finishes, the site shows clearly marked SAMPLE cards so you can see the layout.

## Using it as a power user

* **Check one video or article on demand:** Actions → *Daily fact-check scan* → *Run workflow* → paste a YouTube or article link in
  the `url` box. Works from the GitHub mobile app too. Results appear on the site in a few minutes.
* **Check one claim you heard:** same form, type it in the `claim` box (Hindi or English).
* **Add or remove channels:** edit `config/sources.yaml`. YouTube channels only need their @handle.
* **Share:** each card has *Share on WhatsApp* and *Copy link* buttons; links jump straight to that card.
* **Scorecard tab:** false/misleading counts by speaker, channel, party or topic.

## Run on your own computer (optional)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...
python -m buster scan --dry-run          # lists new videos, no AI calls, no cost
python -m buster scan                    # full daily run
python -m buster check-url "https://www.youtube.com/watch?v=..."
python -m buster check-claim "India's GDP grew 8% last year"
python -m http.server -d docs 8000      # then open http://localhost:8000
```
Running from a home connection in India also avoids YouTube's blocking of cloud servers.

## How claims are judged
Five ratings: True, Mostly true, Misleading, False, Unverifiable. The checker is told to prefer official data
(MoSPI, RBI, PIB, Budget documents, Census, NFHS, NCRB, PLFS, ECI, Parliament answers), to look for existing checks
by established Indian fact-checkers (Alt News, BOOM, Factly, Newschecker, PTI, India Today, Vishvas News, The Quint,
Logically), to apply the same standard to every party, and to say Unverifiable rather than guess. Source links that
did not actually appear in its search results are removed automatically. Repeated claims are matched to earlier checks
and shown as "Also said elsewhere" instead of being checked again.

## Known limits of this prototype
* Accuracy depends on auto-captions; Hindi captions can mishear names and numbers. Use the "Watch the moment" link.
* Debate transcripts do not label speakers, so speaker names are inferred and may be "Unidentified speaker".
* Videos without captions (some live streams, very fresh uploads) are skipped.
* The party website listing patterns in `config/sources.yaml` are best guesses; check them on your first run.
* AI fact-checks can be wrong. Before sharing widely, read the sources. Before a public launch, add a human review step.

## Project layout
```
buster/            Python package: sources.py (discovery), content.py (transcripts/articles),
                   llm.py (Claude prompts), pipeline.py (daily run), store.py (JSON files)
config/sources.yaml  Channels and sites to scan
docs/              The website (index.html, app.js, style.css) and its data/
data/              Run log, seen items, cached channel ids
tests/             Offline tests: python -m pytest
.github/workflows/daily.yml  The daily job and the on-demand form
```
