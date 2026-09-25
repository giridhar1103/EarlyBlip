-- Grants for objects created after 002. Re-runnable.
BEGIN;
GRANT SELECT ON ALL TABLES IN SCHEMA ops, silver, gold TO root;
GRANT INSERT, UPDATE ON ops.question, gold.answer, gold.brief, gold.term_gloss TO root;
GRANT DELETE ON gold.term_gloss TO root;

-- Public web identity: read the product, enqueue questions, read its own question's status.
GRANT USAGE ON SCHEMA ops, silver, gold TO "earlyblip-web";
GRANT SELECT ON ALL TABLES IN SCHEMA gold TO "earlyblip-web";
GRANT SELECT ON silver.doc, silver.doc_label, silver.hn_item, silver.teacher_label TO "earlyblip-web";
GRANT SELECT (id, status, stage, answer_id, created_at, started_at, finished_at) ON ops.question TO "earlyblip-web";
GRANT SELECT ON ops.partition, ops.partition_attempt, ops.bronze_ledger, ops.model_run TO "earlyblip-web";
GRANT EXECUTE ON FUNCTION ops.ask(text, text) TO "earlyblip-web";
ALTER DEFAULT PRIVILEGES FOR ROLE earlyblip IN SCHEMA gold GRANT SELECT ON TABLES TO "earlyblip-web";
INSERT INTO ops.schema_version (version) VALUES (5) ON CONFLICT DO NOTHING;
COMMIT;
