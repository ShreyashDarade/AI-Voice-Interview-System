--liquibase formatted sql

--changeset platform:008-append-only-events splitStatements:false
--comment: Proctoring events are evidence. Erasure may delete them with their session; nothing may rewrite them.
CREATE FUNCTION reject_event_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'proctoring events are append-only';
END;
$$;
CREATE TRIGGER proctor_event_append_only BEFORE UPDATE ON proctoring_proctorevent
    FOR EACH ROW EXECUTE FUNCTION reject_event_update();
--rollback DROP TRIGGER proctor_event_append_only ON proctoring_proctorevent;
--rollback DROP FUNCTION reject_event_update();

--changeset platform:008-value-checks
ALTER TABLE core_competencyscore ADD CONSTRAINT competency_score_range CHECK (score IS NULL OR score BETWEEN 1 AND 5);
ALTER TABLE core_scorecard ADD CONSTRAINT scorecard_overall_range CHECK (overall IS NULL OR overall BETWEEN 1 AND 5);
ALTER TABLE core_interview ADD CONSTRAINT interview_rating_range CHECK (candidate_rating IS NULL OR candidate_rating BETWEEN 1 AND 5);
ALTER TABLE core_interview ADD CONSTRAINT interview_time_order CHECK (end_time IS NULL OR start_time IS NULL OR end_time >= start_time);
--rollback ALTER TABLE core_interview DROP CONSTRAINT interview_time_order;
--rollback ALTER TABLE core_interview DROP CONSTRAINT interview_rating_range;
--rollback ALTER TABLE core_scorecard DROP CONSTRAINT scorecard_overall_range;
--rollback ALTER TABLE core_competencyscore DROP CONSTRAINT competency_score_range;

--changeset platform:008-open-work-indexes
--comment: The sweep runs every 10 seconds and only ever looks at live sessions.
CREATE INDEX proctor_live_idx ON proctoring_proctorsession (state, last_heartbeat) WHERE state IN ('active', 'paused');
--rollback DROP INDEX proctor_live_idx;
