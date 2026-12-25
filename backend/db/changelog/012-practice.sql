--liquibase formatted sql

--changeset platform:012-practice-accounts
--comment: Students have a workspace of their own, without jobs, invitations or colleagues
ALTER TABLE proctoring_tenant ADD COLUMN kind character varying(8) NOT NULL DEFAULT 'company' CHECK (kind IN ('company', 'practice'));
ALTER TABLE proctoring_tenant ALTER COLUMN kind DROP DEFAULT;
--rollback ALTER TABLE proctoring_tenant DROP COLUMN kind;

--changeset platform:012-practice-coaching
--comment: Advice for people who practise. Null while it is being written, and always null for hiring interviews
ALTER TABLE core_scorecard ADD COLUMN coaching jsonb;
--rollback ALTER TABLE core_scorecard DROP COLUMN coaching;
