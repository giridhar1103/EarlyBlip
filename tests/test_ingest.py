import io
import re
import zipfile
from datetime import datetime, timedelta, timezone


from earlyblip import bronze, config, gdelt, hn, ingest, ledger

NOW = datetime(2026, 9, 24, 12, 7, tzinfo=timezone.utc)


def test_plan_is_idempotent_and_stops_at_ready_window(db, monkeypatch):
    monkeypatch.setattr(config, 'BACKFILL', timedelta(hours=3))
    with db() as conn:
        first = ledger.plan(conn, NOW)
        again = ledger.plan(conn, NOW)
        newest = conn.execute("SELECT max(window_end) AS e FROM ops.partition WHERE source='hn'").fetchone()['e']
    assert first['hn'] == 2 and first['gdelt'] == 11   # 09:00 and 10:00; 11:00-12:00 is not ready at 12:07
    assert again['hn'] == 0 and again['gdelt'] == 0
    assert newest <= NOW - config.READY_AFTER['hn']


def _part(conn, source='hn', start=datetime(2026, 9, 24, 10, tzinfo=timezone.utc)):
    conn.execute('INSERT INTO ops.partition (source, window_start, window_end) VALUES (%s,%s,%s)',
                 (source, start, start + config.WINDOW[source]))
    return ledger.claim(conn, source)


def test_claim_newest_first_and_lease(db):
    with db() as conn:
        for h in (8, 9, 10):
            start = datetime(2026, 9, 24, h, tzinfo=timezone.utc)
            conn.execute('INSERT INTO ops.partition (source, window_start, window_end) VALUES (%s,%s,%s)',
                         ('hn', start, start + timedelta(hours=1)))
        first = ledger.claim(conn, 'hn')
        second = ledger.claim(conn, 'hn')
    assert first['window_start'].hour == 10 and second['window_start'].hour == 9
    assert first['status'] == 'running' and first['lease_until'] is not None


def test_failure_backs_off_then_dies(db, monkeypatch):
    monkeypatch.setattr(config, 'MAX_ATTEMPTS', 3)
    with db() as conn:
        part = _part(conn)
        statuses = []
        for _ in range(3):
            statuses.append(ledger.fail(conn, part, 'boom', 1.0))
            part = conn.execute('SELECT * FROM ops.partition').fetchone()
        attempts = conn.execute('SELECT count(*) AS n FROM ops.partition_attempt').fetchone()['n']
    assert statuses == ['failed', 'failed', 'dead']
    assert attempts == 3


def test_unpublished_gdelt_waits_then_is_missing(db):
    with db() as conn:
        part = _part(conn, 'gdelt')
        assert ledger.not_ready(conn, part, 0.1, now=part['window_end'] + timedelta(minutes=30)) == 'pending'
        assert ledger.not_ready(conn, part, 0.1, now=part['window_end'] + timedelta(hours=7)) == 'missing'
        assert conn.execute('SELECT attempts FROM ops.partition').fetchone()['attempts'] == 0


def test_recent_hn_window_gets_one_settled_refetch(db):
    with db() as conn:
        part = _part(conn)
        ledger.succeed(conn, part, 5, 5, 1.0, now=part['window_end'] + timedelta(hours=1))
        settle = conn.execute('SELECT settle_at FROM ops.partition').fetchone()['settle_at']
        assert settle == part['window_end'] + config.SETTLE_AFTER
        conn.execute("UPDATE ops.partition SET settle_at = now() - interval '1 minute'")
        assert ledger.plan(conn, NOW)['settle'] == 1
        again = ledger.claim(conn, 'hn')
        assert again['pass'] == 1
        ledger.succeed(conn, again, 5, 5, 1.0, now=again['window_end'] + timedelta(hours=60))
        assert conn.execute('SELECT settle_at FROM ops.partition').fetchone()['settle_at'] is None


def test_window_splits_when_a_page_is_full(monkeypatch):
    calls = []

    def fake_get(client, params):
        lo, hi = map(int, re.findall(r'\d+', params['numericFilters']))
        calls.append((lo, hi))
        n = min(hi - lo, 1500)   # 1 item per second, capped like a big hour
        items = [{'objectID': str(lo + i)} for i in range(min(n, hn.PAGE))]
        return {'hits': items}

    monkeypatch.setattr(hn, '_get', fake_get)
    start = datetime(2026, 9, 24, 10, tzinfo=timezone.utc)
    hits = hn.fetch_window(None, start, start + timedelta(hours=1))
    assert len(hits) == 3600 and len(calls) > 1


