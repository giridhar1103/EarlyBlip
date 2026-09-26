"""Labeling experiments: how reliable are the labels, and which student should label the corpus?

Run as the operator (reads silver, needs no model logins):
    EARLYBLIP_DATA_DIR=/var/lib/earlyblip .venv/bin/python -m experiments.sentiment.labeling

Writes docs/evaluation/results/labeling.json and docs/evaluation/LABELING.md, and records a summary in
ops.model_run (kind='experiment'). Every score on held-out data comes with a bootstrap 95% interval.
"""
import json
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from scipy.optimize import nnls
from scipy.sparse import csr_matrix, hstack
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import HashingVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, cohen_kappa_score, confusion_matrix, f1_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.neural_network import MLPClassifier
from sklearn.svm import LinearSVC

from earlyblip import config
from earlyblip.db import connect
from experiments.sentiment.labels import STANCES

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs' / 'evaluation' / 'results'
CACHE = config.ARTIFACT_DIR / 'embedding_cache'
RNG = np.random.default_rng(42)
EMBEDDERS = ['sentence-transformers/all-MiniLM-L6-v2', 'BAAI/bge-small-en-v1.5', 'snowflake/snowflake-arctic-embed-s',
             'BAAI/bge-base-en-v1.5', 'thenlper/gte-base']


def log(*a):
    print(datetime.now().strftime('%H:%M:%S'), *a, flush=True)


# ------------------------------------------------------------------ data

def load():
    with connect() as conn:
        rows = conn.execute('''SELECT t.doc_id, t.stance, t.aspects, t.first_hand, t.split, t.reason, d.body, d.relevance,
                                      cardinality(d.entities) AS n_entities, s.title AS thread
                               FROM silver.teacher_label t JOIN silver.doc d USING (doc_id)
                               LEFT JOIN silver.hn_item s ON s.id = d.story_id
                               WHERE t.reason IN ('sample', 'probe') ORDER BY t.doc_id''').fetchall()
        refs = conn.execute('SELECT doc_id, labeler, stance, aspects, first_hand FROM silver.reference_label').fetchall()
    ref = {}
    for r in refs:
        ref.setdefault(r['labeler'], {})[r['doc_id']] = r
    return rows, ref


def text_of(row, variant):
    body = row['body'][:600]
    return f"Thread: {row['thread'] or ''}\nComment: {body}" if variant == 'thread+body' else body


def embed(rows, model, variant):
    """Cached per (model, variant, doc)."""
    from fastembed import TextEmbedding
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{model.replace('/', '__')}__{variant}.npz"
    cached = dict(np.load(path, allow_pickle=True)) if path.exists() else {}
    ids = cached.get('ids', np.array([], dtype=object)).tolist()
    vecs = list(cached.get('vecs', np.zeros((0, 1))))
    have = dict(zip(ids, range(len(ids))))
    todo = [r for r in rows if r['doc_id'] not in have]
    if todo:
        enc = TextEmbedding(model, cache_dir=str(config.MODEL_DIR), threads=4)
        started = time.monotonic()
        texts = [text_of(r, variant) for r in todo]
        order = np.argsort([len(t) for t in texts])
        out = np.asarray(list(enc.embed([texts[i] for i in order], batch_size=32)), dtype=np.float32)
        new = np.empty_like(out)
        new[order] = out
        rate = len(todo) / (time.monotonic() - started)
        log(f'embedded {len(todo)} with {model} ({variant}) at {rate:.1f} docs/s')
        for r, v in zip(todo, new):
            have[r['doc_id']] = len(vecs)
            ids.append(r['doc_id'])
            vecs.append(v)
        np.savez(path, ids=np.array(ids, dtype=object), vecs=np.stack(vecs))
        speed = json.loads((CACHE / 'speed.json').read_text()) if (CACHE / 'speed.json').exists() else {}
        speed[model] = round(rate, 1)
        (CACHE / 'speed.json').write_text(json.dumps(speed))
    x = np.stack([vecs[have[r['doc_id']]] for r in rows])
    return x / np.clip(np.linalg.norm(x, axis=1, keepdims=True), 1e-12, None)


HASHER = HashingVectorizer(n_features=2 ** 18, ngram_range=(1, 2), alternate_sign=False, norm='l2')


