-- Canonical technologies (from LLM canonicalization) and computed trends for terms and technologies.
BEGIN;

CREATE TABLE IF NOT EXISTS gold.term_meta (
    term text PRIMARY KEY,
    is_tech boolean NOT NULL,
    canonical text,                     -- display name shared by aliases, e.g. 'llama.cpp'
    category text,
    description text,
    decided_by text NOT NULL,           -- llm | rule
    decided_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS term_meta_canonical ON gold.term_meta (canonical) WHERE is_tech;

-- Trend snapshot per raw term (words board) and per canonical technology.
CREATE TABLE IF NOT EXISTS gold.trend (
    kind text NOT NULL CHECK (kind IN ('term', 'tech')),
    key text NOT NULL,
    status text NOT NULL,               -- new | surging | rising | cooling | steady | quiet
    score real NOT NULL,                -- emerging score used for ranking
    data jsonb NOT NULL,
    computed_at timestamptz NOT NULL,
    PRIMARY KEY (kind, key)
);
CREATE INDEX IF NOT EXISTS trend_rank ON gold.trend (kind, score DESC);

-- Co-mentions between technologies in the same HN item, last 90 days.
CREATE TABLE IF NOT EXISTS gold.tech_pair (
    a text NOT NULL,
    b text NOT NULL,
    items integer NOT NULL,
    lift real NOT NULL,
    PRIMARY KEY (a, b)
);

-- Grounded explanations of why a technology is moving.
CREATE TABLE IF NOT EXISTS gold.tech_brief (
    tech text PRIMARY KEY,
    status text NOT NULL,
    brief jsonb NOT NULL,
    evidence jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

GRANT SELECT ON gold.term_meta, gold.trend, gold.tech_pair, gold.tech_brief TO root, "earlyblip-web";
GRANT INSERT, UPDATE, DELETE ON gold.term_meta, gold.tech_brief TO root;
INSERT INTO ops.schema_version (version) VALUES (10) ON CONFLICT DO NOTHING;
COMMIT;
-- The operator refreshes trends as part of canonicalization.
GRANT INSERT, UPDATE, DELETE ON gold.trend, gold.tech_pair TO root;
