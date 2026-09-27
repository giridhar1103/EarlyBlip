"""How often is the fast classifier right about what is a technology?

    HOME=/root EARLYBLIP_DATA_DIR=/var/lib/earlyblip .venv/bin/python -m evaluations.canon_eval

A stratified sample of classified terms (half accepted, half rejected) is re-classified independently by a
stronger model with the same prompt and examples. Reported: agreement and Cohen's kappa on is-technology,
precision and recall of the fast model against the stronger one, and category agreement where both accept.
"""
import json
import random
from datetime import datetime, timezone

from sklearn.metrics import cohen_kappa_score

from earlyblip import canon, llm
from earlyblip.db import connect
from evaluations.common import OUT, boot_ci, log

SAMPLE = 240


def main(tier='strong'):
    with connect() as conn:
        rows = conn.execute('SELECT term, is_tech, category, canonical FROM gold.term_meta').fetchall()
    random.seed(11)
    yes = [r for r in rows if r['is_tech']]
    no = [r for r in rows if not r['is_tech']]
    sample = random.sample(yes, min(len(yes), SAMPLE // 2)) + random.sample(no, min(len(no), SAMPLE // 2))
    terms = [r['term'] for r in sample]
    ex = canon.examples(terms)
    strong = {}
    for i in range(0, len(terms), 40):
        batch = terms[i:i + 40]
        payload = '\n'.join(json.dumps({'term': t, 'examples': ex.get(t, [])}) for t in batch)
        try:
            result, _ = llm.complete(canon.PROMPT.format(categories=', '.join(canon.CATEGORIES), terms=payload), canon.SCHEMA,
                                     tier=tier, purpose='canon_reference', timeout=400)
        except llm.LLMError as exc:
            log('reference batch failed', str(exc)[:160])
            continue
        for item in result['terms']:
            if item['term'] in batch:
                strong[item['term']] = item
        log(f'reference {len(strong)}/{len(terms)}')
    pairs = [(r, strong[r['term']]) for r in sample if r['term'] in strong]
    if len(pairs) < 40:
        log(f'only {len(pairs)} reference labels; not recording a result')
        return
    fast = [bool(r['is_tech']) for r, _ in pairs]
    ref = [bool(s['is_tech']) for _, s in pairs]
    tp = sum(f and s for f, s in zip(fast, ref))
    both = [(r['category'], s['category']) for r, s in pairs if r['is_tech'] and s['is_tech']]
    # Precision/recall are estimated on a sample stratified 50/50; reweight to the real accept rate.
    accept_rate = len(yes) / max(1, len(rows))
    prec = tp / max(1, sum(fast))
    fn_rate = sum((not f) and s for f, s in zip(fast, ref)) / max(1, sum(1 for f in fast if not f))
    est_recall = (prec * accept_rate) / max(1e-9, prec * accept_rate + fn_rate * (1 - accept_rate))
    out = {'generated_at': datetime.now(timezone.utc).isoformat(), 'reference_tier': tier,
           'classified_terms': len(rows), 'accepted': len(yes),
           'sample': len(pairs),
           'is_tech_agreement': round(sum(f == s for f, s in zip(fast, ref)) / len(pairs), 3),
           'is_tech_kappa': round(cohen_kappa_score(fast, ref), 3),
           'is_tech_kappa_ci': boot_ci(fast, ref, cohen_kappa_score),
           'precision_vs_strong': round(prec, 3),
           'recall_vs_strong_estimated': round(est_recall, 3),
           'category_agreement': round(sum(a == b for a, b in both) / len(both), 3) if both else None,
           'disagreements': [{'term': r['term'], 'fast': r['is_tech'], 'strong': s['is_tech'], 'fast_cat': r['category'],
                              'strong_cat': s['category']} for r, s in pairs if bool(r['is_tech']) != bool(s['is_tech'])][:40]}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'canon.json').write_text(json.dumps(out, indent=1))
    with connect() as conn:
        conn.execute("INSERT INTO ops.model_run (kind, version, metrics) VALUES ('experiment', 'canon', %s)", (json.dumps(out),))
    log({k: v for k, v in out.items() if k != 'disagreements'})


if __name__ == '__main__':
    import sys
    main(sys.argv[1] if len(sys.argv) > 1 else 'strong')
