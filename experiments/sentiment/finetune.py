"""E7: fine-tuned students vs the frozen-embedding baseline.

    EARLYBLIP_DATA_DIR=/var/lib/earlyblip .venv/bin/python -m experiments.sentiment.finetune

Writes docs/evaluation/results/finetune.json and saves the best model under the artifact directory.
"""
import gc
import json
import time
from datetime import datetime, timezone

import numpy as np
from sklearn.metrics import f1_score

from earlyblip import config
from earlyblip.db import connect
from experiments.sentiment.labels import ASPECTS
from experiments.sentiment.student_ft import STANCES, train
from experiments.sentiment.labeling import OUT, load, log, score, to3

CONFIGS = [
    {'base': 'sentence-transformers/all-MiniLM-L6-v2', 'with_thread': False},
    {'base': 'sentence-transformers/all-MiniLM-L6-v2', 'with_thread': True},
]
# bge-small (12 layers) was also tried but needs more memory than this shared 8 GB host can spare.


def evaluate(student, test, ref, with_thread):
    started = time.monotonic()
    sp, ap, fp = student.predict(test, with_thread)
    rate = len(test) / (time.monotonic() - started)
    pred = [STANCES[i] for i in sp.argmax(1)]
    truth = [r['stance'] for r in test]
    out = {'vs_teacher': score(truth, pred), 'vs_teacher_3class': score(to3(truth), to3(pred), ['positive', 'negative', 'other']),
           'f1_by_class': dict(zip(STANCES, [round(x, 3) for x in f1_score(truth, pred, labels=STANCES, average=None, zero_division=0)])),
           'inference_docs_per_second': round(rate, 1)}
    strong = ref.get('strong', {})
    idx = [i for i, r in enumerate(test) if r['doc_id'] in strong]
    if len(idx) >= 50:
        out['vs_strong'] = score([strong[test[i]['doc_id']]['stance'] for i in idx], [pred[i] for i in idx])
    asp_truth = np.array([[a in r['aspects'] for a in student.aspects] for r in test])
    asp_pred = ap >= 0.5
    out['aspect_micro_f1'] = round(f1_score(asp_truth, asp_pred, average='micro', zero_division=0), 3)
    out['aspect_macro_f1'] = round(f1_score(asp_truth, asp_pred, average='macro', zero_division=0), 3)
    out['first_hand_f1'] = round(f1_score([bool(r['first_hand']) for r in test], fp >= 0.5, zero_division=0), 3)
    conf = sp.max(1)
    out['confidence_curve'] = []
    for t in (0.4, 0.5, 0.6, 0.7, 0.8, 0.9):
        keep = conf >= t
        if keep.sum():
            out['confidence_curve'].append({'threshold': t, 'coverage': round(float(keep.mean()), 3),
                                            'accuracy': round(float(np.mean(np.array(pred)[keep] == np.array(truth)[keep])), 3)})
    return out, sp


def _write(train_rows, test, results, best):
    out = {'generated_at': datetime.now(timezone.utc).isoformat(), 'train': len(train_rows), 'test': len(test),
           'runs': results, 'best': best}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'finetune.json').write_text(json.dumps(out, indent=1))
    with connect() as conn:
        conn.execute("INSERT INTO ops.model_run (kind, version, metrics) VALUES ('experiment', 'finetune', %s)", (json.dumps(out),))


def main():
    rows, ref = load()
    train_rows = [r for r in rows if r['split'] == 'train']
    test = [r for r in rows if r['split'] == 'test']
    log(f'fine-tuning on {len(train_rows)} posts, testing on {len(test)}')
    results, best = [], None
    for cfg in CONFIGS:
        started = time.monotonic()
        student, history = train(train_rows, list(ASPECTS), base=cfg['base'], with_thread=cfg['with_thread'], log=log)
        train_seconds = round(time.monotonic() - started)
        metrics, _ = evaluate(student, test, ref, cfg['with_thread'])
        results.append({**cfg, 'history': history, 'train_seconds': train_seconds, **metrics})
        log(f"E7 {cfg['base']} thread={cfg['with_thread']}: macro-F1 {metrics['vs_teacher']['macro_f1']} "
            f"{metrics['vs_teacher']['macro_f1_ci']}, vs strong {metrics.get('vs_strong', {}).get('macro_f1')}")
        if best is None or metrics['vs_teacher']['macro_f1'] > best['macro_f1']:
            version = datetime.now(timezone.utc).strftime('ft-%Y%m%dT%H%M')
            path = config.ARTIFACT_DIR / 'finetuned' / version
            student.save(path, {**cfg, 'version': version, 'metrics': metrics, 'train': len(train_rows)})
            best = {'path': str(path), 'version': version, 'macro_f1': metrics['vs_teacher']['macro_f1']}
        del student          # never hold two models: the larger configs do not fit twice in memory
        gc.collect()
        _write(train_rows, test, results, best)
    log('best', best['version'], best['macro_f1'])


if __name__ == '__main__':
    main()
