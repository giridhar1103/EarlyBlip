"""Open-ended term discovery and daily term counts over every Hacker News item and tech press headline.

Pass 1 (vocabulary): recurring story-title n-grams, Show HN product names, GitHub repository names and
technology-shaped tokens in comments (CamelCase, digits, dots, c++/c#, acronyms). Pass 2 (counts): for
each UTC day, every vocabulary term's stories, comments, threads, authors, points, front-page stories and
press headlines. Whether a term is a technology is decided later (canonicalization); counting is cheap and
statistics are what make a term interesting.
"""
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from .db import connect

URL = re.compile(r'https?://\S+')
GITHUB = re.compile(r'github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)')
SHOW = re.compile(r'^(?:Show|Launch) HN:\s*([^–—:,(|-]{2,40}?)\s*(?:[–—:,(|-]|$)')
TOKEN = re.compile(r"[a-z0-9][a-z0-9+#._'-]*[a-z0-9+#]|[a-z0-9]")
SHAPE = re.compile(r'(?<![\w.])(?:[A-Z][a-z]+[A-Z]{2,}[a-z0-9]*|[A-Za-z]+[A-Z][a-z0-9]+[A-Za-z0-9]*|[a-z]+[A-Z][A-Za-z0-9]*|[A-Za-z]+[0-9][A-Za-z0-9]*'
                   r'|[A-Za-z]+-[0-9][A-Za-z0-9.]*|[A-Za-z0-9]+\.(?:js|cpp|rs|py|go|ts|ai|sh|dev|new)|[A-Za-z]\+\+|[A-Za-z]#'
                   r'|[A-Z]{2,6})(?![\w])')

STOP = set('''a about above after again against all also am an and any are as at be because been before being below
between both but by can could did do does doing down during each few for from further had has have having he her here
hers him his how i if in into is it its itself just let me more most my no nor not now of off on once only or other our
out over own same she should so some such than that the their them then there these they this those through to too
under until up very was we were what when where which while who whom why will with would you your yours
im ive dont doesnt didnt isnt cant wont thats theres youre theyre weve id youd ill yeah yes ok okay like really think
thing things get got getting go going make made much many even still way well something anything nothing everything
someone people one two three first new use used using lot lots bit kind sort maybe probably actually pretty quite want
need know see say said time year years day days week weeks month months good better best bad work works working look
looks looking seems seem mean means point case fact part though since without within show ask hn tell launch via vs
pdf video 2025 2026 2024 part article post blog today now how-to why what here there your our my via just'''.split())
ACRONYM_STOP = set('''I A OK TL DR TLDR IMO IMHO AFAIK FWIW IIRC YMMV US USA UK EU CEO CTO CFO VP HR PR QA FAQ AM PM
IT AND THE OR NOT TO OF IN ON BY FOR NO YES LOL OP HN PS EDIT BTW TBH IE EG ETC NB WTF OMG ASAP DIY PC TV UN FYI
GDP NYC LA SF DC USD EUR GBP UTC PST EST CET CEST NASA FBI CIA NSA DOJ FTC SEC FDA IRS NHS BBC CNN NYT WSJ'''.split())
TITLE_MIN = 3            # a title n-gram joins the vocabulary after this many stories
SHAPE_MIN = 8            # a technology-shaped token joins after this many mentions anywhere
SHOW_MIN = 1
REPO_MIN = 2
FRONTPAGE = 100


SEGMENT = re.compile(r'[,;:!?()\[\]{}"|–—…/]+|\.(?=\s|$)|\s-\s')


def tokens(text):
    """Tokens of the whole text (segment boundaries are marked with None)."""
    out = []
    for segment in SEGMENT.split(URL.sub(' , ', text.lower())):
        seg = [t.strip("'.-") for t in TOKEN.findall(segment)]
        seg = [t for t in seg if t]
        if seg:
            if out:
                out.append(None)
            out.extend(seg)
    return out


