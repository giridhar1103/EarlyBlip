"""Backtest: does the emerging score find things that actually become bigger topics?

    EARLYBLIP_DATA_DIR=/var/lib/earlyblip .venv/bin/python -m evaluations.detector

For each weekly as-of date, rank terms (and canonical technologies) using only data up to that date. Then
look at the following 4 weeks:
  sustained  = mentions in the next 28 days are at least 1.5x what the term's pre-trend baseline predicts,
               and at least 15 mentions (it became a bigger topic, not a one-day spike that vanished)
  breakout   = at least 3x baseline and 30+ mentions in the next 28 days
Compared rankings: the emerging score, raw volume in the last 7 days, and raw growth ratio.
Metrics: precision@k for sustained, recall of breakouts in the top 50, and median days from flag to peak week.
"""
import json
import statistics
from datetime import datetime, timedelta, timezone

from earlyblip import trends
from earlyblip.db import connect
from evaluations.common import OUT, log

HORIZON = 28
KS = (10, 25, 50)


def future(conn, kind, as_of):
    src = trends.SOURCES[kind]
    rows = conn.execute(f'''WITH s AS ({src}) SELECT key, sum(stories + comments) AS m,
                              array_agg(day ORDER BY stories + comments DESC) AS by_volume
                            FROM s WHERE day > %s AND day <= %s GROUP BY key''',
                        (as_of, as_of + timedelta(HORIZON))).fetchall()
    items = conn.execute('SELECT coalesce(sum(items), 0) AS n FROM ops.term_day_run WHERE day > %s AND day <= %s',
                         (as_of, as_of + timedelta(HORIZON))).fetchone()['n']
    return {r['key']: (r['m'], r['by_volume'][0]) for r in rows}, items


def outcomes(result, fut, fut_items):
    out = {}
    for key, (status, score, d) in result.items():
        m, peak_day = fut.get(key, (0, None))
        base = d['base_rate'] if d['base_rate'] is not None else 0.0
        expected = max(base * fut_items / 1e4, 1.0)
        out[key] = {'sustained': m >= 15 and m >= 1.5 * expected, 'breakout': m >= 30 and m >= 3 * expected,
                    'future': m, 'peak_day': peak_day}
    return out


def rankings(result):
    ranked = {
        'emerging score': sorted((k for k, v in result.items() if v[1] > 0), key=lambda k: -result[k][1]),
        'raw volume (7 days)': sorted(result, key=lambda k: -result[k][2]['mentions_7d']),
        'raw growth ratio': sorted((k for k, v in result.items() if v[2]['mentions_7d'] >= 8), key=lambda k: -result[k][2]['growth']),
    }
    return ranked


def run_kind(kind, conn):
    days = [r['day'] for r in conn.execute('SELECT day FROM ops.term_day_run ORDER BY day')]
    first, last = days[0], days[-1]
    as_ofs = []
    d = first + timedelta(days=63)            # enough history for a baseline
    while d <= last - timedelta(HORIZON):
        as_ofs.append(d)
        d += timedelta(days=7)
    per_date, agg = [], {}
    for as_of in as_ofs:
        result = trends.compute(kind, as_of=as_of, with_series=False, conn=conn)
        fut, fut_items = future(conn, kind, as_of)
        outc = outcomes(result, fut, fut_items)
        breakouts = {k for k, o in outc.items() if o['breakout']}
        row = {'as_of': as_of.isoformat(), 'candidates': len(result), 'breakouts': len(breakouts)}
        for name, ranking in rankings(result).items():
            m = agg.setdefault(name, {f'p@{k}': [] for k in KS} | {'recall@50': [], 'lead_days': []})
            for k in KS:
                top = ranking[:k]
                if top:
                    m[f'p@{k}'].append(sum(outc[t]['sustained'] for t in top) / len(top))
            if breakouts:
                m['recall@50'].append(len(set(ranking[:50]) & breakouts) / len(breakouts))
            for t in ranking[:25]:
                if outc[t]['sustained'] and outc[t]['peak_day']:
                    m['lead_days'].append((outc[t]['peak_day'] - as_of).days)
            row[name] = {f'p@{k}': round(sum(outc[t]['sustained'] for t in ranking[:k]) / max(1, len(ranking[:k])), 3) for k in KS}
        per_date.append(row)
        log(kind, as_of, {n: row[n]['p@25'] for n in rankings(result)})
    summary = {name: {**{k: round(statistics.mean(v), 3) if v else None for k, v in m.items() if k != 'lead_days'},
                      'median_lead_days': statistics.median(m['lead_days']) if m['lead_days'] else None}
               for name, m in agg.items()}
    return {'as_of_dates': len(as_ofs), 'summary': summary, 'per_date': per_date}


def main():
    out = {'generated_at': datetime.now(timezone.utc).isoformat(), 'horizon_days': HORIZON,
           'definitions': {'sustained': 'next-28-day mentions >= 15 and >= 1.5x the pre-trend baseline expectation',
                           'breakout': 'next-28-day mentions >= 30 and >= 3x the baseline expectation'}}
    with connect() as conn:
        for kind in ('term', 'tech'):
            has = conn.execute('SELECT count(*) AS n FROM gold.term_meta WHERE is_tech').fetchone()['n'] if kind == 'tech' else 1
            if has:
                out[kind] = run_kind(kind, conn)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'detector.json').write_text(json.dumps(out, indent=1, default=str))
    with connect() as conn:
        conn.execute("INSERT INTO ops.model_run (kind, version, metrics) VALUES ('experiment', 'detector', %s)",
                     (json.dumps(out, default=str),))
    for kind in ('term', 'tech'):
        if kind in out:
            log(kind, json.dumps(out[kind]['summary']))


if __name__ == '__main__':
    main()
