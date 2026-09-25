-- Built after the backfill: creating an HNSW index before a bulk load slows every insert.
SET maintenance_work_mem = '512MB';
CREATE INDEX IF NOT EXISTS doc_embedding_hnsw ON silver.doc USING hnsw (embedding halfvec_cosine_ops) WITH (m = 16, ef_construction = 64);
INSERT INTO ops.schema_version (version) VALUES (6) ON CONFLICT DO NOTHING;