def ngrams(toks, max_n=3):
    out = set()
    run = []
    for t in toks + [None]:
        if t is not None:
            run.append(t)
            continue
        for n in range(1, max_n + 1):
            for i in range(len(run) - n + 1):
                g = run[i:i + n]
                if g[0] in STOP or g[-1] in STOP or g[0].isdigit() or g[-1].isdigit():
                    continue
                if n == 1 and len(g[0]) < 2:
                    continue
                out.add(' '.join(g))
        for tok in run:   # parts of hyphenated compounds: 'duckdb-powered' also counts 'duckdb'
            if '-' in tok:
                for part in tok.split('-'):
                    if len(part) >= 2 and part.isalpha() and part not in STOP:
                        out.add(part)
        run = []
    return out


def shapes(text):
    found = set()
    for m in SHAPE.finditer(URL.sub(' ', text)):
        tok = m.group(0)
        if tok.isupper() and tok in ACRONYM_STOP:
            continue
        found.add(tok.lower())
    return found


def repos(text):
    return {m.group(2).lower().removesuffix('.git') for m in GITHUB.finditer(text or '')
            if m.group(1).lower() not in ('orgs', 'topics', 'features', 'sponsors', 'about', 'blog')}


def show_name(title):
    m = SHOW.match(title or '')
    if not m:
        return None
    name = m.group(1).strip().lower()
    return name if 2 <= len(name) <= 40 and name not in STOP else None


def _stream(conn, sql, params=(), size=10000):
    with conn.cursor(name='terms_stream_' + str(abs(hash(sql)) % 10 ** 6)) as cur:
        cur.itersize = size
        cur.execute(sql, params)
        yield from cur


# ------------------------------------------------------------------ pass 1: vocabulary

def build_vocabulary(since=None, log=print):
    """Scan the whole window once and (re)build gold.term_vocab."""
    started = time.monotonic()
    title_counts, shape_counts, show_counts, repo_counts = Counter(), Counter(), Counter(), Counter()
    since = since or datetime.now(timezone.utc) - timedelta(days=200)
    with connect() as conn:
        n = 0
        for row in _stream(conn, '''SELECT kind, title, body, url FROM silver.hn_item WHERE created_at >= %s''', (since,)):
            n += 1
            if row['kind'] == 'story':
                title = row['title'] or ''
                title_counts.update(ngrams(tokens(re.sub(r'^(?:Show|Ask|Launch|Tell) HN:\s*', '', title))))
                shape_counts.update(shapes(title))
                if name := show_name(title):
                    show_counts[name] += 1
                repo_counts.update(repos(row['url']))
            text = row['body'] or ''
            if text:
                shape_counts.update(shapes(text))
                repo_counts.update(repos(text))
            if n % 500000 == 0:
                log(f'vocabulary scan: {n} items')
    vocab = {}
    for term, c in title_counts.items():
        if c >= TITLE_MIN:
            vocab[term] = ('title', c)
    for term, c in shape_counts.items():
        if c >= SHAPE_MIN and term not in vocab and not term.isdigit():
            vocab[term] = ('shape', c)
    for term, c in show_counts.items():
        if c >= SHOW_MIN and term not in vocab:
            vocab[term] = ('show', c)
    for term, c in repo_counts.items():
        if c >= REPO_MIN and term not in vocab and len(term) >= 2:
            vocab[term] = ('repo', c)
    with connect() as conn:
        conn.execute('CREATE TEMP TABLE v (term text, origin text, evidence int) ON COMMIT DROP')
        with conn.cursor().copy('COPY v (term, origin, evidence) FROM STDIN') as copy:
            for term, (origin, c) in vocab.items():
                copy.write_row((term, origin, c))
        conn.execute('''INSERT INTO gold.term_vocab (term, origin, evidence) SELECT term, origin, evidence FROM v
                        ON CONFLICT (term) DO UPDATE SET evidence = EXCLUDED.evidence''')
    log(f'vocabulary: {len(vocab)} terms from {n} items in {time.monotonic() - started:.0f}s')
    return len(vocab)