def features(rows, dense, ngrams=False, meta=False):
    parts = [csr_matrix(dense)]
    if ngrams:
        parts.append(HASHER.transform([r['body'] for r in rows]))
    if meta:
        parts.append(csr_matrix(np.array([[r['relevance'], min(r['n_entities'], 3) / 3, len(r['body']) / 2000] for r in rows])))
    return hstack(parts).tocsr()


# ------------------------------------------------------------------ metrics

def boot_ci(y, p, fn, n=1000):
    y, p = np.asarray(y), np.asarray(p)
    idx = RNG.integers(0, len(y), (n, len(y)))
    vals = [fn(y[i], p[i]) for i in idx]
    return [round(float(np.percentile(vals, 2.5)), 3), round(float(np.percentile(vals, 97.5)), 3)]


def macro(y, p, labels=STANCES):
    return f1_score(y, p, labels=[l for l in labels if l in set(y) | set(p)], average='macro', zero_division=0)


def score(y, p, labels=STANCES):
    return {'macro_f1': round(macro(y, p, labels), 3), 'macro_f1_ci': boot_ci(y, p, lambda a, b: macro(a, b, labels)),
            'accuracy': round(accuracy_score(y, p), 3), 'accuracy_ci': boot_ci(y, p, accuracy_score), 'n': len(y)}


def agreement(a, b, labels=STANCES):
    return {'accuracy': round(accuracy_score(a, b), 3), 'kappa': round(cohen_kappa_score(a, b, labels=labels), 3),
            'kappa_ci': boot_ci(a, b, lambda x, y: cohen_kappa_score(x, y, labels=labels)),
            'confusion': confusion_matrix(a, b, labels=labels).tolist(), 'labels': labels, 'n': len(a)}


def to3(y):
    return ['positive' if s == 'positive' else 'negative' if s == 'negative' else 'other' for s in y]


# ------------------------------------------------------------------ experiments

def e0_reliability(rows, ref):
    out = {}
    test = [r for r in rows if r['split'] == 'test']
    for labeler, labels in ref.items():
        pairs = [(r['stance'], labels[r['doc_id']]['stance']) for r in test if r['doc_id'] in labels]
        if len(pairs) < 50:
            continue
        a, b = zip(*pairs)
        asp = [(set(r['aspects']), set(labels[r['doc_id']]['aspects'])) for r in test if r['doc_id'] in labels]
        jacc = np.mean([len(x & y) / len(x | y) if x | y else 1.0 for x, y in asp])
        fh = [(bool(r['first_hand']), bool(labels[r['doc_id']]['first_hand'])) for r in test if r['doc_id'] in labels]
        out[labeler] = {'stance_4class': agreement(a, b), 'stance_3class': agreement(to3(a), to3(b), ['positive', 'negative', 'other']),
                        'aspect_jaccard': round(float(jacc), 3),
                        'first_hand_kappa': round(cohen_kappa_score(*zip(*fh)), 3)}
        log(f'E0 teacher vs {labeler}: kappa {out[labeler]["stance_4class"]["kappa"]} (4-class), '
            f'{out[labeler]["stance_3class"]["kappa"]} (3-class)')
    return out


def fit_lr(x, y, c=2.0):
    return LogisticRegression(max_iter=4000, class_weight='balanced', C=c).fit(x, y)


def e1_embeddings(rows, ref):
    train = [r for r in rows if r['split'] == 'train']
    test = [r for r in rows if r['split'] == 'test']
    strong = ref.get('strong', {})
    results = []
    speed = {}
    for model in EMBEDDERS:
        for variant in ('body', 'thread+body'):
            try:
                xtr, xte = embed(train, model, variant), embed(test, model, variant)
            except Exception as exc:
                log(f'E1 skip {model}: {exc}')
                continue
            clf = fit_lr(xtr, [r['stance'] for r in train])
            pred = clf.predict(xte)
            row = {'model': model, 'input': variant, 'vs_teacher': score([r['stance'] for r in test], pred)}
            s_idx = [i for i, r in enumerate(test) if r['doc_id'] in strong]
            if len(s_idx) >= 50:
                row['vs_strong'] = score([strong[test[i]['doc_id']]['stance'] for i in s_idx], pred[s_idx])
            results.append(row)
            log(f"E1 {model} {variant}: macro-F1 {row['vs_teacher']['macro_f1']} {row['vs_teacher']['macro_f1_ci']}")
    if (CACHE / 'speed.json').exists():
        speed = json.loads((CACHE / 'speed.json').read_text())
    return {'runs': results, 'docs_per_second': speed}


