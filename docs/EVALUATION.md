# Evaluation

Every number here comes from a script in `evaluations/` or `experiments/sentiment/`, run against the production warehouse, with raw output in
`docs/evaluation/results/`. The same results are rendered live on the site's Evaluation page. Where sampling
matters, intervals are 95% bootstrap intervals (1,000 resamples).

Four questions matter for the product:

1. Does the radar flag things that actually become bigger topics? (D1)
2. When the classifier says a phrase is a technology, is it right? (C1)
3. Are the "why it moved" notes faithful to their sources? (B1)
4. Side investigation: can a small local model read developer sentiment well enough to publish? (S1 to S7)

---

## D1. Does the radar spot what becomes big?

**Method.** For each of 14 weekly dates between late May and late August, the whole radar was recomputed using only
data up to that date (every metric in `trends.py` takes an `as_of` date, so nothing from the future leaks in). Each
ranking's top items were then checked against the following 28 days.

* **Sustained**: next-28-day mentions at least 15 and at least 1.5x what the item's own pre-trend baseline predicts.
* **Breakout**: next-28-day mentions at least 30 and at least 3x the baseline expectation.

Three rankings were compared: the emerging score (smoothed growth, weighted by breadth and a Poisson surprise
gate), raw volume in the last 7 days, and raw growth ratio.

**Canonical technologies (the radar as shown):**

| Ranking | Precision@10 | Precision@25 | Precision@50 | Breakouts in top 50 | Median days to peak |
|---|---|---|---|---|---|
| Emerging score | **76.4%** | 52.9% | 35.9% | **55.8%** | 14 |
| Raw growth ratio | 74.3% | 54.6% | 36.1% | 53.7% | 14 |
| Raw volume, 7 days | 7.1% | 5.4% | 6.7% | 10.2% | 12 |

**All counted phrases (the words board):**

| Ranking | Precision@10 | Precision@25 | Precision@50 | Median days to peak |
|---|---|---|---|---|
| Emerging score | **87.1%** | **72.3%** | **62.9%** | 12 |
| Raw growth ratio | 67.9% | 53.7% | 46.1% | 11 |
| Raw volume, 7 days | 0% | 0% | 0% |  |

**Reading it.**

* Popularity is not emergence. The most mentioned things (Python, Linux, Google) almost never grow 1.5x above
  their own baseline, which is why raw volume scores near zero. The radar has to measure change, and it does.
* On raw phrases, weighting growth by breadth (distinct threads) and a surprise gate beats growth alone by 19
  points at the top 10. One long argument or one pasted log can no longer push a phrase up the list.
* On canonical technologies the emerging score and plain growth are tied. After classification the list is already
  clean, so breadth adds little. This is reported as a tie, not a win.
* Flagged items peak a median of about two weeks after they are flagged, which is the useful window for a radar.

**Limits.** 14 as-of dates is a small backtest; the definitions of sustained and breakout are choices, stated
above so they can be argued with.

---

## C1. Is the classifier right about what is a technology?

About 3,700 rising or high-volume phrases were classified by a fast model in batches of 60, with two real example
titles each. To check it, 240 of them (stratified: 120 accepted, 120 rejected) were classified again, independently,
by a stronger model with the same instructions and examples.

| Metric | Value |
|---|---|
| Agreement on "is a technology" | **91.2%** |
| Cohen's kappa | **0.82** (0.76 to 0.89) |
| Precision against the stronger model | **85.0%** |
| Recall, reweighted to the real accept rate | 80.9% |
| Category agreement where both accept | 84.3% |

Kappa above 0.8 is conventionally "almost perfect" agreement. Disagreements are mostly borderline names (HBO,
Disney, "software factory", "ssh access"): companies and generic phrases the fast model accepted and the stronger
one did not. A deterministic rule was added after inspection: bare version strings ("5.1", "3.8") can never be
technology aliases, because the alias merge had folded "5.1" into a model name.

---

## B1. Are the "why it moved" notes faithful?

Every published note (115 at evaluation time) was judged point by point by a stronger model against the exact
threads, comments, headlines and figures it was written from. The judge is told not to use outside knowledge, only
whether the given material supports each point.

| Metric | Value |
|---|---|
| Points judged | 451 |
| Supported | 49.9% |
| Partly supported (backed in part, or overstated) | 49.0% |
| **Unsupported** | **1.1%** |
| Mean relevance to "why are engineers talking about it" | 4.43 / 5 |
| Proposed quotes removed by the exact-quote guard | 16.0% (90 of 563) |