def test_hn_rows_clean_html_and_keep_thread_ids():
    comment = {'objectID': '2', '_tags': ['comment'], 'created_at_i': 1790000000, 'author': 'a',
               'comment_text': '<p>Tried <a href="https://x.dev">Claude Code</a> &amp; it&#x27;s fine<p>ok',
               'story_id': 1, 'parent_id': 1}
    row = hn.to_row(comment)
    assert row['body'] == "Tried Claude Code & it's fine\n\nok"
    assert row['kind'] == 'comment' and row['title'] is None and row['story_id'] == 1
    story = hn.to_row({'objectID': '1', '_tags': ['story'], 'created_at_i': 1790000000, 'title': ' Show HN: x ',
                       'url': 'https://www.example.com/a', 'points': 10, 'num_comments': 2})
    assert story['title'] == 'Show HN: x' and story['domain'] == 'www.example.com' and story['story_id'] == 1


def _gkg_zip(path, rows):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as archive:
        archive.writestr('x.gkg.csv', '\n'.join('\t'.join(r) for r in rows) + '\n')
    path.write_bytes(buf.getvalue())


def _gkg_row(rid, title, url, collection='1'):
    f = [''] * 27
    f[0], f[1], f[2], f[3], f[4] = rid, '20260924100000', collection, 'example.com', url
    f[7] = 'TECH_AUTOMATION;TAX_FNCACT_CEO;TECH_AUTOMATION'
    f[13] = 'openai;github'
    f[15] = '-2.5,1.0,3.5,4.5,20,0,812'
    f[26] = f'<PAGE_TITLE>{title}</PAGE_TITLE>'
    return f


def test_gkg_parse_prefilters_titles_and_reads_tone(tmp_path):
    path = tmp_path / 'g.zip'
    _gkg_zip(path, [_gkg_row('1', 'OpenAI ships a coding agent', 'https://a/1'),
                    _gkg_row('2', 'Local council approves new park', 'https://a/2'),
                    _gkg_row('3', 'Developers weigh AI &amp; jobs', 'https://a/3', collection='2')])
    total, rows = gdelt.parse(path)
    assert total == 3 and [r['record_id'] for r in rows] == ['1']
    row = rows[0]
    assert row['tone'] == -2.5 and row['word_count'] == 812
    assert row['themes'] == ['TECH_AUTOMATION'] and row['organizations'] == ['openai', 'github']


def test_bronze_deleted_after_commit_and_reused_after_failed_load(db, monkeypatch):
    hits = [{'objectID': '7', '_tags': ['story'], 'created_at_i': 1790000000, 'title': 'LLM agents in CI'}]
    fetches = []
    monkeypatch.setattr(hn, 'fetch_window', lambda c, a, b: fetches.append(1) or hits)
    real_load = hn.load
    monkeypatch.setattr(hn, 'load', lambda conn, recs: (_ for _ in ()).throw(RuntimeError('db down')))
    with db() as conn:
        part = _part(conn)
    status, _ = ingest.process(part, {'hn': None, 'gdelt': None})
    with db() as conn:
        row = conn.execute('SELECT * FROM ops.partition').fetchone()
    assert status == 'failed' and bronze.is_valid(row['bronze_path'])   # raw kept for the retry

    monkeypatch.setattr(hn, 'load', real_load)
    with db() as conn:
        conn.execute("UPDATE ops.partition SET next_attempt_at=now()")
        part = ledger.claim(conn, 'hn')
    status, kept = ingest.process(part, {'hn': None, 'gdelt': None})
    with db() as conn:
        row = conn.execute('SELECT * FROM ops.partition').fetchone()
        item = conn.execute('SELECT * FROM silver.hn_item').fetchone()
        ledger_row = conn.execute('SELECT * FROM ops.bronze_ledger').fetchone()
    assert status == 'done' and kept == 1 and len(fetches) == 1   # second attempt reused the file
    assert row['bronze_deleted_at'] is not None and not bronze.is_valid(row['bronze_path'])
    assert item['title'] == 'LLM agents in CI' and ledger_row['files_deleted'] == 1


def test_sweep_deletes_bronze_left_after_a_crash(db):
    with db() as conn:
        part = _part(conn)
        path = bronze.path_for('hn', part['window_start'])
        size = bronze.write_jsonl(path, [{'a': 1}])
        ledger.record_bronze(conn, part, path, size)
        ledger.succeed(conn, part, 1, 1, 0.1)
    assert ingest.sweep() == 1 and not path.exists()
