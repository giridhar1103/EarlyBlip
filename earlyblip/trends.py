"""Trend metrics and lifecycle labels for raw terms and canonical technologies.

Every metric can be computed as of a past date using only data up to that date, which is what the
backtest relies on. Counts are normalised per 10,000 HN posts so site-wide volume and weekday swings
do not look like trends.
"""
import json
import math
from datetime import datetime, timedelta, timezone

from .db import connect

HISTORY = 183
NEW_SILENCE = 30        # days of observed silence before first mention for a term to count as new
NEW_WINDOW = 45         # first mention within this many days
WEEKS = 26

SOURCES = {
    'term': 'SELECT term AS key, day, stories, comments, threads, authors, points, frontpage, press, press_tone FROM gold.term_day',
    'tech': '''SELECT m.canonical AS key, d.day, sum(d.stories)::int AS stories, sum(d.comments)::int AS comments,
                      sum(d.threads)::int AS threads, sum(d.authors)::int AS authors, sum(d.points)::int AS points,
                      sum(d.frontpage)::int AS frontpage, sum(d.press)::int AS press, sum(d.press_tone)::real AS press_tone
               FROM gold.term_day d JOIN gold.term_meta m ON m.term = d.term AND m.is_tech GROUP BY 1, 2''',
}


def totals(conn, as_of):
    rows = conn.execute('SELECT day, items, press FROM ops.term_day_run WHERE day <= %s ORDER BY day', (as_of,)).fetchall()
    first = rows[0]['day'] if rows else as_of

    def span(lo, hi, field='items'):
        return sum(r[field] for r in rows if lo < r['day'] <= hi)
    return {
        'first_day': first,
        'items7': span(as_of - timedelta(7), as_of), 'items_prev7': span(as_of - timedelta(14), as_of - timedelta(7)),
        'items28': span(as_of - timedelta(28), as_of), 'items_base': span(as_of - timedelta(HISTORY), as_of - timedelta(28)),
        'press28': span(as_of - timedelta(28), as_of, 'press'),
        'press_base': span(as_of - timedelta(HISTORY), as_of - timedelta(28), 'press'),
        'weekly_items': {r['day'] - timedelta(r['day'].weekday()): 0 for r in rows},
        'rows': rows,
    }


def window_stats(conn, kind, as_of, min_28d=5):
    src = SOURCES[kind]
    return conn.execute(f'''
        WITH s AS ({src}), w AS (
          SELECT key, day, stories + comments AS m, threads, authors, points, frontpage, stories, press, press_tone
          FROM s WHERE day <= %(a)s AND day > %(a)s - {HISTORY})
        SELECT key,
          sum(m) FILTER (WHERE day > %(a)s - 7) AS m7,
          sum(m) FILTER (WHERE day > %(a)s - 14 AND day <= %(a)s - 7) AS m_prev7,
          sum(m) FILTER (WHERE day > %(a)s - 28) AS m28,
          coalesce(sum(m) FILTER (WHERE day <= %(a)s - 28), 0) AS m_base,
          coalesce(sum(threads) FILTER (WHERE day > %(a)s - 7), 0) AS threads7,
          coalesce(sum(threads) FILTER (WHERE day > %(a)s - 28), 0) AS threads28,
          coalesce(sum(authors) FILTER (WHERE day > %(a)s - 7), 0) AS authors7,
          coalesce(sum(stories) FILTER (WHERE day > %(a)s - 28), 0) AS stories28,
          coalesce(sum(frontpage) FILTER (WHERE day > %(a)s - 28), 0) AS frontpage28,
          coalesce(sum(points) FILTER (WHERE day > %(a)s - 28), 0) AS points28,
          coalesce(sum(press) FILTER (WHERE day > %(a)s - 28), 0) AS press28,
          coalesce(sum(press) FILTER (WHERE day <= %(a)s - 28), 0) AS press_base,
          coalesce(sum(press_tone) FILTER (WHERE day > %(a)s - 28), 0) AS press_tone28,
          min(day) FILTER (WHERE m > 0) AS first_day,
          min(day) FILTER (WHERE press > 0) AS press_first_any,
          min(day) FILTER (WHERE press > 0 AND day >= f.first_day) AS press_first_day
        FROM w JOIN (SELECT key AS k, min(day) FILTER (WHERE m > 0) AS first_day FROM w GROUP BY key) f ON f.k = w.key
        GROUP BY key
        HAVING coalesce(sum(m) FILTER (WHERE day > %(a)s - 28), 0) >= %(min)s''', {'a': as_of, 'min': min_28d}).fetchall()


def weekly(conn, kind, keys, as_of):
    if not keys:
        return {}
    rows = conn.execute(f'''WITH s AS ({SOURCES[kind]})
        SELECT key, date_trunc('week', day)::date AS week, sum(stories + comments) AS m, sum(press) AS press
        FROM s WHERE key = ANY(%s) AND day <= %s AND day > %s GROUP BY 1, 2''',
                        (list(keys), as_of, as_of - timedelta(weeks=WEEKS))).fetchall()
    out = {}
    for r in rows:
        out.setdefault(r['key'], {})[r['week']] = (r['m'], r['press'])
    return out


