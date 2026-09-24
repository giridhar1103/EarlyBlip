"""Long-running ingest worker: plan partitions, fetch to bronze, load silver, delete bronze.

One lane per source. The same loop serves backfill and live data because the ledger claims the
newest due window first; once history is loaded, only new windows remain.
"""
import signal
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from . import bronze, config, gdelt, hn, ledger
from .db import connect
from .status import beat

STOP = threading.Event()


def _log(*parts):
    print(datetime.now(timezone.utc).strftime('%H:%M:%S'), *parts, flush=True)


def fetch(part, clients):
    """Write the window's raw payload to bronze. Reuses an intact file from an earlier failed attempt."""
    if part['bronze_path'] and not part['bronze_deleted_at'] and bronze.is_valid(part['bronze_path']):
        return Path(part['bronze_path']), Path(part['bronze_path']).stat().st_size
    path = bronze.path_for(part['source'], part['window_start'])
    if part['source'] == 'hn':
        hits = hn.fetch_window(clients['hn'], part['window_start'], part['window_end'])
        size = bronze.write_jsonl(path, hits)
    else:
        size = bronze.write_bytes(path, gdelt.download(clients['gdelt'], part['window_start']))
    return path, size


def process(part, clients):
    started = time.monotonic()
    try:
        path, size = fetch(part, clients)
        part = {**part, 'bronze_bytes': size}
        with connect() as conn:
            ledger.record_bronze(conn, part, path, size)
        with connect() as conn:   # one transaction: silver rows and the ledger move together
            if part['source'] == 'hn':
                fetched, kept = hn.load(conn, bronze.read_jsonl(path))
            else:
                fetched, kept = gdelt.load(conn, path)
            ledger.succeed(conn, part, fetched, kept, time.monotonic() - started)
        remove_bronze(part['source'], part['window_start'], path)
        return 'done', kept
    except gdelt.NotPublished:
        with connect() as conn:
            return ledger.not_ready(conn, part, time.monotonic() - started), 0
    except Exception as exc:
        error = f'{type(exc).__name__}: {exc}'
        _log(part['source'], part['window_start'].isoformat(), 'failed', error[:200])
        with connect() as conn:
            return ledger.fail(conn, part, error + '\n' + traceback.format_exc(limit=3)[-300:],
                               time.monotonic() - started), 0


def remove_bronze(source, window_start, path):
    """Delete the raw file only after silver committed, then account for it."""
    size = bronze.delete(path)
    with connect() as conn:
        conn.execute('UPDATE ops.partition SET bronze_deleted_at=now() WHERE source=%s AND window_start=%s',
                     (source, window_start))
        conn.execute('''INSERT INTO ops.bronze_ledger (source, files_deleted, bytes_deleted) VALUES (%s, 1, %s)
                        ON CONFLICT (source) DO UPDATE SET files_deleted=ops.bronze_ledger.files_deleted + 1,
                        bytes_deleted=ops.bronze_ledger.bytes_deleted + EXCLUDED.bytes_deleted''', (source, size))


def sweep():
    """Recover from a crash between the silver commit and the delete; drop stale partial downloads."""
    with connect() as conn:
        rows = conn.execute('''SELECT source, window_start, bronze_path FROM ops.partition
                               WHERE status IN ('done','missing') AND bronze_path IS NOT NULL
                               AND bronze_deleted_at IS NULL''').fetchall()
    for row in rows:
        remove_bronze(row['source'], row['window_start'], row['bronze_path'])
    if config.BRONZE_DIR.exists():
        cutoff = time.time() - 3600
        for part in config.BRONZE_DIR.rglob('*.part'):
            if part.stat().st_mtime < cutoff:
                part.unlink(missing_ok=True)
        for day in config.BRONZE_DIR.glob('*/*'):
            if day.is_dir() and day.stat().st_mtime < cutoff and not any(day.iterdir()):
                day.rmdir()
    return len(rows)


def lane(source, idle=30):
    clients = {'hn': hn.client(), 'gdelt': gdelt.client()}
    done = 0
    while not STOP.is_set():
        with connect() as conn:
            part = ledger.claim(conn, source)
        if not part:
            STOP.wait(idle)
            continue
        status, kept = process(part, clients)
        done += 1
        if done % 50 == 0 or part['window_end'] > datetime.now(timezone.utc) - config.WINDOW[source] * 3:
            _log(source, part['window_start'].isoformat(), status, kept, f'({done} this run)')


def run(hn_lanes=2, gdelt_lanes=4):
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    signal.signal(signal.SIGINT, lambda *_: STOP.set())
    config.BRONZE_DIR.mkdir(parents=True, exist_ok=True)
    _log('swept', sweep(), 'committed bronze files')
    threads = [threading.Thread(target=lane, args=('hn',), name=f'hn{i}', daemon=True) for i in range(hn_lanes)]
    threads += [threading.Thread(target=lane, args=('gdelt',), name=f'gdelt{i}', daemon=True) for i in range(gdelt_lanes)]
    with connect() as conn:
        _log('planned', ledger.plan(conn))
    last_plan = started = time.monotonic()
    for t in threads:
        t.start()
    while not STOP.is_set():
        if time.monotonic() - last_plan > 60:
            if int(time.monotonic() - started) % 3600 < 60:
                sweep()
            with connect() as conn:
                created = ledger.plan(conn)
            if any(created.values()):
                _log('planned', created)
            files, held = bronze.held_bytes()
            beat('ingest', lanes=len(threads), planned=created, raw={'files': files, 'bytes': held})
            last_plan = time.monotonic()
        STOP.wait(5)
    for t in threads:
        t.join(timeout=180)
    _log('ingest stopped')
