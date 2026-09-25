-- Gold: what the product reads. Views are refreshed concurrently by the processing identity; tables
-- are rewritten atomically by gold.py. '_core' is the whole AI-in-software-engineering scope.
BEGIN;

CREATE MATERIALIZED VIEW IF NOT EXISTS gold.entity_day AS
WITH mention AS (
    SELECT unnest(d.entities) AS entity, d.source, d.kind, (d.created_at AT TIME ZONE 'UTC')::date AS day,
           d.points, d.tone, l.stance, l.first_hand
    FROM silver.doc d LEFT JOIN silver.doc_label l USING (doc_id)
    UNION ALL
    SELECT '_core', d.source, d.kind, (d.created_at AT TIME ZONE 'UTC')::date, d.points, d.tone, l.stance, l.first_hand
    FROM silver.doc d LEFT JOIN silver.doc_label l USING (doc_id)
    WHERE d.scope = 'core'
)
SELECT entity, day,
       count(*) FILTER (WHERE source = 'hn') AS hn_posts,
       count(*) FILTER (WHERE source = 'hn' AND kind = 'story') AS hn_stories,
       coalesce(sum(points) FILTER (WHERE source = 'hn' AND kind = 'story'), 0) AS hn_points,
       count(*) FILTER (WHERE source = 'gdelt') AS press_articles,
       avg(tone) FILTER (WHERE source = 'gdelt') AS press_tone,
       count(*) FILTER (WHERE stance = 'positive') AS pos,
       count(*) FILTER (WHERE stance = 'negative') AS neg,
       count(*) FILTER (WHERE stance = 'mixed') AS mixed,
       count(*) FILTER (WHERE stance = 'neutral') AS neutral,
       count(*) FILTER (WHERE first_hand) AS first_hand
FROM mention GROUP BY entity, day;
CREATE UNIQUE INDEX IF NOT EXISTS entity_day_key ON gold.entity_day (entity, day);

CREATE MATERIALIZED VIEW IF NOT EXISTS gold.entity_aspect_week AS
WITH labeled AS (
    SELECT d.entities, d.scope, date_trunc('week', d.created_at AT TIME ZONE 'UTC')::date AS week, l.stance, l.aspects
    FROM silver.doc d JOIN silver.doc_label l USING (doc_id)
    WHERE d.source = 'hn' AND cardinality(l.aspects) > 0
), expanded AS (
    SELECT unnest(entities) AS entity, week, stance, aspects FROM labeled
    UNION ALL
    SELECT '_core', week, stance, aspects FROM labeled WHERE scope = 'core'
)
SELECT entity, week, aspect, count(*) AS posts,
       count(*) FILTER (WHERE stance = 'positive') AS pos,
       count(*) FILTER (WHERE stance = 'negative') AS neg,
       count(*) FILTER (WHERE stance = 'mixed') AS mixed
FROM expanded, unnest(aspects) AS aspect GROUP BY entity, week, aspect;
CREATE UNIQUE INDEX IF NOT EXISTS entity_aspect_week_key ON gold.entity_aspect_week (entity, week, aspect);

-- Written by gold.py.
CREATE TABLE IF NOT EXISTS gold.entity_summary (
    entity text PRIMARY KEY,
    name text NOT NULL,
    kind text NOT NULL,
    computed_at timestamptz NOT NULL,
    data jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS gold.emerging_term (
    term text PRIMARY KEY,
    computed_at timestamptz NOT NULL,
    data jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS gold.switch_edge (
    from_entity text NOT NULL,
    to_entity text NOT NULL,
    posts integer NOT NULL,
    examples jsonb NOT NULL,
    first_seen timestamptz,
    last_seen timestamptz,
    PRIMARY KEY (from_entity, to_entity)
);

CREATE TABLE IF NOT EXISTS gold.snapshot (
    name text PRIMARY KEY,           -- overview | pipeline | models
    computed_at timestamptz NOT NULL,
    data jsonb NOT NULL
);

INSERT INTO ops.schema_version (version) VALUES (3) ON CONFLICT DO NOTHING;
COMMIT;
