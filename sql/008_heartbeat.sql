-- Liveness: each long-running worker upserts its row every loop, with what it is doing.
BEGIN;
CREATE TABLE IF NOT EXISTS ops.heartbeat (
    worker text PRIMARY KEY,
    at timestamptz NOT NULL DEFAULT now(),
    detail jsonb NOT NULL DEFAULT '{}'
);
GRANT SELECT, INSERT, UPDATE ON ops.heartbeat TO root;
GRANT SELECT ON ops.heartbeat TO "earlyblip-web";
GRANT SELECT ON ops.watermark, silver.gdelt_article TO "earlyblip-web";
INSERT INTO ops.schema_version (version) VALUES (8) ON CONFLICT DO NOTHING;
COMMIT;
