--liquibase formatted sql

--changeset platform:017-seen-seconds
--comment: Coverage is measured in time, so frames that a busy server skipped do not count against the candidate
ALTER TABLE proctoring_proctorsession ADD COLUMN seen_seconds integer NOT NULL DEFAULT 0 CONSTRAINT proctoring_proctorsession_seen_seconds_check CHECK (seen_seconds >= 0);
ALTER TABLE proctoring_proctorsession ALTER COLUMN seen_seconds DROP DEFAULT;
--rollback ALTER TABLE proctoring_proctorsession DROP COLUMN seen_seconds;
