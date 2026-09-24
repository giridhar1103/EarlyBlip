"""Pipeline health, shared by the CLI and the public pipeline page."""
from . import bronze
from .db import connect


def pipeline_status():
    with connect() as conn:
        partitions = conn.execute('''
            SELECT source, status, count(*) AS n, min(window_start) AS oldest, max(window_start) AS newest
            FROM ops.partition GROUP BY 1, 2 ORDER BY 1, 2''').fetchall()
        freshness = conn.execute('''
            SELECT source, max(window_end) AS loaded_through,
                   count(*) FILTER (WHERE status='done') AS done, count(*) AS total
            FROM ops.partition GROUP BY 1''').fetchall()
        recent = conn.execute('''
            SELECT outcome, count(*) AS n FROM ops.partition_attempt
            WHERE at > now() - interval '24 hours' GROUP BY 1''').fetchall()
        deleted = conn.execute('SELECT * FROM ops.bronze_ledger ORDER BY source').fetchall()
        silver = conn.execute('''
            SELECT (SELECT count(*) FROM silver.hn_item) AS hn_items,
                   (SELECT count(*) FROM silver.gdelt_article) AS gdelt_articles,
                   (SELECT count(*) FROM silver.doc) AS docs,
                   pg_database_size(current_database()) AS database_bytes''').fetchone()
    files, held = bronze.held_bytes()
    return {'partitions': partitions, 'freshness': freshness, 'attempts_24h': recent,
            'bronze': {'files_held': files, 'bytes_held': held, 'deleted': deleted}, 'silver': silver}


def beat(worker, **detail):
    """Record that a worker loop is alive and what it last did. Never raises."""
    import json
    try:
        with connect() as conn:
            conn.execute('''INSERT INTO ops.heartbeat (worker, at, detail) VALUES (%s, now(), %s)
                            ON CONFLICT (worker) DO UPDATE SET at=now(), detail=EXCLUDED.detail''',
                         (worker, json.dumps(detail, default=str)))
    except Exception:
        pass
