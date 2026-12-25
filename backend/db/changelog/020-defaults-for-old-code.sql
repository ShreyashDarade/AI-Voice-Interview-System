--liquibase formatted sql

--changeset platform:020-defaults-for-old-code
--comment: During a rolling deploy, and after a rollback, the release before this one still writes rows. It does not know these columns.
ALTER TABLE proctoring_proctorsession ALTER COLUMN held_s SET DEFAULT 0, ALTER COLUMN seen_seconds SET DEFAULT 0;
ALTER TABLE core_interview ALTER COLUMN voice_opens SET DEFAULT 0;
ALTER TABLE hiring_invite ALTER COLUMN letters SET DEFAULT 0, ALTER COLUMN email_status SET DEFAULT '', ALTER COLUMN resume_uploads SET DEFAULT 0;
ALTER TABLE integrations_atsjoblink ALTER COLUMN erased SET DEFAULT '[]';
--rollback ALTER TABLE integrations_atsjoblink ALTER COLUMN erased DROP DEFAULT;
--rollback ALTER TABLE hiring_invite ALTER COLUMN letters DROP DEFAULT, ALTER COLUMN email_status DROP DEFAULT, ALTER COLUMN resume_uploads DROP DEFAULT;
--rollback ALTER TABLE core_interview ALTER COLUMN voice_opens DROP DEFAULT;
--rollback ALTER TABLE proctoring_proctorsession ALTER COLUMN held_s DROP DEFAULT, ALTER COLUMN seen_seconds DROP DEFAULT;
