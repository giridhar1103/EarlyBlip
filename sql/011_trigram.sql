-- Trigram indexes so alias searches (case-insensitive regex over titles) do not scan whole tables.
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE INDEX IF NOT EXISTS hn_story_title_trgm ON silver.hn_item USING gin (title gin_trgm_ops) WHERE kind = 'story';
CREATE INDEX IF NOT EXISTS gdelt_title_trgm ON silver.gdelt_article USING gin (title gin_trgm_ops);
INSERT INTO ops.schema_version (version) VALUES (11) ON CONFLICT DO NOTHING;
