from datetime import date, datetime, timedelta, timezone

from earlyblip import terms, trends


def test_ngrams_stop_at_punctuation_and_keep_compound_parts():
    grams = terms.ngrams(terms.tokens('Kestrel – a tiny DuckDB-powered viewer, written in Rust'))
    assert 'kestrel' in grams and 'duckdb' in grams and 'written in rust' in grams
    assert not any('kestrel' in g and 'tiny' in g for g in grams)     # no n-gram across the dash
    assert 'viewer written' not in grams                                # nor across the comma


def test_shapes_find_software_like_tokens_and_skip_common_acronyms():
    found = terms.shapes('Tried llama.cpp, GPT-6 and DuckDB with C++ over MCP. IMO the CEO is wrong, TL;DR OK')
    assert {'llama.cpp', 'gpt-6', 'duckdb', 'c++', 'mcp'} <= found
    assert not {'imo', 'ceo', 'ok', 'tl'} & found


def test_show_hn_names_and_repositories():
    assert terms.show_name('Show HN: Kestrel – a log viewer') == 'kestrel'
    assert terms.show_name('Ask HN: what do you use?') is None
    assert terms.repos('see https://github.com/foo/bar-baz.git and github.com/orgs/x') == {'bar-baz'}


def _seed(conn, day, stories=(), comments=(), press=()):
    base = datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc)
    for i, (title, points, author) in enumerate(stories):
        conn.execute('''INSERT INTO silver.hn_item (id, kind, created_at, author, title, story_id, points)
                        VALUES (%s,'story',%s,%s,%s,%s,%s)''', (1000 + i, base, author, title, 1000 + i, points))
    for i, (body, story, author) in enumerate(comments):
        conn.execute('''INSERT INTO silver.hn_item (id, kind, created_at, author, body, story_id)
                        VALUES (%s,'comment',%s,%s,%s,%s)''', (2000 + i, base, author, body, story))
    for i, (title, tone) in enumerate(press):
        conn.execute('''INSERT INTO silver.gdelt_article (record_id, published_at, url, title, tone)
                        VALUES (%s,%s,%s,%s,%s)''', (f'g{i}', base, f'https://x/{i}', title, tone))


def test_count_day_counts_threads_authors_points_and_press(db):
    day = date(2026, 9, 20)
    with db() as conn:
        _seed(conn, day, stories=[('Show HN: Kestrel, a Zig log viewer', 150, 'ann'), ('Zig 1.0 is out', 40, 'bob')],
              comments=[('Kestrel is neat', 1000, 'cat'), ('kestrel crashed for me', 1000, 'ann'), ('nothing here', 1001, 'dan')],
              press=[('Kestrel raises seed round', 2.0), ('Weather today', 0.0)])
        conn.execute("INSERT INTO gold.term_vocab (term, origin, evidence) VALUES ('kestrel','show',1), ('zig','title',3)")
        terms.count_day(day, terms.load_vocabulary(conn), conn)
        rows = {r['term']: r for r in conn.execute('SELECT * FROM gold.term_day WHERE day=%s', (day,)).fetchall()}
    k = rows['kestrel']
    assert (k['stories'], k['comments'], k['threads'], k['authors']) == (1, 2, 1, 2)
    assert (k['points'], k['frontpage'], k['press'], k['press_tone']) == (150, 1, 1, 2.0)
    assert rows['zig']['stories'] == 2 and rows['zig']['frontpage'] == 1


T = {'first_day': date(2026, 3, 1), 'items7': 70000, 'items_prev7': 70000, 'items28': 280000, 'items_base': 1200000,
     'press28': 1000, 'press_base': 4000}
AS_OF = date(2026, 9, 20)


def _stats(**kw):
    s = {'m7': 0, 'm_prev7': 0, 'm28': 0, 'm_base': 0, 'threads7': 0, 'threads28': 0, 'authors7': 0, 'stories28': 0,
         'frontpage28': 0, 'points28': 0, 'press28': 0, 'press_base': 0, 'press_tone28': 0, 'first_day': date(2026, 3, 1),
         'press_first_day': None, 'press_first_any': None}
    s.update(kw)
    return s


def test_lifecycle_labels():
    new = trends.classify(_stats(m7=60, m28=60, threads7=30, first_day=AS_OF - timedelta(days=10)), T, AS_OF)
    surging = trends.classify(_stats(m7=90, m_prev7=10, m28=110, m_base=60, threads7=40), T, AS_OF)
    rising = trends.classify(_stats(m7=24, m_prev7=20, m28=70, m_base=150, threads7=15), T, AS_OF)
    steady = trends.classify(_stats(m7=200, m_prev7=210, m28=800, m_base=3400, threads7=120), T, AS_OF)
    assert [new[0], surging[0], rising[0], steady[0]] == ['new', 'surging', 'rising', 'steady']
    assert new[1] > rising[1] > steady[1]      # steady can keep a tiny score; only cooling and quiet are zeroed


def test_new_requires_observed_silence():
    # First mention on the first observed day: we cannot know it was silent before, so it is not "new".
    early = trends.classify(_stats(m7=60, m28=60, threads7=30, first_day=date(2026, 3, 5)),
                            {**T, 'first_day': date(2026, 3, 1)}, date(2026, 3, 20))
    assert early[0] != 'new'


def test_as_of_ignores_the_future(db):
    with db() as conn:
        for i in range(60):
            d = date(2026, 7, 1) + timedelta(days=i)
            conn.execute('INSERT INTO ops.term_day_run (day, items, press, terms, vocab_size) VALUES (%s, 10000, 100, 1, 1)', (d,))
            conn.execute("INSERT INTO gold.term_day (term, day, stories, comments) VALUES ('zig', %s, 1, 2)", (d,))
        spike = date(2026, 7, 1) + timedelta(days=55)
        conn.execute("UPDATE gold.term_day SET comments = 500 WHERE term='zig' AND day=%s", (spike,))
        before = trends.compute('term', as_of=date(2026, 8, 20), with_series=False, conn=conn)['zig']
        after = trends.compute('term', as_of=spike, with_series=False, conn=conn)['zig']
    assert before[2]['mentions_7d'] == 21 and before[0] != 'surging'
    assert after[2]['mentions_7d'] > 500