def load_vocabulary(conn):
    return {r['term'] for r in conn.execute('SELECT term FROM gold.term_vocab')}


# ------------------------------------------------------------------ pass 2: daily counts

def count_day(day, vocab, conn):
    """Recompute every term's counts for one UTC day."""
    started = time.monotonic()
    lo = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    hi = lo + timedelta(days=1)
    stats = defaultdict(lambda: {'stories': 0, 'comments': 0, 'threads': set(), 'authors': set(), 'points': 0,
                                 'frontpage': 0, 'press': 0, 'press_tone': 0.0})
    items = 0
    for row in conn.execute('SELECT id, kind, title, body, url, author, story_id, points FROM silver.hn_item '
                            'WHERE created_at >= %s AND created_at < %s', (lo, hi)):
        items += 1
        if row['kind'] == 'story':
            title = row['title'] or ''
            text = title + ' ' + (row['body'] or '')
            found = (ngrams(tokens(re.sub(r'^(?:Show|Ask|Launch|Tell) HN:\s*', '', text))) | shapes(text) | repos(row['url']) | repos(text))
            if name := show_name(title):
                found.add(name)
        else:
            text = row['body'] or ''
            found = ngrams(tokens(text)) | shapes(text) | repos(text)
        for term in found & vocab:
            s = stats[term]
            if row['kind'] == 'story':
                s['stories'] += 1
                s['points'] += row['points'] or 0
                s['frontpage'] += (row['points'] or 0) >= FRONTPAGE
            else:
                s['comments'] += 1
            s['threads'].add(row['story_id'] or row['id'])
            if row['author']:
                s['authors'].add(row['author'])
    press = 0
    for row in conn.execute('SELECT title, tone FROM silver.gdelt_article WHERE published_at >= %s AND published_at < %s', (lo, hi)):
        press += 1
        found = (ngrams(tokens(row['title'])) | shapes(row['title'])) & vocab
        for term in found:
            stats[term]['press'] += 1
            stats[term]['press_tone'] += row['tone'] or 0.0
    conn.execute('DELETE FROM gold.term_day WHERE day = %s', (day,))
    with conn.cursor().copy('COPY gold.term_day (term, day, stories, comments, threads, authors, points, frontpage, press, '
                            'press_tone) FROM STDIN') as copy:
        for term, s in stats.items():
            copy.write_row((term, day, s['stories'], s['comments'], len(s['threads']), len(s['authors']), s['points'],
                            s['frontpage'], s['press'], round(s['press_tone'], 3)))
    conn.execute('''INSERT INTO ops.term_day_run (day, items, press, terms, vocab_size, seconds) VALUES (%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (day) DO UPDATE SET computed_at=now(), items=EXCLUDED.items, press=EXCLUDED.press,
                    terms=EXCLUDED.terms, vocab_size=EXCLUDED.vocab_size, seconds=EXCLUDED.seconds''',
                 (day, items, press, len(stats), len(vocab), round(time.monotonic() - started, 1)))
    return items, len(stats)


def count_range(first, last, log=print):
    with connect() as conn:
        vocab = load_vocabulary(conn)
    day = first
    while day <= last:
        with connect() as conn:
            items, terms = count_day(day, vocab, conn)
        log(f'{day}: {items} items, {terms} terms')
        day += timedelta(days=1)


def backfill(days=183, log=print):
    build_vocabulary(log=log)
    today = datetime.now(timezone.utc).date()
    count_range(today - timedelta(days=days), today, log=log)


def refresh_recent(days=3, log=lambda *a: None):
    """Hourly: recount the last few days (HN settles, press arrives late)."""
    today = datetime.now(timezone.utc).date()
    count_range(today - timedelta(days=days - 1), today, log=log)
