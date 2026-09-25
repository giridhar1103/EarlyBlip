-- AI serving: public questions queue, validated answers, weekly briefs, emerging-term glosses.
BEGIN;

CREATE TABLE IF NOT EXISTS ops.question (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    question text NOT NULL CHECK (length(question) BETWEEN 8 AND 600),
    requester text NOT NULL,                  -- salted hash of the client address; raw IPs are never stored
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
    stage text,                               -- progress shown to the asker
    answer_id uuid,
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz
);
CREATE INDEX IF NOT EXISTS question_status ON ops.question (status, created_at);
CREATE INDEX IF NOT EXISTS question_requester ON ops.question (requester, created_at);

CREATE TABLE IF NOT EXISTS gold.answer (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    question text NOT NULL,
    plan jsonb NOT NULL,                      -- entities, time range, retrieval settings
    answer jsonb NOT NULL,                    -- validated model output
    evidence jsonb NOT NULL,                  -- passages shown to the model, as shown to readers
    stats jsonb NOT NULL,                     -- measured signals shown to the model
    question_embedding halfvec(384),
    cached_from uuid,
    data_as_of timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS answer_created ON gold.answer (created_at DESC);

CREATE TABLE IF NOT EXISTS gold.brief (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    period_start date NOT NULL,
    period_end date NOT NULL,
    brief jsonb NOT NULL,
    evidence jsonb NOT NULL,
    stats jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS gold.term_gloss (
    term text PRIMARY KEY,
    meaningful boolean NOT NULL,
    category text,
    gloss text,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- The only write the public role can make. Limits: 3 per requester per hour, 40 per day overall,
-- at most 4 waiting. An identical recent question returns the existing request.
CREATE OR REPLACE FUNCTION ops.ask(q text, who text) RETURNS TABLE (id uuid, status text, reused boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, ops AS $$
DECLARE
    clean text := btrim(regexp_replace(q, '\s+', ' ', 'g'));
    existing record;
BEGIN
    IF length(clean) < 8 OR length(clean) > 600 THEN
        RAISE EXCEPTION 'question_length' USING ERRCODE = '22023';
    END IF;
    SELECT x.id, x.status INTO existing FROM ops.question x
    WHERE lower(x.question) = lower(clean) AND x.status <> 'failed' AND x.created_at > now() - interval '24 hours'
    ORDER BY x.created_at DESC LIMIT 1;
    IF FOUND THEN
        RETURN QUERY SELECT existing.id, existing.status, true; RETURN;
    END IF;
    IF (SELECT count(*) FROM ops.question x WHERE x.requester = who AND x.created_at > now() - interval '1 hour') >= 3 THEN
        RAISE EXCEPTION 'rate_requester' USING ERRCODE = '53400';
    END IF;
    IF (SELECT count(*) FROM ops.question x WHERE x.created_at > now() - interval '24 hours') >= 40 THEN
        RAISE EXCEPTION 'rate_global' USING ERRCODE = '53400';
    END IF;
    IF (SELECT count(*) FROM ops.question x WHERE x.status IN ('queued', 'running')) >= 4 THEN
        RAISE EXCEPTION 'queue_full' USING ERRCODE = '53400';
    END IF;
    RETURN QUERY INSERT INTO ops.question (question, requester) VALUES (clean, who)
        RETURNING ops.question.id, ops.question.status, false;
END $$;
REVOKE ALL ON FUNCTION ops.ask(text, text) FROM PUBLIC;

INSERT INTO ops.schema_version (version) VALUES (4) ON CONFLICT DO NOTHING;
COMMIT;
