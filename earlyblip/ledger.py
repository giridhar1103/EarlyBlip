"""Partition ledger: which source windows exist, which are loaded, which need a retry.

Every HN hour and every GDELT 15-minute file is one partition. Planning is idempotent, so the
same call both backfills history and extends the ledger as time passes.
"""
import random
from datetime import datetime, timedelta, timezone

from . import config


def floor(ts, step):
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    return epoch + ((ts - epoch) // step) * step


def plan(conn, now=None):
    """Create every missing partition from the backfill horizon up to the newest ready window."""
    now = now or datetime.now(timezone.utc)
    created = {}
    for source, step in config.WINDOW.items():
        start = floor(now - config.BACKFILL, step)
        last = floor(now - config.READY_AFTER[source], step) - step
        if last < start:
            continue
        row = conn.execute('''
            WITH ins AS (
              INSERT INTO ops.partition (source, window_start, window_end)
              SELECT %(s)s, t, t + %(step)s FROM generate_series(%(a)s::timestamptz, %(b)s::timestamptz, %(step)s) t
              ON CONFLICT DO NOTHING RETURNING 1)
            SELECT count(*) AS n FROM ins''', {'s': source, 'a': start, 'b': last, 'step': step}).fetchone()
        created[source] = row['n']
    # Settled re-fetch for recent HN windows whose scores were still moving at first load.
    settled = conn.execute('''
        UPDATE ops.partition SET status='pending', pass=1, attempts=0, settle_at=NULL, next_attempt_at=now()
        WHERE status='done' AND settle_at IS NOT NULL AND settle_at <= now() RETURNING 1''').rowcount
    created['settle'] = settled
    return created


def claim(conn, source):
    """Lease the newest due partition. Newest first: live data lands before older backfill."""
    return conn.execute('''
        UPDATE ops.partition p SET status='running', lease_until=now() + %(lease)s, started_at=now()
        FROM (SELECT source, window_start FROM ops.partition
              WHERE source=%(s)s AND ((status IN ('pending','failed') AND next_attempt_at <= now())
                                      OR (status='running' AND lease_until < now()))
              -- live windows first, then settle/reprocess passes, then older backfill
              ORDER BY (window_end > now() - interval '6 hours') DESC, pass DESC, window_start DESC
              LIMIT 1 FOR UPDATE SKIP LOCKED) due
        WHERE p.source=due.source AND p.window_start=due.window_start
        RETURNING p.*''', {'s': source, 'lease': config.LEASE}).fetchone()


def record_bronze(conn, part, path, size):
    conn.execute('''UPDATE ops.partition SET bronze_path=%s, bronze_bytes=%s, bronze_deleted_at=NULL
                    WHERE source=%s AND window_start=%s''',
                 (str(path), size, part['source'], part['window_start']))


def succeed(conn, part, fetched, kept, seconds, now=None):
    """Called inside the same transaction that writes silver rows."""
    now = now or datetime.now(timezone.utc)
    settle = None
    if part['source'] == 'hn' and part['pass'] == 0 and part['window_end'] > now - config.SETTLE_AFTER:
        settle = part['window_end'] + config.SETTLE_AFTER
    conn.execute('''
        UPDATE ops.partition SET status='done', rows_fetched=%s, rows_kept=%s, finished_at=now(), lease_until=NULL,
               last_error=NULL, settle_at=%s WHERE source=%s AND window_start=%s''',
                 (fetched, kept, settle, part['source'], part['window_start']))
    _attempt(conn, part, 'done', seconds, fetched, kept)


def fail(conn, part, error, seconds):
    attempts = part['attempts'] + 1
    if attempts >= config.MAX_ATTEMPTS:
        status, delay = 'dead', timedelta(0)
    else:
        status = 'failed'
        delay = min(timedelta(minutes=2) * 2 ** attempts, timedelta(hours=6)) * random.uniform(0.8, 1.2)
    conn.execute('''
        UPDATE ops.partition SET status=%s, attempts=%s, next_attempt_at=now() + %s, lease_until=NULL,
               last_error=%s, finished_at=now() WHERE source=%s AND window_start=%s''',
                 (status, attempts, delay, error[:500], part['source'], part['window_start']))
    _attempt(conn, part, status, seconds, error=error[:500])
    return status


def not_ready(conn, part, seconds, now=None):
    """Upstream has not published this window. Wait without spending an attempt, until it is overdue."""
    now = now or datetime.now(timezone.utc)
    if now - part['window_end'] > config.MISSING_AFTER:
        status = 'missing'
    else:
        status = 'pending'
    conn.execute('''
        UPDATE ops.partition SET status=%s, next_attempt_at=now() + interval '10 minutes', lease_until=NULL,
               finished_at=now() WHERE source=%s AND window_start=%s''', (status, part['source'], part['window_start']))
    _attempt(conn, part, status, seconds, error='upstream has not published this window')
    return status


def _attempt(conn, part, outcome, seconds, fetched=None, kept=None, error=None):
    conn.execute('''INSERT INTO ops.partition_attempt (source, window_start, pass, outcome, seconds, rows_fetched,
                    rows_kept, bronze_bytes, error) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                 (part['source'], part['window_start'], part['pass'], outcome, round(seconds, 2), fetched, kept,
                  part.get('bronze_bytes'), error))


def reprocess(conn, source, pass_no=2):
    """Queue every loaded window of a source for another pass (e.g. after widening a silver filter)."""
    return conn.execute('''UPDATE ops.partition SET status='pending', pass=%s, attempts=0, next_attempt_at=now()
                           WHERE source=%s AND status='done' ''', (pass_no, source)).rowcount


def requeue_dead(conn, source=None):
    return conn.execute('''UPDATE ops.partition SET status='pending', attempts=0, next_attempt_at=now()
                           WHERE status='dead' AND (%s::text IS NULL OR source=%s)''', (source, source)).rowcount