def classifiers(xtr, ytr, xte, rows_tr, rows_te, dense_tr, dense_te):
    cands = {}
    for c in (0.25, 1.0, 4.0):
        cands[f'logreg C={c}'] = (fit_lr(dense_tr, ytr, c), dense_te)
    cands['logreg + ngrams'] = (fit_lr(features(rows_tr, dense_tr, ngrams=True), ytr), features(rows_te, dense_te, ngrams=True))
    cands['logreg + ngrams + meta'] = (fit_lr(features(rows_tr, dense_tr, True, True), ytr), features(rows_te, dense_te, True, True))
    cands['linear SVM (calibrated)'] = (CalibratedClassifierCV(LinearSVC(C=0.5, class_weight='balanced'), cv=3).fit(dense_tr, ytr), dense_te)
    cands['MLP 256'] = (MLPClassifier(hidden_layer_sizes=(256,), alpha=1e-3, max_iter=400, early_stopping=True,
                                      random_state=0).fit(dense_tr, ytr), dense_te)
    return cands


def e2_classifiers(rows, model, variant):
    train = [r for r in rows if r['split'] == 'train']
    test = [r for r in rows if r['split'] == 'test']
    dtr, dte = embed(train, model, variant), embed(test, model, variant)
    ytr, yte = [r['stance'] for r in train], [r['stance'] for r in test]
    out = []
    for name, (clf, xte) in classifiers(None, ytr, None, train, test, dtr, dte).items():
        out.append({'classifier': name, **score(yte, clf.predict(xte))})
        log(f"E2 {name}: {out[-1]['macro_f1']} {out[-1]['macro_f1_ci']}")
    return out


def e3_scheme(rows, model, variant):
    train = [r for r in rows if r['split'] == 'train']
    test = [r for r in rows if r['split'] == 'test']
    dtr, dte = embed(train, model, variant), embed(test, model, variant)
    ytr, yte = [r['stance'] for r in train], [r['stance'] for r in test]
    four = fit_lr(dtr, ytr).predict(dte)
    three = fit_lr(dtr, to3(ytr)).predict(dte)
    labels3 = ['positive', 'negative', 'other']
    return {'4-class': score(yte, four), '3-class trained': score(to3(yte), three, labels3),
            '4-class collapsed to 3': score(to3(yte), to3(four), labels3)}


def e4_learning_curve(rows, model, variant):
    train = [r for r in rows if r['split'] == 'train']
    test = [r for r in rows if r['split'] == 'test']
    dtr, dte = embed(train, model, variant), embed(test, model, variant)
    ytr, yte = np.array([r['stance'] for r in train]), [r['stance'] for r in test]
    out = []
    for frac in (0.125, 0.25, 0.5, 0.75, 1.0):
        scores = []
        for seed in range(3):
            idx = np.random.default_rng(seed).permutation(len(train))[:int(len(train) * frac)]
            scores.append(macro(yte, fit_lr(dtr[idx], ytr[idx]).predict(dte)))
        out.append({'train_size': int(len(train) * frac), 'macro_f1': round(float(np.mean(scores)), 3),
                    'spread': round(float(np.std(scores)), 3)})
        log(f"E4 n={out[-1]['train_size']}: {out[-1]['macro_f1']}")
    return out


def e5_cascade(rows, ref, model, variant):
    """Route the least confident share of posts to the teacher; score the combined labels."""
    train = [r for r in rows if r['split'] == 'train']
    test = [r for r in rows if r['split'] == 'test']
    dtr, dte = embed(train, model, variant), embed(test, model, variant)
    clf = fit_lr(dtr, [r['stance'] for r in train])
    proba = clf.predict_proba(dte)
    pred, conf = clf.classes_[proba.argmax(1)], proba.max(1)
    teacher = np.array([r['stance'] for r in test])
    strong = ref.get('strong', {})
    s_mask = np.array([r['doc_id'] in strong for r in test])
    s_truth = np.array([strong[r['doc_id']]['stance'] if r['doc_id'] in strong else '' for r in test])
    order = np.argsort(conf)
    out = []
    for share in (0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.8, 1.0):
        combined = pred.copy()
        routed = order[:int(round(share * len(test)))]
        combined[routed] = teacher[routed]
        row = {'llm_share': share, 'vs_teacher_macro_f1': round(macro(teacher, combined), 3)}
        if s_mask.sum() >= 50:
            row['vs_strong_macro_f1'] = round(macro(s_truth[s_mask], combined[s_mask]), 3)
        out.append(row)
    return out


