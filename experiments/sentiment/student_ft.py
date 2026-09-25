"""Fine-tuned multi-task student: one small transformer encoder, three heads.

Heads: stance (4-way softmax, class-weighted loss so rare classes count), aspects (11 independent
sigmoids), first-hand experience (1 sigmoid). Trained end to end on teacher labels; the epoch with
the best validation stance macro-F1 is kept. CPU only.
"""
import json
import random
import time
from pathlib import Path

import numpy as np

STANCES = ['positive', 'negative', 'mixed', 'neutral']


def _torch():
    import torch
    torch.set_num_threads(4)
    return torch


def text_of(row, with_thread):
    body = row['body'][:1200]
    return (row.get('thread') or '', body) if with_thread else (body, None)


class Student:
    def __init__(self, base, aspects, device='cpu'):
        torch = _torch()
        from transformers import AutoModel, AutoTokenizer
        self.base, self.aspects = base, list(aspects)
        self.tok = AutoTokenizer.from_pretrained(base)
        self.encoder = AutoModel.from_pretrained(base)
        hidden = self.encoder.config.hidden_size
        self.dropout = torch.nn.Dropout(0.1)
        self.stance = torch.nn.Linear(hidden, len(STANCES))
        self.aspect = torch.nn.Linear(hidden, len(self.aspects))
        self.first = torch.nn.Linear(hidden, 1)
        self.modules = torch.nn.ModuleList([self.encoder, self.stance, self.aspect, self.first])

    def forward(self, batch, train=False):
        self.modules.train(train)
        out = self.encoder(**batch).last_hidden_state
        mask = batch['attention_mask'].unsqueeze(-1).float()
        pooled = (out * mask).sum(1) / mask.sum(1).clamp(min=1)     # mean pooling
        pooled = self.dropout(pooled) if train else pooled
        return self.stance(pooled), self.aspect(pooled), self.first(pooled).squeeze(-1)

    def encode(self, rows, with_thread, max_len=160):
        a, b = zip(*[text_of(r, with_thread) for r in rows])
        return self.tok(list(a), list(b) if with_thread else None, truncation=True, max_length=max_len,
                        padding=True, return_tensors='pt')

    def predict(self, rows, with_thread, batch_size=64):
        torch = _torch()
        stance_p, aspect_p, first_p = [], [], []
        order = np.argsort([len(r['body']) for r in rows])
        with torch.inference_mode():
            for i in range(0, len(rows), batch_size):
                chunk = [rows[j] for j in order[i:i + batch_size]]
                s, a, f = self.forward(self.encode(chunk, with_thread))
                stance_p.append(torch.softmax(s, -1).numpy())
                aspect_p.append(torch.sigmoid(a).numpy())
                first_p.append(torch.sigmoid(f).numpy())
        inv = np.empty_like(order)
        inv[order] = np.arange(len(order))
        return np.concatenate(stance_p)[inv], np.concatenate(aspect_p)[inv], np.concatenate(first_p)[inv]

    def save(self, path, meta):
        torch = _torch()
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        self.encoder.save_pretrained(path / 'encoder')
        self.tok.save_pretrained(path / 'encoder')
        torch.save({'stance': self.stance.state_dict(), 'aspect': self.aspect.state_dict(),
                    'first': self.first.state_dict()}, path / 'heads.pt')
        (path / 'meta.json').write_text(json.dumps({**meta, 'aspects': self.aspects}))

    @classmethod
    def load(cls, path):
        torch = _torch()
        path = Path(path)
        meta = json.loads((path / 'meta.json').read_text())
        student = cls(str(path / 'encoder'), meta['aspects'])
        heads = torch.load(path / 'heads.pt')
        student.stance.load_state_dict(heads['stance'])
        student.aspect.load_state_dict(heads['aspect'])
        student.first.load_state_dict(heads['first'])
        student.meta = meta
        return student


def train(rows, aspects, base='sentence-transformers/all-MiniLM-L6-v2', with_thread=False, epochs=5, lr=5e-5,
          batch_size=16, val_share=0.12, seed=0, log=print):
    """rows: dicts with body, thread, stance, aspects, first_hand. Returns (student, history)."""
    torch = _torch()
    from sklearn.metrics import f1_score
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    rows = list(rows)
    random.shuffle(rows)
    n_val = int(len(rows) * val_share)
    val, tr = rows[:n_val], rows[n_val:]
    student = Student(base, aspects)
    counts = np.array([sum(r['stance'] == s for r in tr) for s in STANCES], dtype=float)
    weights = torch.tensor(counts.sum() / (len(STANCES) * np.clip(counts, 1, None)), dtype=torch.float32)
    ce = torch.nn.CrossEntropyLoss(weight=weights)
    bce = torch.nn.BCEWithLogitsLoss()
    params = [p for m in student.modules for p in m.parameters()]
    opt = torch.optim.AdamW(params, lr=lr, weight_decay=0.01)
    steps = epochs * ((len(tr) + batch_size - 1) // batch_size)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / (0.1 * steps)) * max(0.0, (steps - s) / steps))
    best, best_state, history = -1, None, []
    for epoch in range(epochs):
        started = time.monotonic()
        random.shuffle(tr)
        total = 0.0
        for i in range(0, len(tr), batch_size):
            chunk = tr[i:i + batch_size]
            s, a, f = student.forward(student.encode(chunk, with_thread), train=True)
            y_s = torch.tensor([STANCES.index(r['stance']) for r in chunk])
            y_a = torch.tensor([[x in r['aspects'] for x in student.aspects] for r in chunk], dtype=torch.float32)
            y_f = torch.tensor([bool(r['first_hand']) for r in chunk], dtype=torch.float32)
            loss = ce(s, y_s) + 0.5 * bce(a, y_a) + 0.3 * bce(f, y_f)
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(params, 1.0)
            opt.step()
            sched.step()
            total += float(loss) * len(chunk)
        p, _, _ = student.predict(val, with_thread)
        val_f1 = f1_score([r['stance'] for r in val], [STANCES[i] for i in p.argmax(1)], average='macro')
        history.append({'epoch': epoch + 1, 'loss': round(total / len(tr), 4), 'val_macro_f1': round(val_f1, 3),
                        'seconds': round(time.monotonic() - started)})
        log(f'epoch {epoch + 1}: loss {history[-1]["loss"]}, val macro-F1 {val_f1:.3f} ({history[-1]["seconds"]}s)')
        if val_f1 > best:
            best = val_f1
            best_state = {k: {n: t.detach().clone() for n, t in m.state_dict().items()} for k, m in
                          zip(['encoder', 'stance', 'aspect', 'first'], student.modules)}
    for k, m in zip(['encoder', 'stance', 'aspect', 'first'], student.modules):
        m.load_state_dict(best_state[k])
    return student, history
