"""Hacker News stories and comments by time window, via the Algolia search API."""
import html
import re
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

from . import config

API = 'https://hn.algolia.com/api/v1/search_by_date'
PAGE = 1000   # Algolia's maximum per query; a full page means the window must be split


class RateLimiter:
    def __init__(self, per_second):
        self.interval = 1 / per_second
        self.lock = threading.Lock()
        self.next = 0.0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            delay = self.next - now
            self.next = max(now, self.next) + self.interval
        if delay > 0:
            time.sleep(delay)


# Algolia allows 10k requests/hour per IP (2.8/s); all lanes share this limiter and stay under it.
LIMIT = RateLimiter(2.2)


def _get(client, params):
    for attempt in range(4):
        LIMIT.wait()
        try:
            response = client.get(API, params=params)
        except httpx.TransportError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt * 3)
            continue
        if response.status_code == 429 or response.status_code >= 500:
            if attempt == 3:
                response.raise_for_status()
            time.sleep(2 ** attempt * 10)
            continue
        response.raise_for_status()
        return response.json()


def fetch_window(client, start, end):
    """All stories and comments created in [start, end). Splits the window until no page is full."""
    a, b = int(start.timestamp()), int(end.timestamp())
    hits = []

    def collect(lo, hi):
        data = _get(client, {'tags': '(story,comment)', 'hitsPerPage': PAGE,
                             'numericFilters': f'created_at_i>={lo},created_at_i<{hi}'})
        if len(data['hits']) >= PAGE and hi - lo > 1:
            mid = (lo + hi) // 2
            collect(lo, mid)
            collect(mid, hi)
        else:
            if len(data['hits']) >= PAGE:
                raise RuntimeError(f'more than {PAGE} items in one second at {lo}')
            hits.extend(data['hits'])

    collect(a, b)
    return list({h['objectID']: h for h in hits}.values())


def client():
    return httpx.Client(timeout=30, headers={'User-Agent': config.USER_AGENT})


_TAG = re.compile(r'<[^>]+>')


def clean_html(value):
    if not value:
        return ''
    text = re.sub(r'<p>', '\n\n', value, flags=re.I)
    text = re.sub(r'<br\s*/?>', '\n', text, flags=re.I)
    text = re.sub(r'<a\s+[^>]*href="([^"]*)"[^>]*>(.*?)</a>',
                  lambda m: m.group(2) if m.group(2).strip() else m.group(1), text, flags=re.I | re.S)
    text = html.unescape(_TAG.sub('', text))
    return re.sub(r'\n{3,}', '\n\n', text).strip()


def to_row(hit):
    tags = hit.get('_tags') or []
    kind = 'story' if 'story' in tags else 'comment' if 'comment' in tags else None
    if kind is None or not hit.get('created_at_i'):
        return None
    url = hit.get('url') or None
    body = clean_html(hit.get('comment_text') if kind == 'comment' else hit.get('story_text'))
    title = (hit.get('title') or '').strip() if kind == 'story' else ''
    return {
        'id': int(hit['objectID']), 'kind': kind,
        'created_at': datetime.fromtimestamp(hit['created_at_i'], timezone.utc),
        'author': hit.get('author'), 'title': title or None,
        'url': url, 'domain': urlsplit(url).hostname if url else None, 'body': body or None,
        'story_id': hit.get('story_id') or (int(hit['objectID']) if kind == 'story' else None),
        'parent_id': hit.get('parent_id'), 'points': hit.get('points') if kind == 'story' else None,
        'num_comments': hit.get('num_comments') if kind == 'story' else None,
    }


UPSERT = '''
INSERT INTO silver.hn_item (id, kind, created_at, author, title, url, domain, body, story_id, parent_id, points, num_comments)
VALUES (%(id)s, %(kind)s, %(created_at)s, %(author)s, %(title)s, %(url)s, %(domain)s, %(body)s, %(story_id)s,
        %(parent_id)s, %(points)s, %(num_comments)s)
ON CONFLICT (id) DO UPDATE SET author=EXCLUDED.author, title=EXCLUDED.title, url=EXCLUDED.url, domain=EXCLUDED.domain,
    body=EXCLUDED.body, points=EXCLUDED.points, num_comments=EXCLUDED.num_comments, updated_at=now()
WHERE (silver.hn_item.body, silver.hn_item.title, silver.hn_item.points, silver.hn_item.num_comments)
      IS DISTINCT FROM (EXCLUDED.body, EXCLUDED.title, EXCLUDED.points, EXCLUDED.num_comments)
'''


def load(conn, records):
    rows = [r for r in map(to_row, records) if r]
    with conn.cursor() as cur:
        cur.executemany(UPSERT, rows)
    return len(records), len(rows)
