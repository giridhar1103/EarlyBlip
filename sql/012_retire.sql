-- Retire the first product (AI coding sentiment, questions and answers). Nothing in the radar reads these.
-- The side investigation keeps its data: silver.doc, doc_label, teacher_label, reference_label, ops.model_run.
BEGIN;
DROP FUNCTION IF EXISTS ops.ask(text, text);
DROP TABLE IF EXISTS ops.question, gold.answer, gold.brief, gold.term_gloss;
DROP MATERIALIZED VIEW IF EXISTS gold.entity_day, gold.entity_aspect_week;
DROP TABLE IF EXISTS gold.entity_summary, gold.emerging_term, gold.switch_edge, gold.snapshot;
DELETE FROM ops.watermark WHERE name LIKE 'enrich:%';
DELETE FROM ops.heartbeat WHERE worker IN ('enrich', 'questions');
INSERT INTO ops.schema_version (version) VALUES (12) ON CONFLICT DO NOTHING;
COMMIT;
