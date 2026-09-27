"""Are the 'why it moved' notes faithful to their sources?

    HOME=/root EARLYBLIP_DATA_DIR=/var/lib/earlyblip .venv/bin/python -m evaluations.briefs_eval

Every published note is judged point by point by a stronger model against the exact evidence and figures it
was written from (same judge as the answer evaluation). Also reported: how often the quote guard fired.
"""
import json
import statistics
from datetime import datetime, timezone

from earlyblip import llm
from earlyblip.db import connect
from evaluations.common import OUT, log


JUDGE_SCHEMA = {'type': 'object', 'properties': {
    'points': {'type': 'array', 'items': {'type': 'object', 'properties': {
        'index': {'type': 'integer'}, 'verdict': {'type': 'string', 'enum': ['supported', 'partial', 'unsupported']},
        'reason': {'type': 'string'}}, 'required': ['index', 'verdict', 'reason']}},
    'relevance': {'type': 'integer', 'minimum': 1, 'maximum': 5},
    'abstains_when_needed': {'type': 'boolean'},
    'caveats_appropriate': {'type': 'boolean'},
    'notes': {'type': 'string'}},
    'required': ['points', 'relevance', 'abstains_when_needed', 'caveats_appropriate', 'notes']}

JUDGE = '''You are auditing an analytics assistant. Judge the ANSWER strictly against the EVIDENCE posts (E ids) and
STATS measurements (S ids) it was given. Do not use outside knowledge about whether claims are true in the world;
only whether the given material supports them.
For each numbered point: supported = the cited items clearly back it; partial = some of it is backed or it overstates;
unsupported = the cited items do not back it.
relevance: 5 = directly and fully answers the question, 1 = off topic.
abstains_when_needed: true if the answer either has enough support, or clearly says the data cannot answer.
caveats_appropriate: true if caveats name real limits of this evidence.

QUESTION: {question}
ANSWER: {answer}
POINTS:
{points}
STATS:
{stats}
EVIDENCE:
{evidence}'''


def judge(row):
    a = row['answer']
    points = '\n'.join(f"{i}. {p['text']} [cites: {', '.join(p['cites'])}] quotes: {json.dumps([q['quote'] for q in p['quotes']])}"
                       for i, p in enumerate(a['points']))
    prompt = JUDGE.format(question=row['question'], answer=a['answer'], points=points,
                          stats=json.dumps(row['stats'], default=str)[:12000],
                          evidence=json.dumps([{k: e.get(k) for k in ('id', 'source', 'date', 'thread', 'title', 'text')}
                                               for e in row['evidence']], default=str)[:30000])
    verdict, _ = llm.complete(prompt, JUDGE_SCHEMA, tier='strong', purpose='answer_judge', timeout=300)
    return verdict


def main():
    with connect() as conn:
        rows = conn.execute('SELECT tech, brief, evidence FROM gold.tech_brief ORDER BY created_at DESC').fetchall()
    runs = []
    for r in rows:
        b = r['brief']
        row = {'question': f"Why are engineers talking about {r['tech']} now?", 'answer': b, 'stats': b.get('stats', []),
               'evidence': r['evidence']}
        try:
            verdict = judge(row)
        except llm.LLMError as exc:
            log('judge failed', r['tech'], str(exc)[:120])
            continue
        counts = {k: sum(1 for p in verdict['points'] if p['verdict'] == k) for k in ('supported', 'partial', 'unsupported')}
        runs.append({'tech': r['tech'], 'headline': b['headline'], 'point_verdicts': counts, 'relevance': verdict['relevance'],
                     'validation': b.get('validation', {}), 'notes': verdict['notes']})
        log(r['tech'], counts, verdict['relevance'])
    if len(runs) < 5:
        log(f'only {len(runs)} notes judged; not recording a result')
        return
    points = sum(sum(x['point_verdicts'].values()) for x in runs)
    agg = lambda k: sum(x['point_verdicts'][k] for x in runs)
    proposed = sum(x['validation'].get('quotes_proposed', 0) for x in runs)
    verified = sum(x['validation'].get('quotes_verified', 0) for x in runs)
    summary = {'briefs': len(runs), 'points': points,
               'supported_share': round(agg('supported') / points, 3) if points else None,
               'partial_share': round(agg('partial') / points, 3) if points else None,
               'unsupported_share': round(agg('unsupported') / points, 3) if points else None,
               'mean_relevance': round(statistics.mean(x['relevance'] for x in runs), 2) if runs else None,
               'quotes_proposed': proposed, 'quotes_verified': verified,
               'quote_guard_fired': round(1 - verified / proposed, 3) if proposed else None}
    out = {'generated_at': datetime.now(timezone.utc).isoformat(), 'summary': summary, 'runs': runs}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'briefs.json').write_text(json.dumps(out, indent=1))
    with connect() as conn:
        conn.execute("INSERT INTO ops.model_run (kind, version, metrics) VALUES ('experiment', 'briefs', %s)", (json.dumps(out),))
    log('summary', summary)


if __name__ == '__main__':
    main()