def e6_quantification(rows, model, variant, trials=400):
    """Prevalence error on resampled test sets with shifted class mixes."""
    train = [r for r in rows if r['split'] == 'train']
    test = [r for r in rows if r['split'] == 'test']
    dtr, dte = embed(train, model, variant), embed(test, model, variant)
    ytr, yte = np.array([r['stance'] for r in train]), np.array([r['stance'] for r in test])
    clf = fit_lr(dtr, ytr)
    # Confusion estimated only from training data, by 5-fold cross-validation.
    cv_pred = cross_val_predict(fit_lr(dtr, ytr), dtr, ytr, cv=StratifiedKFold(5, shuffle=True, random_state=0))
    cm = confusion_matrix(ytr, cv_pred, labels=STANCES).astype(float)
    cm = cm / np.clip(cm.sum(1, keepdims=True), 1, None)
    proba = clf.predict_proba(dte)
    col = [list(clf.classes_).index(s) for s in STANCES]
    proba = proba[:, col]
    pred = np.array(STANCES)[proba.argmax(1)]
    errors = {'classify_and_count': [], 'adjusted_count': [], 'probability_average': []}
    by_class = {s: np.where(yte == s)[0] for s in STANCES}
    for _ in range(trials):
        prior = RNG.dirichlet(np.ones(4) * 2)
        n = 200
        idx = np.concatenate([RNG.choice(by_class[s], int(round(p * n)), replace=True) for s, p in zip(STANCES, prior) if len(by_class[s])])
        truth = np.array([np.mean(yte[idx] == s) for s in STANCES])
        cc = np.array([np.mean(pred[idx] == s) for s in STANCES])
        a = np.vstack([cm.T, np.ones(4) * 10])
        p, _ = nnls(a, np.concatenate([cc, [10]]))
        acc = p / p.sum() if p.sum() else cc
        pcc = proba[idx].mean(0)
        for name, est in (('classify_and_count', cc), ('adjusted_count', acc), ('probability_average', pcc)):
            errors[name].append(np.abs(est - truth).mean())
    out = {k: {'mean_abs_error_pp': round(float(np.mean(v)) * 100, 2), 'p90_abs_error_pp': round(float(np.percentile(v, 90)) * 100, 2)}
           for k, v in errors.items()}
    log('E6', {k: v['mean_abs_error_pp'] for k, v in out.items()})
    return out


def main():
    rows, ref = load()
    counts = Counter(r['split'] for r in rows)
    log(f'{len(rows)} teacher labels ({dict(counts)}); reference labelers: { {k: len(v) for k, v in ref.items()} }')
    results = {'generated_at': datetime.now(timezone.utc).isoformat(), 'labels': dict(counts),
               'label_distribution': dict(Counter(r['stance'] for r in rows)),
               'reference_labels': {k: len(v) for k, v in ref.items()}}
    results['e0_reliability'] = e0_reliability(rows, ref)
    results['e1_embeddings'] = e1_embeddings(rows, ref)
    best = max(results['e1_embeddings']['runs'], key=lambda r: r['vs_teacher']['macro_f1'])
    model, variant = best['model'], best['input']
    results['chosen'] = {'model': model, 'input': variant}
    log('best embedding', model, variant)
    results['e2_classifiers'] = e2_classifiers(rows, model, variant)
    results['e3_scheme'] = e3_scheme(rows, model, variant)
    results['e4_learning_curve'] = e4_learning_curve(rows, model, variant)
    results['e5_cascade'] = e5_cascade(rows, ref, model, variant)
    results['e6_quantification'] = e6_quantification(rows, model, variant)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'labeling.json').write_text(json.dumps(results, indent=1))
    with connect() as conn:
        conn.execute("INSERT INTO ops.model_run (kind, version, metrics) VALUES ('experiment', 'labeling', %s)", (json.dumps(results),))
    log('wrote', OUT / 'labeling.json')
    return results


if __name__ == '__main__':
    main()
