"""Helpers shared by the evaluation scripts."""
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs' / 'evaluation' / 'results'
RNG = np.random.default_rng(42)


def log(*a):
    print(datetime.now().strftime('%H:%M:%S'), *a, flush=True)


def boot_ci(y, p, fn, n=1000):
    """95% bootstrap interval of fn(y, p)."""
    y, p = np.asarray(y), np.asarray(p)
    idx = RNG.integers(0, len(y), (n, len(y)))
    vals = [fn(y[i], p[i]) for i in idx]
    return [round(float(np.percentile(vals, 2.5)), 3), round(float(np.percentile(vals, 97.5)), 3)]
