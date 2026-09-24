-- Identities. earlyblip (owner) runs ingest and enrichment. root is the private operator: it holds the
-- model CLI logins, so it may read the corpus and write labels, AI outputs and run records, nothing else.
-- earlyblip-web reads gold and the corpus and can only enqueue questions through a function.
BEGIN;
GRANT USAGE ON SCHEMA ops, silver, gold TO root;
GRANT SELECT ON ALL TABLES IN SCHEMA ops, silver, gold TO root;
GRANT INSERT, UPDATE ON silver.teacher_label, silver.doc_label, ops.model_run TO root;
ALTER DEFAULT PRIVILEGES FOR ROLE earlyblip IN SCHEMA ops, silver, gold GRANT SELECT ON TABLES TO root;
INSERT INTO ops.schema_version (version) VALUES (2) ON CONFLICT DO NOTHING;
COMMIT;
