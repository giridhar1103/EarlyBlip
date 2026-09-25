-- Evaluation labels and LLM call telemetry.
BEGIN;

-- Independent labels on the same posts from other labelers (a stronger model, a repeat run of the teacher),
-- used to measure teacher reliability and to score students against a stronger reference.
CREATE TABLE IF NOT EXISTS silver.reference_label (
    doc_id text NOT NULL REFERENCES silver.doc (doc_id) ON DELETE CASCADE,
    labeler text NOT NULL,                  -- e.g. strong, fast-repeat
    stance text NOT NULL,
    aspects text[] NOT NULL DEFAULT '{}',
    first_hand boolean,
    labeled_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (doc_id, labeler)
);

-- One row per model invocation. provider/model stay private: the web role cannot select them.
CREATE TABLE IF NOT EXISTS ops.llm_call (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at timestamptz NOT NULL DEFAULT now(),
    tier text NOT NULL,
    purpose text NOT NULL,
    ok boolean NOT NULL,
    seconds real,
    input_tokens integer,
    output_tokens integer,
    cost_usd real,
    error_kind text,
    fallback_depth smallint NOT NULL DEFAULT 0,
    provider text,
    model text
);
CREATE INDEX IF NOT EXISTS llm_call_at ON ops.llm_call (at DESC);

GRANT SELECT, INSERT ON silver.reference_label TO root;
GRANT SELECT, INSERT ON ops.llm_call TO root;
GRANT SELECT ON silver.reference_label TO "earlyblip-web";
GRANT SELECT (id, at, tier, purpose, ok, seconds, input_tokens, output_tokens, cost_usd, error_kind, fallback_depth)
    ON ops.llm_call TO "earlyblip-web";
INSERT INTO ops.schema_version (version) VALUES (7) ON CONFLICT DO NOTHING;
COMMIT;
