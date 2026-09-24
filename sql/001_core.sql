-- EarlyBlip v2: developer vs press signal on AI in software engineering.
-- Layers: ops (ledger, queues) -> bronze files on disk (transient) -> silver (clean, durable)
-- -> gold (aggregates the product reads). Bronze never lives in the database.
BEGIN;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS ops;
CREATE SCHEMA IF NOT EXISTS silver;
CREATE SCHEMA IF NOT EXISTS gold;

CREATE TABLE IF NOT EXISTS ops.schema_version (
    version integer PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);

-- One row per source time window. The worker is a small state machine over this table:
-- pending -> running (leased) -> done | failed (retry with backoff) -> dead (after max attempts).
-- 'missing' means the upstream never published the window (GDELT has gaps).
CREATE TABLE IF NOT EXISTS ops.partition (
    source text NOT NULL CHECK (source IN ('hn', 'gdelt')),
    window_start timestamptz NOT NULL,
    window_end timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'running', 'done', 'failed', 'dead', 'missing')),
    pass smallint NOT NULL DEFAULT 0,          -- 0 = first load, 1 = settled re-fetch (HN points)
    attempts smallint NOT NULL DEFAULT 0,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    lease_until timestamptz,
    settle_at timestamptz,                     -- when a settled re-fetch becomes due
    rows_fetched integer,
    rows_kept integer,
    bronze_path text,
    bronze_bytes bigint,
    bronze_deleted_at timestamptz,
    last_error text,
    started_at timestamptz,
    finished_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (source, window_start),
    CHECK (window_end > window_start)
);
CREATE INDEX IF NOT EXISTS partition_due ON ops.partition (next_attempt_at)
    WHERE status IN ('pending', 'failed');
CREATE INDEX IF NOT EXISTS partition_settle ON ops.partition (settle_at)
    WHERE status = 'done' AND settle_at IS NOT NULL;

-- Append-only log of every attempt, so retries and failures stay inspectable.
CREATE TABLE IF NOT EXISTS ops.partition_attempt (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source text NOT NULL,
    window_start timestamptz NOT NULL,
    pass smallint NOT NULL,
    outcome text NOT NULL,
    seconds real,
    rows_fetched integer,
    rows_kept integer,
    bronze_bytes bigint,
    error text,
    at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS partition_attempt_at ON ops.partition_attempt (at DESC);

-- Running total of raw bytes processed and deleted, for the pipeline page.
CREATE TABLE IF NOT EXISTS ops.bronze_ledger (
    source text PRIMARY KEY,
    files_deleted bigint NOT NULL DEFAULT 0,
    bytes_deleted bigint NOT NULL DEFAULT 0
);

-- Silver: every HN story and comment in the window, cleaned. Relevance is derived later.
CREATE TABLE IF NOT EXISTS silver.hn_item (
    id bigint PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('story', 'comment')),
    created_at timestamptz NOT NULL,
    author text,
    title text,
    url text,
    domain text,
    body text,
    story_id bigint,
    parent_id bigint,
    points integer,
    num_comments integer,
    loaded_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS hn_item_created ON silver.hn_item (created_at);
CREATE INDEX IF NOT EXISTS hn_item_story ON silver.hn_item (story_id);
CREATE INDEX IF NOT EXISTS hn_item_updated ON silver.hn_item (updated_at);

-- Silver: GDELT GKG articles that pass a broad AI/software prefilter. Tone is GDELT's own score.
CREATE TABLE IF NOT EXISTS silver.gdelt_article (
    record_id text PRIMARY KEY,
    published_at timestamptz NOT NULL,
    domain text,
    url text NOT NULL,
    title text NOT NULL,
    tone real,
    positive real,
    negative real,
    polarity real,
    word_count integer,
    themes text[] NOT NULL DEFAULT '{}',
    organizations text[] NOT NULL DEFAULT '{}',
    loaded_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS gdelt_published ON silver.gdelt_article (published_at);
CREATE INDEX IF NOT EXISTS gdelt_updated ON silver.gdelt_article (updated_at);
CREATE UNIQUE INDEX IF NOT EXISTS gdelt_url ON silver.gdelt_article (md5(url));

-- Silver: the enriched, relevant corpus both sources share. One row per relevant document.
CREATE TABLE IF NOT EXISTS silver.doc (
    doc_id text PRIMARY KEY,                   -- 'hn:<id>' or 'gd:<record_id>'
    source text NOT NULL CHECK (source IN ('hn', 'gdelt')),
    kind text NOT NULL CHECK (kind IN ('story', 'comment', 'article')),
    created_at timestamptz NOT NULL,
    story_id bigint,
    title text,
    body text NOT NULL,                        -- the passage used for retrieval and labeling
    url text,
    points integer,
    tone real,
    entities text[] NOT NULL DEFAULT '{}',
    scope text NOT NULL CHECK (scope IN ('core', 'ai')),  -- core = AI in software engineering
    relevance real NOT NULL,
    embedding halfvec(384),
    tsv tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('english', coalesce(title, '')), 'A') ||
        setweight(to_tsvector('english', left(body, 20000)), 'B')) STORED,
    enrich_version smallint NOT NULL,
    enriched_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS doc_created ON silver.doc (created_at);
CREATE INDEX IF NOT EXISTS doc_entities ON silver.doc USING gin (entities);
CREATE INDEX IF NOT EXISTS doc_tsv ON silver.doc USING gin (tsv);
CREATE INDEX IF NOT EXISTS doc_story ON silver.doc (story_id);
CREATE INDEX IF NOT EXISTS doc_scope_created ON silver.doc (scope, created_at);

-- Enrichment watermark per source, so enrichment is incremental and restartable.
CREATE TABLE IF NOT EXISTS ops.watermark (
    name text PRIMARY KEY,
    value timestamptz NOT NULL,
    last_key text NOT NULL DEFAULT '',        -- tie-breaker: rows loaded in one transaction share a timestamp
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- Labels on HN comments/stories: from the LLM (teacher) or the distilled local model (student).
CREATE TABLE IF NOT EXISTS silver.doc_label (
    doc_id text PRIMARY KEY REFERENCES silver.doc (doc_id) ON DELETE CASCADE,
    stance text NOT NULL CHECK (stance IN ('positive', 'negative', 'mixed', 'neutral')),
    aspects text[] NOT NULL DEFAULT '{}',
    first_hand boolean,
    confidence real NOT NULL,
    origin text NOT NULL CHECK (origin IN ('teacher', 'student')),
    model_version text NOT NULL,
    labeled_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS doc_label_origin ON silver.doc_label (origin);

-- Teacher labels are kept separately and never overwritten by the student.
CREATE TABLE IF NOT EXISTS silver.teacher_label (
    doc_id text PRIMARY KEY REFERENCES silver.doc (doc_id) ON DELETE CASCADE,
    stance text NOT NULL,
    aspects text[] NOT NULL DEFAULT '{}',
    first_hand boolean,
    switches jsonb NOT NULL DEFAULT '[]',     -- [{"from": "...", "to": "...", "quote": "..."}]
    split text NOT NULL CHECK (split IN ('train', 'test')),
    reason text NOT NULL,                      -- why it was sent to the teacher: sample | uncertain | switch
    labeled_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ops.model_run (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL,                        -- student | retrieval_eval | teacher_batch | brief | ask
    version text,
    metrics jsonb NOT NULL DEFAULT '{}',
    status text NOT NULL DEFAULT 'ok',
    detail text,
    at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO ops.schema_version (version) VALUES (1) ON CONFLICT DO NOTHING;
COMMIT;
