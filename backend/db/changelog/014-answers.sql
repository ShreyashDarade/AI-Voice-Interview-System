--liquibase formatted sql

--changeset platform:014-which-questions-were-answered
ALTER TABLE core_scorecard ADD COLUMN answers jsonb NOT NULL DEFAULT '[]';
ALTER TABLE core_scorecard ALTER COLUMN answers DROP DEFAULT;
--rollback ALTER TABLE core_scorecard DROP COLUMN answers;