**Reading it.** Almost nothing is invented (1.1%), and the quote guard is doing real work: one in six quotes the
model proposed was not verbatim in its source and was removed before publishing. The large "partial" share is the
weakness. Typical judge notes point at generalizing from one comment ("developers are split") or adding a causal
reading the thread does not state. The next step is to tighten the prompt to one claim per cited item and re-judge.

---

## Side investigation: can a small model read developer sentiment?

Before the radar, this project tried to label the stance (positive, negative, mixed, neutral) of every AI coding
comment on Hacker News: a large model labels a sample, a small local model learns from it and labels the rest
(distillation). The work is kept because the result is informative.

**S1. How reliable are the labels themselves?** 541 held-out comments were labeled again by a stronger model.

| Pair | Kappa (4 classes) | Raw agreement |
|---|---|---|
| Teacher vs stronger model | 0.66 (0.61 to 0.71) | 76.5% |
| Collapsed to positive / negative / other | 0.66 | |
| Aspect overlap (Jaccard) | 0.62 | |
| First-hand experience (kappa) | 0.78 | |

Substantial, not near-perfect. Most disagreement is between mixed and neutral: the task itself is ambiguous, and
that bounds what any student trained on these labels can reach.

**S2. Embedding models** (frozen embeddings, logistic regression, 1,598 training and 541 held-out comments):

| Embedding | Macro-F1 | 95% interval | CPU docs/s |
|---|---|---|---|
| gte-base | **0.495** | 0.452 to 0.540 | 8.4 |
| bge-base-en-v1.5 | 0.474 | 0.429 to 0.518 | 8.5 |
| bge-small-en-v1.5 | 0.458 | 0.414 to 0.501 | 16.1 |
| all-MiniLM-L6-v2 | 0.446 | 0.402 to 0.490 | 55.2 |
| snowflake-arctic-embed-s | 0.444 | 0.400 to 0.483 | 26.9 |

All intervals overlap: a model six times slower buys about five points that the sample cannot distinguish from
noise. Adding the thread title to the input made every model slightly worse.

**S3. Classifiers.** Word n-grams added to embeddings gave the best score (0.502); a calibrated linear SVM (0.412)
and a small MLP (0.349) were worse than logistic regression.

**S4. Label scheme.** Positive / negative / other reaches 0.561 against 0.495 for four classes: "mixed" costs more
than it tells.

**S5. More labels?** 199, 399, 799, 1,198, 1,598 labels gave 0.416, 0.456, 0.461, 0.474, 0.493. Still rising, slowly.

**S6. Cascade.** Sending the least confident share of comments to the large model instead, scored against the
stronger model so the teacher is not graded on itself: 0% routed 0.512, 20% routed 0.557, 50% routed 0.637, 100%
(teacher alone) 0.719. Each routed comment buys accuracy linearly, with no sweet spot.

**S7. Quantification.** The product would show shares (what fraction of comments are negative), not single labels.
On 400 resampled test sets with shifted class mixes, plain counting of predicted labels was off by 8.1 points on
average, the confusion-matrix corrected count by 11.7 and averaged probabilities by 10.1. The correction is unbiased
in theory but high-variance with a weak classifier; the pipeline now picks the estimator by this measurement rather
than by assumption.

**S8. Fine-tuning.** A MiniLM encoder fine-tuned end to end with stance, aspect and first-hand heads reached 0.491
(0.442 to 0.535), the same as frozen embeddings, after 28 minutes of CPU training. A 12-layer model did not fit in the
memory this shared host can spare.

**Conclusion.** Label ambiguity (kappa 0.66), not model capacity, is the ceiling. A developer-sentiment feature
would need either a clearer label definition or human adjudication, and publishing per-comment sentiment at 55%
accuracy would mislead. The radar does not depend on it.

---

## Operations as evidence

The Live page is also part of the evaluation: worker heartbeats, eleven automated checks (freshness of both
sources and of every derived table, dead partitions, enrichment backlog, volume against the 7-day norm, label
coverage, classification coverage), throughput per 30 minutes, and every model call with latency percentiles,
success rate, fallbacks, tokens and cost by purpose.

## Reproducing

```sh
cd /opt/earlyblip
HOME=/root EARLYBLIP_DATA_DIR=/var/lib/earlyblip .venv/bin/python -m evaluations.detector
HOME=/root EARLYBLIP_DATA_DIR=/var/lib/earlyblip .venv/bin/python -m evaluations.canon_eval
HOME=/root EARLYBLIP_DATA_DIR=/var/lib/earlyblip .venv/bin/python -m evaluations.briefs_eval
HOME=/root EARLYBLIP_DATA_DIR=/var/lib/earlyblip .venv/bin/python -m experiments.sentiment.labeling
HOME=/root EARLYBLIP_DATA_DIR=/var/lib/earlyblip .venv/bin/python -m experiments.sentiment.finetune
```
