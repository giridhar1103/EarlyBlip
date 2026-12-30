# EarlyBlip

What software engineers are starting to talk about, before everyone else does.

**Live: [giriworks.com/earlyblip](https://giriworks.com/earlyblip/)** · [Architecture](docs/ARCHITECTURE.md) · [Evaluation](docs/EVALUATION.md)

![The radar front page](docs/images/radar.png)

I wanted a page I would actually check every week: which tools, models and ideas are suddenly showing up in
Hacker News threads, and whether the tech press has noticed yet. EarlyBlip reads every Hacker News story and
comment plus GDELT's stream of technology headlines, finds the words engineers start using, and measures each
one against its own history. There is no hand-maintained list of technologies. A phrase gets on the radar by
how quickly and how widely people start using it.

## What's on the site

* **[Radar](https://giriworks.com/earlyblip/).** The week's biggest movers, new arrivals (named for the first
  time after a month of silence), a sortable table of everything rising, what's cooling off, what the press
  picked up, and leaders by category.
* **Technology pages** ([example](https://giriworks.com/earlyblip/#/t/Jev)). Weekly mentions per 10,000 posts,
  press headlines, breadth (threads, authors, front page), the first story in the archive, what it gets
  discussed alongside, and a short "why it moved" note written from the top threads and headlines, with every
  quote checked against its source.
* **[Words](https://giriworks.com/earlyblip/#/words).** Every phrase rising on Hacker News, sized by how far above
  its own usual rate it is.
* **[Lookup](https://giriworks.com/earlyblip/#/lookup).** Any of the ~84,000 counted phrases, with weekly history.
* **[Live](https://giriworks.com/earlyblip/#/live).** Worker heartbeats, automated data checks, throughput, and
  every model call with latency, failures, tokens and cost. Refreshes every 15 seconds.
* **[Evaluation](https://giriworks.com/earlyblip/#/evaluation).** A backtest of the radar, a check of the
  classifier, a faithfulness check of the notes, and an earlier experiment on sentiment that didn't make it in.

| Technology page | Live health | Night edition |
|---|---|---|
| ![Technology page](docs/images/technology.png) | ![Live page](docs/images/live.png) | ![Phone, night edition](docs/images/phone-night.png) |

## Architecture

```mermaid
flowchart LR
    HN[Hacker News<br/>hourly windows] --> ING
    GD[GDELT<br/>15-minute files] --> ING
    ING[ingest<br/>partition ledger,<br/>raw file deleted after load] --> SIL[(silver<br/>posts and headlines)]
    SIL --> CNT[counter<br/>~84k terms per day,<br/>trends vs own baseline]
    CNT --> GLD[(gold<br/>trends, classifications,<br/>notes)]
    GLD --> OPR[operator<br/>LLM classification,<br/>alias merge, notes]
    OPR --> GLD
    GLD --> WEB[FastAPI<br/>read-only] --> CF[Cloudflare Pages Function<br/>giriworks.com/earlyblip]
```

The full version, with the ingest state machine, the model guards and the deployment, is in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). In short:

**Ingest.** Every HN hour and every GDELT file is a row in a ledger, with retries, exponential backoff with
jitter, leases so a crashed worker's window gets picked up again, and one extra fetch of recent HN hours after
48 hours once points settle. Raw payloads only exist between fetch and commit. Live windows always go before
backfill.

**Finding terms without a list.** Candidates come from story titles, Show HN names, GitHub repository names and
tokens that look like software (`llama.cpp`, `gpt-6`, `DuckDB`). About 84,000 phrases are counted per day
across 2.4M posts from the last six months and 1.2M technology headlines.

**Trend math.** Counts are divided by all posts that week, so a busy Monday isn't a trend. Each phrase is
compared with its own earlier rate (smoothed observed over expected), a Poisson z-score measures how
surprising the week is, distinct threads measure breadth, and a first mention after 30+ quiet days counts as
new. The lifecycle labels (new, surging, rising, cooling, steady) are plain rules. Every metric can be
computed as of any past date, which is what the backtest uses.

**Where the models come in.** Statistics decide which phrases are worth a model's time, a few thousand out of
84,000. A fast model classifies them in parallel batches with real example titles, a couple of fixed rules
catch what it gets predictably wrong (bare version numbers), and a larger model merges aliases across all names
at once. Notes are written from the retrieved threads and only published after an exact-quote check. Model
calls have no access to tools, treat the text as untrusted, and are logged with latency, tokens, failures
and fallbacks.

## Results

Full write-up in [docs/EVALUATION.md](docs/EVALUATION.md); the same numbers are on the
[Evaluation page](https://giriworks.com/earlyblip/#/evaluation).

* Rebuilt for 14 past weeks using only data available at the time, 76% of the radar's top-10 technologies
  turned into sustained, bigger topics, peaking about two weeks after being flagged. Ranking by raw mention
  volume manages 7%. On technologies it ties plain growth ranking; on raw phrases it beats it by 19 points.
* The fast classifier agrees with a stronger model 91% of the time about what is a technology (kappa 0.82).
* 1.1% of the points in the notes are unsupported by their sources; the quote check removed 16% of the quotes
  the model proposed before publishing.
* The sentiment experiment topped out around 0.50 macro-F1 because the labels themselves only agree at kappa
  0.66, so it was left out of the product.

## Layout

```
earlyblip/                the app: ingest, term counts, trends, classification, notes, API, static site
evaluations/              radar backtest, classifier check, note faithfulness
experiments/sentiment/    the sentiment side study (teacher labels, distilled student, fine-tuning)
sql/                      schema migrations, applied in order
deploy/                   systemd units and the nginx location
tests/                    pytest suite (needs a local Postgres) and Playwright screenshot helpers
docs/                     architecture, evaluation write-up, raw results, screenshots
```

## Running it

The model worker reads `ANTHROPIC_API_KEY`, plus `OPENAI_API_KEY` and `GOOGLE_API_KEY` for the fallbacks. Which model
serves each tier is set at the top of `earlyblip/llm.py`.

```sh
cd /opt/earlyblip
systemctl status earlyblip-ingest earlyblip-counter earlyblip-operator earlyblip-web
.venv/bin/python -m earlyblip status               # ledger, raw files, table sizes
.venv/bin/python -m earlyblip terms backfill       # vocabulary + six months of daily counts
.venv/bin/python -m earlyblip terms canon          # classify new candidates, merge aliases, trends
.venv/bin/python -m earlyblip terms briefs         # notes for the top movers
.venv/bin/python -m evaluations.detector           # backtest
```

Tests: `pytest` against a local Postgres database named `earlyblip_test`.

## Limits

Hacker News is a particular crowd. "New" means new within six months of observation. Names that are also
ordinary words can be over-counted. GDELT tone is a word-list score of the article text, not what readers
thought.
