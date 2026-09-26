-- Open-ended technology terms: vocabulary, daily counts, canonical metadata, computed trends.
BEGIN;

-- Terms worth counting. Grown from recurring title n-grams, Show HN names, GitHub repos and
-- technology-shaped tokens in comments.
CREATE TABLE IF NOT EXISTS gold.term_vocab (
    term text PRIMARY KEY,
    origin text NOT NULL,                   -- title | show | repo | shape
    evidence integer NOT NULL,              -- occurrences that qualified it
    added_at timestamptz NOT NULL DEFAULT now()
);

-- One row per term per UTC day with any activity.
CREATE TABLE IF NOT EXISTS gold.term_day (
    term text NOT NULL,
    day date NOT NULL,
    stories integer NOT NULL DEFAULT 0,     -- HN stories whose title or text mentions it
    comments integer NOT NULL DEFAULT 0,
    threads integer NOT NULL DEFAULT 0,     -- distinct HN threads with any mention
    authors integer NOT NULL DEFAULT 0,     -- distinct HN authors
    points integer NOT NULL DEFAULT 0,      -- points of mentioning stories
    frontpage integer NOT NULL DEFAULT 0,   -- mentioning stories with 100+ points
    press integer NOT NULL DEFAULT 0,       -- GDELT headlines
    press_tone real NOT NULL DEFAULT 0,     -- sum of GDELT tone over those headlines
    PRIMARY KEY (term, day)
);
CREATE INDEX IF NOT EXISTS term_day_day ON gold.term_day (day);

-- Which days are counted, with the vocabulary size used, so partial recomputes are visible.
CREATE TABLE IF NOT EXISTS ops.term_day_run (
    day date PRIMARY KEY,
    computed_at timestamptz NOT NULL DEFAULT now(),
    items integer NOT NULL,
    press integer NOT NULL,
    terms integer NOT NULL,
    vocab_size integer NOT NULL,
    seconds real
);

INSERT INTO ops.schema_version (version) VALUES (9) ON CONFLICT DO NOTHING;
COMMIT;
