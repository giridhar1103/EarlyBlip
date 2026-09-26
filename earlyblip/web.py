"""Public read-only API for the radar and its health pages. Runs as the earlyblip-web identity."""
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .db import connect

STATIC = Path(__file__).parent / 'static'
app = FastAPI(title='EarlyBlip', docs_url=None, redoc_url=None, openapi_url=None)
app.mount('/assets', StaticFiles(directory=STATIC), name='assets')


@app.middleware('http')
async def headers(request, call_next):
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-cache'
    response.headers['Content-Security-Policy'] = ("default-src 'self'; script-src 'self' https://static.cloudflareinsights.com; "
                                                   "style-src 'self' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
                                                   "img-src 'self' data:; connect-src 'self' https://cloudflareinsights.com; "
                                                   "object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


def _db(fn):
    try:
        with connect() as conn:
            return fn(conn)
    except psycopg.Error:
        raise HTTPException(503, 'Data temporarily unavailable')


def _every(seconds, fn, initial=0):
    """Keep a slow payload warm in the background so page loads never wait on it."""
    def loop():
        time.sleep(initial)
        while True:
            try:
                fn()
            except Exception:
                pass
            time.sleep(seconds)
    threading.Thread(target=loop, daemon=True).start()


@app.api_route('/', methods=['GET', 'HEAD'], include_in_schema=False)
def index():
    return FileResponse(STATIC / 'index.html')


@app.get('/healthz')
def health():
    return _db(lambda c: {'status': 'ok', 'technologies': c.execute("SELECT count(*) AS n FROM gold.trend WHERE kind='tech'").fetchone()['n']})


# ------------------------------------------------------------------ pipeline

@app.get('/api/pipeline')
def pipeline():
    def q(c):
        days = c.execute('''SELECT source, (window_start AT TIME ZONE 'UTC')::date AS day,
                                   count(*) AS total, count(*) FILTER (WHERE status='done') AS done,
                                   count(*) FILTER (WHERE status IN ('failed','dead')) AS failed,
                                   count(*) FILTER (WHERE status='missing') AS missing,
                                   coalesce(sum(rows_kept) FILTER (WHERE status='done'), 0) AS rows
                            FROM ops.partition GROUP BY 1, 2 ORDER BY 2''').fetchall()
        attempts = c.execute('''SELECT source, outcome, count(*) AS n, round(avg(seconds)::numeric, 2) AS avg_seconds
                                FROM ops.partition_attempt WHERE at > now() - interval '24 hours' GROUP BY 1, 2''').fetchall()
        failures = c.execute('''SELECT source, window_start, attempts, status, left(split_part(last_error, E'\\n', 1), 160) AS error
                                FROM ops.partition WHERE status IN ('failed','dead') ORDER BY window_start DESC LIMIT 10''').fetchall()
        fresh = c.execute('''SELECT source, max(window_end) FILTER (WHERE status='done') AS loaded_through,
                                    count(*) FILTER (WHERE status='done') AS done, count(*) AS total,
                                    count(*) FILTER (WHERE settle_at IS NOT NULL) AS awaiting_settle
                             FROM ops.partition GROUP BY 1''').fetchall()
        deleted = c.execute('SELECT * FROM ops.bronze_ledger').fetchall()
        sizes = c.execute('''SELECT (SELECT reltuples::bigint FROM pg_class WHERE oid = 'silver.hn_item'::regclass) AS hn_items,
                                   (SELECT reltuples::bigint FROM pg_class WHERE oid = 'silver.gdelt_article'::regclass) AS press_articles,
                                   (SELECT count(*) FROM gold.term_vocab) AS vocabulary,
                                   (SELECT reltuples::bigint FROM pg_class WHERE oid = 'gold.term_day'::regclass) AS term_days,
                                   pg_database_size(current_database()) AS database_bytes''').fetchone()
        ingest = c.execute("SELECT detail FROM ops.heartbeat WHERE worker='ingest'").fetchone()
        raw = (ingest['detail'] or {}).get('raw', {}) if ingest else {}
        return {'days': days, 'attempts_24h': attempts, 'failures': failures, 'freshness': fresh, 'bronze_deleted': deleted,
                'sizes': sizes, 'raw_held': raw}
    return _db(q)


# ------------------------------------------------------------------ live

CHECK_SQL = {
    'hn_fresh': ("Hacker News is fresh (loaded within 2 h)",
                 "SELECT now() - max(window_end) < interval '2 hours' AS ok, max(window_end) AS detail FROM ops.partition WHERE source='hn' AND status='done'"),
    'gdelt_fresh': ("Press feed is fresh (loaded within 1 h)",
                    "SELECT now() - max(window_end) < interval '1 hour' AS ok, max(window_end) AS detail FROM ops.partition WHERE source='gdelt' AND status='done'"),
    'no_dead': ("No window has exhausted its retries",
                "SELECT count(*) = 0 AS ok, count(*) AS detail FROM ops.partition WHERE status='dead'"),
    'raw_clean': ("Raw files are deleted after loading (under 200 MB held)",
                  '''SELECT coalesce((detail->'raw'->>'bytes')::bigint, 0) < 200e6 AS ok,
                            pg_size_pretty(coalesce((detail->'raw'->>'bytes')::bigint, 0)) AS detail
                     FROM ops.heartbeat WHERE worker='ingest' '''),
    'terms_fresh': ("Term counts recomputed within 2 h",
                    "SELECT now() - max(computed_at) < interval '2 hours' AS ok, max(computed_at) AS detail FROM ops.term_day_run"),
    'trends_fresh': ("Radar trends recomputed within 2 h",
                     "SELECT now() - max(computed_at) < interval '2 hours' AS ok, max(computed_at) AS detail FROM gold.trend"),
    'classified': ("Every radar mover has been classified",
                   '''SELECT count(*) = 0 AS ok, count(*) AS detail FROM gold.trend t WHERE t.kind='term'
                      AND t.status IN ('new','surging') AND (t.data->>'mentions_7d')::int >= 8
                      AND NOT EXISTS (SELECT 1 FROM gold.term_meta m WHERE m.term = t.key)'''),
    'notes_fresh': ("Notes on the movers written within 12 h",
                    "SELECT now() - max(created_at) < interval '12 hours' AS ok, max(created_at) AS detail FROM gold.tech_brief"),
    # Compared with the same 24 hours a week earlier: weekends carry about half the weekday news volume.
    'hn_volume': ("HN volume in the last 24 h is within 0.5x to 2x of the same day last week",
                  '''WITH d AS (SELECT count(*) FILTER (WHERE created_at > now() - interval '24 hours') AS last,
                                     count(*) FILTER (WHERE created_at BETWEEN now() - interval '8 days' AND now() - interval '7 days') AS ref
                              FROM silver.hn_item WHERE created_at > now() - interval '8 days')
                     SELECT last BETWEEN ref * 0.5 AND ref * 2 AS ok, round(last::numeric / nullif(ref, 0), 2) AS detail FROM d'''),
    'press_volume': ("Press volume in the last 24 h is within 0.5x to 2x of the same day last week",
                     '''WITH d AS (SELECT count(*) FILTER (WHERE published_at > now() - interval '24 hours') AS last,
                                        count(*) FILTER (WHERE published_at BETWEEN now() - interval '8 days' AND now() - interval '7 days') AS ref
                                 FROM silver.gdelt_article WHERE published_at > now() - interval '8 days')
                        SELECT last BETWEEN ref * 0.5 AND ref * 2 AS ok, round(last::numeric / nullif(ref, 0), 2) AS detail FROM d'''),
}
_live_cache = {'data': None}


def _live():
    def q(c):
        checks = []
        for key, (label, sql) in CHECK_SQL.items():
            row = c.execute(sql).fetchone()
            checks.append({'key': key, 'label': label, 'ok': bool(row and row['ok']), 'detail': row['detail'] if row else None})
        throughput = c.execute('''
            SELECT source, date_trunc('hour', at) + floor(extract(minute FROM at) / 30) * interval '30 min' AS bucket,
                   count(*) FILTER (WHERE outcome='done') AS done, count(*) FILTER (WHERE outcome IN ('failed','dead')) AS failed,
                   coalesce(sum(rows_kept) FILTER (WHERE outcome='done'), 0) AS rows
            FROM ops.partition_attempt WHERE at > now() - interval '24 hours' GROUP BY 1, 2 ORDER BY 2''').fetchall()
        llm = c.execute('''
            SELECT purpose, tier, count(*) AS calls, round(avg(ok::int)::numeric, 3) AS success,
                   round(percentile_cont(0.5) WITHIN GROUP (ORDER BY seconds)::numeric, 1) AS p50,
                   round(percentile_cont(0.95) WITHIN GROUP (ORDER BY seconds)::numeric, 1) AS p95,
                   sum(input_tokens) AS input_tokens, sum(output_tokens) AS output_tokens, round(sum(cost_usd)::numeric, 2) AS cost_usd,
                   count(*) FILTER (WHERE fallback_depth > 0) AS fallbacks
            FROM ops.llm_call WHERE at > now() - interval '7 days' AND purpose IN ('term_classify','alias_merge','tech_brief')
            GROUP BY 1, 2 ORDER BY 3 DESC''').fetchall()
        llm_errors = c.execute('''SELECT error_kind, count(*) AS n FROM ops.llm_call WHERE NOT ok AND at > now() - interval '7 days'
                                  GROUP BY 1 ORDER BY 2 DESC''').fetchall()
        llm_hourly = c.execute('''SELECT date_trunc('hour', at) AS hour, count(*) FILTER (WHERE ok) AS ok, count(*) FILTER (WHERE NOT ok) AS failed
                                  FROM ops.llm_call WHERE at > now() - interval '48 hours' GROUP BY 1 ORDER BY 1''').fetchall()
        work = c.execute('''SELECT (SELECT count(*) FROM gold.term_meta WHERE decided_at > now() - interval '24 hours') AS classified_24h,
                                   (SELECT count(*) FROM gold.term_meta WHERE decided_at > now() - interval '24 hours' AND is_tech) AS accepted_24h,
                                   (SELECT count(*) FROM gold.tech_brief WHERE created_at > now() - interval '24 hours') AS notes_24h,
                                   (SELECT count(*) FROM gold.trend WHERE kind='tech') AS technologies,
                                   (SELECT count(*) FROM gold.term_meta) AS classified_total''').fetchone()
        events = c.execute('''
            (SELECT at, 'ingest' AS kind, source || ' ' || to_char(window_start AT TIME ZONE 'UTC', 'MM-DD HH24:MI') || ' ' || outcome ||
                    coalesce(': ' || left(split_part(error, E'\\n', 1), 90), '') AS text, outcome IN ('failed','dead') AS bad
             FROM ops.partition_attempt WHERE outcome <> 'done' ORDER BY at DESC LIMIT 15)
            UNION ALL
            (SELECT at, 'model', purpose || ' failed: ' || coalesce(error_kind, 'error'), true FROM ops.llm_call WHERE NOT ok ORDER BY at DESC LIMIT 15)
            UNION ALL
            (SELECT max(created_at), 'note', count(*) || ' notes written', false FROM gold.tech_brief
             GROUP BY date_trunc('hour', created_at) ORDER BY 1 DESC LIMIT 6)
            UNION ALL
            (SELECT max(decided_at), 'classify', count(*) || ' terms classified, ' || count(*) FILTER (WHERE is_tech) || ' technologies', false
             FROM gold.term_meta GROUP BY date_trunc('hour', decided_at) ORDER BY 1 DESC LIMIT 6)
            UNION ALL
            (SELECT max(at), 'ingest', source || ': ' || count(*) || ' windows loaded, ' || coalesce(sum(rows_kept), 0) || ' rows', false
             FROM ops.partition_attempt WHERE outcome='done' AND at > now() - interval '6 hours'
             GROUP BY source, date_trunc('hour', at) ORDER BY 1 DESC LIMIT 12)
            ORDER BY at DESC LIMIT 40''').fetchall()
        return {'now': datetime.now(timezone.utc), 'heartbeats': c.execute('SELECT * FROM ops.heartbeat ORDER BY worker').fetchall(),
                'checks': checks, 'throughput': throughput, 'llm': llm, 'llm_errors': llm_errors, 'llm_hourly': llm_hourly,
                'work': work, 'events': events}
    return _db(q)


@app.get('/api/live')
def live():
    return _live_cache['data'] or _live()


# ------------------------------------------------------------------ evaluation

def _sentiment_summary(labeling, finetune):
    """The side investigation, reduced to the numbers that carry its conclusion."""
    if not labeling:
        return None
    m = labeling['metrics']
    runs = m['e1_embeddings']['runs']
    best = max(runs, key=lambda r: r['vs_teacher']['macro_f1'])
    ft = finetune['metrics']['runs'][0] if finetune and finetune['metrics'].get('runs') else None
    strong = m['e0_reliability'].get('strong', {}).get('stance_4class', {})
    return {'labels': m['labels'], 'kappa': strong.get('kappa'), 'kappa_ci': strong.get('kappa_ci'),
            'best_frozen': {'model': best['model'].split('/')[-1], 'macro_f1': best['vs_teacher']['macro_f1'],
                            'ci': best['vs_teacher']['macro_f1_ci']},
            'embeddings_tried': len({r['model'] for r in runs}),
            'three_class': m['e3_scheme']['3-class trained']['macro_f1'],
            'finetuned': {'macro_f1': ft['vs_teacher']['macro_f1'], 'ci': ft['vs_teacher']['macro_f1_ci']} if ft else None,
            'quantification': {k: v['mean_abs_error_pp'] for k, v in m['e6_quantification'].items()},
            'learning_curve': m['e4_learning_curve']}


@app.get('/api/evaluation')
def evaluation():
    def q(c):
        latest = lambda version: c.execute('''SELECT metrics, at FROM ops.model_run WHERE kind='experiment' AND version=%s
                                            ORDER BY at DESC LIMIT 1''', (version,)).fetchone()
        return {'detector': latest('detector'), 'canon': latest('canon'), 'briefs': latest('briefs'),
                'sentiment': _sentiment_summary(latest('labeling'), latest('finetune'))}
    return _db(q)


# ------------------------------------------------------------------ radar

LAUNCH = date(2026, 9, 26)


def _tech_rows(c):
    rows = c.execute('''SELECT t.key, t.status, t.score, t.data, t.computed_at, m.category, m.description
                        FROM gold.trend t LEFT JOIN LATERAL (SELECT category, description FROM gold.term_meta
                             WHERE is_tech AND canonical = t.key ORDER BY length(term) LIMIT 1) m ON true
                        WHERE t.kind='tech' ''').fetchall()
    return [{'key': r['key'], 'status': r['status'], 'score': r['score'], 'category': r['category'],
             'description': r['description'], 'computed_at': r['computed_at'], **_slim(r['data'])} for r in rows]


def _slim(d, weeks=12):
    keep = ('mentions_7d', 'mentions_prev_7d', 'mentions_28d', 'growth', 'z', 'acceleration', 'rate_7d', 'base_rate',
            'threads_7d', 'threads_28d', 'authors_7d', 'frontpage_28d', 'points_28d', 'press_28d', 'press_tone_28d',
            'first_seen', 'press_first_seen', 'press_lag_days', 'press_name_collision', 'peak_weekly_rate')
    out = {k: d.get(k) for k in keep}
    out['weekly'] = [{'week': w['week'], 'rate': w['rate'], 'mentions': w['mentions'], 'press': w['press']}
                     for w in d.get('weekly', [])[-weeks:]]
    return out


@app.get('/api/radar')
def radar():
    def q(c):
        techs = _tech_rows(c)
        by = lambda st: [t for t in techs if t['status'] in st]
        movers = sorted(by(('new', 'surging', 'rising')), key=lambda t: -t['score'])
        new = sorted(by(('new',)), key=lambda t: t['first_seen'] or '', reverse=True)
        cooling = sorted(by(('cooling',)), key=lambda t: (t['rate_7d'] or 0) / max(t['peak_weekly_rate'] or 1e-9, 1e-9))
        words = c.execute('''SELECT t.key, t.status, t.score, (t.data->>'growth')::float AS growth,
                                    (t.data->>'mentions_7d')::int AS m7, t.data->>'first_seen' AS first_seen, m.is_tech
                             FROM gold.trend t LEFT JOIN gold.term_meta m ON m.term = t.key
                             WHERE t.kind='term' AND t.score > 0 AND coalesce(m.is_tech, true)
                             ORDER BY t.score DESC LIMIT 140''').fetchall()
        kept = []
        for w in words:    # drop a phrase when a longer, similar-sized phrase containing it is already on the board
            if any(f' {w["key"]} ' in f' {k["key"]} ' and k['m7'] >= 0.6 * w['m7'] for k in kept):
                continue
            kept.append(w)
        cats = {}
        for t in sorted(techs, key=lambda t: -(t['mentions_28d'] or 0)):
            if t['category'] and len(cats.setdefault(t['category'], [])) < 6:
                cats[t['category']].append({k: t[k] for k in ('key', 'status', 'mentions_28d', 'growth', 'weekly')})
        crossover = sorted([t for t in movers if t['press_28d']], key=lambda t: -t['press_28d'])[:10]
        briefs = {r['tech']: r['brief'] for r in c.execute('SELECT tech, brief FROM gold.tech_brief').fetchall()}
        totals = c.execute('''SELECT coalesce(sum(items) FILTER (WHERE day > current_date - 7), 0) AS items7,
                                     coalesce(sum(press) FILTER (WHERE day > current_date - 7), 0) AS press7,
                                     count(*) AS days FROM ops.term_day_run''').fetchone()
        updated = max((t['computed_at'] for t in techs), default=None)
        for t in movers[:12]:
            b = briefs.get(t['key'])
            t['headline'] = b['headline'] if b else None
        return {
            'issue': {'number': (datetime.now(timezone.utc).date() - LAUNCH).days + 1, 'updated': updated,
                      'days_observed': totals['days']},
            'figures': {'tracked': len(techs), 'new': len(new), 'surging': len(by(('surging',))),
                        'rising': len(by(('rising',))), 'cooling': len(cooling), 'items_7d': totals['items7'],
                        'press_7d': totals['press7']},
            'tide': movers[:12], 'new': new[:12], 'rising': movers[:40], 'cooling': cooling[:10],
            'words': kept[:90], 'categories': cats, 'crossover': crossover,
        }
    return _db(q)


_tech_cache = {}
TECH_TTL = 1800


def _warm_tech():
    """Pre-build the pages people are most likely to open: the current movers."""
    with connect() as c:
        keys = [r['key'] for r in c.execute('''SELECT key FROM gold.trend WHERE kind='tech'
                  ORDER BY (status IN ('new','surging','rising')) DESC, score DESC LIMIT 60''').fetchall()]
    for key in keys:
        _tech_cache[key] = (time.monotonic(), _tech(key))


@app.on_event('startup')
def _startup():
    _every(15, lambda: _live_cache.update(data=_live()))
    _every(TECH_TTL - 120, _warm_tech, initial=20)


@app.get('/api/tech/{key:path}')
def tech(key: str):
    hit = _tech_cache.get(key)
    if hit and time.monotonic() - hit[0] < TECH_TTL:
        return hit[1]
    data = _tech(key)
    _tech_cache[key] = (time.monotonic(), data)
    return data


def _tech(key):
    from .canon import aliases
    from .techbrief import pattern

    def q(c):
        row = c.execute("SELECT status, score, data, computed_at FROM gold.trend WHERE kind='tech' AND key=%s", (key,)).fetchone()
        if not row:
            raise HTTPException(404, 'Not tracked')
        meta = c.execute('SELECT category, description FROM gold.term_meta WHERE is_tech AND canonical=%s ORDER BY length(term) LIMIT 1',
                         (key,)).fetchone()
        names = sorted(set(aliases(c).get(key, []) + [key]), key=len)
        rx = pattern(names)
        since = datetime.now(timezone.utc) - timedelta(days=60)
        stories = c.execute('''SELECT id, title, points, num_comments, created_at, domain FROM silver.hn_item
                               WHERE kind='story' AND created_at >= %s AND title ~* %s ORDER BY points DESC NULLS LAST LIMIT 8''',
                            (since, rx)).fetchall()
        first = c.execute('''SELECT id, title, points, created_at FROM silver.hn_item WHERE kind='story' AND title ~* %s
                             ORDER BY created_at LIMIT 1''', (rx,)).fetchone()
        press = c.execute('''SELECT title, domain, url, tone, published_at FROM silver.gdelt_article
                             WHERE published_at >= %s AND title ~* %s ORDER BY published_at DESC LIMIT 8''', (since, rx)).fetchall()
        related = c.execute('''SELECT p.b AS key, p.items, p.lift, t.status FROM gold.tech_pair p
                               LEFT JOIN gold.trend t ON t.kind='tech' AND t.key = p.b
                               WHERE p.a = %s AND p.lift >= 2 ORDER BY p.items DESC LIMIT 10''', (key,)).fetchall()
        brief = c.execute('SELECT brief, evidence, created_at FROM gold.tech_brief WHERE tech=%s', (key,)).fetchone()
        return {'key': key, 'status': row['status'], 'score': row['score'], 'computed_at': row['computed_at'],
                'category': meta['category'] if meta else None, 'description': meta['description'] if meta else None,
                'aliases': names, 'trend': _slim(row['data'], weeks=26), 'stories': stories, 'first_story': first,
                'press': press, 'related': related, 'brief': brief}
    return _db(q)


@app.get('/api/words')
def words():
    return _db(lambda c: c.execute('''SELECT t.key, t.status, t.score, t.data->'weekly' AS weekly,
                                             (t.data->>'growth')::float AS growth, (t.data->>'mentions_7d')::int AS m7,
                                             (t.data->>'mentions_28d')::int AS m28, t.data->>'first_seen' AS first_seen,
                                             m.is_tech, m.canonical
                                      FROM gold.trend t LEFT JOIN gold.term_meta m ON m.term = t.key
                                      WHERE t.kind='term' AND t.status IN ('new','surging','rising')
                                      ORDER BY t.score DESC LIMIT 300''').fetchall())


@app.get('/api/lookup')
def lookup(q: str):
    q = q.strip().lower()[:80]
    if len(q) < 2:
        raise HTTPException(400, 'Query too short')

    def run(c):
        techs = c.execute('''SELECT DISTINCT m.canonical AS key, t.status, (t.data->>'mentions_28d')::int AS m28, m.category
                             FROM gold.term_meta m JOIN gold.trend t ON t.kind='tech' AND t.key = m.canonical
                             WHERE m.is_tech AND (lower(m.canonical) LIKE %s OR m.term LIKE %s)
                             ORDER BY m28 DESC NULLS LAST LIMIT 12''', (f'%{q}%', f'%{q}%')).fetchall()
        terms = c.execute('''SELECT key, status, (data->>'mentions_28d')::int AS m28, (data->>'growth')::float AS growth,
                                    data->'weekly' AS weekly
                             FROM gold.trend WHERE kind='term' AND key LIKE %s ORDER BY m28 DESC LIMIT 20''', (f'%{q}%',)).fetchall()
        return {'techs': techs, 'terms': terms}
    return _db(run)