def classify(s, t, as_of, series=None, week_items=None):
    """Metrics, lifecycle status and emerging score for one key."""
    m7, prev7 = s['m7'] or 0, s['m_prev7'] or 0
    rate7 = m7 / t['items7'] * 1e4 if t['items7'] else 0.0
    base_rate = s['m_base'] / t['items_base'] * 1e4 if t['items_base'] else None
    expected = (base_rate or 0) * t['items7'] / 1e4
    growth = (m7 + 1) / (expected + 1)
    z = (m7 - expected) / math.sqrt(expected + 1)
    accel = (m7 + 1) / (prev7 * (t['items7'] / t['items_prev7'] if t['items_prev7'] else 1) + 1)
    silence = (s['first_day'] - t['first_day']).days if s['first_day'] else 0
    is_new = bool(s['first_day']) and silence >= NEW_SILENCE and s['first_day'] > as_of - timedelta(NEW_WINDOW) and (s['m28'] or 0) >= 8
    weeks, peak_rate, last_rate = [], 0.0, None
    if series is not None:
        start = as_of - timedelta(days=as_of.weekday()) - timedelta(weeks=WEEKS - 1)
        for i in range(WEEKS):
            w = start + timedelta(weeks=i)
            m, press = series.get(w, (0, 0))
            items = week_items.get(w, 0) if week_items else 0
            rate = m / items * 1e4 if items else None
            weeks.append({'week': w.isoformat(), 'mentions': m, 'press': press, 'rate': round(rate, 3) if rate is not None else None})
        rates = [w['rate'] for w in weeks[-12:-1] if w['rate'] is not None]
        peak_rate = max(rates) if rates else 0.0
        last_rate = rate7
    cooling = (series is not None and base_rate is not None and peak_rate >= 2 * max(base_rate, 0.05)
               and last_rate is not None and last_rate <= 0.5 * peak_rate and (s['m28'] or 0) >= 10)
    if is_new:
        status = 'new'
    elif z >= 6 and growth >= 3 and m7 >= 15:
        status = 'surging'
    elif growth >= 1.8 and z >= 3 and accel >= 0.8 and m7 >= 8:
        status = 'rising'
    elif cooling:
        status = 'cooling'
    elif (s['m28'] or 0) >= 20:
        status = 'steady'
    else:
        status = 'quiet'
    threads7 = s['threads7'] or 0
    score = math.log2(max(growth, 1.0)) * math.log1p(threads7) * (1.5 if is_new else 1.0) * (1.0 if z >= 2 else 0.3)
    if status in ('cooling', 'quiet'):
        score = 0.0
    press_lag = (s['press_first_day'] - s['first_day']).days if is_new and s['press_first_day'] and s['first_day'] else None
    return status, round(score, 4), {
        'mentions_7d': m7, 'mentions_prev_7d': prev7, 'mentions_28d': s['m28'] or 0, 'mentions_base': s['m_base'],
        'rate_7d': round(rate7, 3), 'base_rate': round(base_rate, 3) if base_rate is not None else None,
        'growth': round(growth, 2), 'z': round(z, 2), 'acceleration': round(accel, 2),
        'threads_7d': threads7, 'threads_28d': s['threads28'], 'authors_7d': s['authors7'],
        'stories_28d': s['stories28'], 'frontpage_28d': s['frontpage28'], 'points_28d': s['points28'],
        'press_28d': s['press28'], 'press_base': s['press_base'],
        'press_tone_28d': round(s['press_tone28'] / s['press28'], 2) if s['press28'] else None,
        'press_share_28d': round(s['press28'] / t['press28'] * 1e4, 3) if t['press28'] else None,
        'first_seen': s['first_day'].isoformat() if s['first_day'] else None, 'observed_silence_days': silence,
        'press_first_seen': s['press_first_day'].isoformat() if s['press_first_day'] else None, 'press_lag_days': press_lag,
        # the press used this name before engineers did: probably a different thing with the same name
        'press_name_collision': bool(is_new and s['press_first_any'] and s['first_day'] and s['press_first_any'] < s['first_day']),
        'peak_weekly_rate': round(peak_rate, 3), 'weekly': weeks,
    }


def compute(kind, as_of=None, keep=None, with_series=True, conn=None):
    """Return {key: (status, score, data)} as of a date."""
    as_of = as_of or datetime.now(timezone.utc).date()

    def run(c):
        t = totals(c, as_of)
        week_items = {}
        for r in t['rows']:
            w = r['day'] - timedelta(days=r['day'].weekday())
            week_items[w] = week_items.get(w, 0) + r['items']
        stats = window_stats(c, kind, as_of)
        if keep is not None:
            stats = [s for s in stats if s['key'] in keep]
        series = weekly(c, kind, [s['key'] for s in stats], as_of) if with_series else {}
        return {s['key']: classify(s, t, as_of, series.get(s['key'], {}) if with_series else None, week_items) for s in stats}
    if conn is not None:
        return run(conn)
    with connect() as c:
        return run(c)


def refresh(kinds=('term', 'tech')):
    now = datetime.now(timezone.utc)
    counts = {}
    for kind in kinds:
        with connect() as conn:
            result = compute(kind, conn=conn, with_series=True)
            conn.execute('DELETE FROM gold.trend WHERE kind=%s', (kind,))
            with conn.cursor().copy('COPY gold.trend (kind, key, status, score, data, computed_at) FROM STDIN') as copy:
                for key, (status, score, data) in result.items():
                    copy.write_row((kind, key, status, score, json.dumps(data), now))
        counts[kind] = len(result)
    return counts
