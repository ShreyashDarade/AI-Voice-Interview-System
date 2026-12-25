--liquibase formatted sql

--changeset platform:015-resume-always-needed
ALTER TABLE hiring_job DROP COLUMN require_resume;
--rollback ALTER TABLE hiring_job ADD COLUMN require_resume boolean NOT NULL DEFAULT true;
--rollback ALTER TABLE hiring_job ALTER COLUMN require_resume DROP DEFAULT;
