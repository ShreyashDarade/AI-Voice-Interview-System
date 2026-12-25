--liquibase formatted sql

--changeset platform:004-hiring
--comment: Jobs, rubrics, questions and invitations
CREATE TABLE hiring_competency (
    id uuid NOT NULL,
    "position" smallint NOT NULL,
    name character varying(120) NOT NULL,
    description text NOT NULL,
    weight smallint NOT NULL,
    anchors jsonb NOT NULL,
    job_id uuid NOT NULL,
    CONSTRAINT hiring_competency_position_check CHECK (("position" >= 0)),
    CONSTRAINT hiring_competency_weight_check CHECK ((weight >= 0))
);

CREATE TABLE hiring_invite (
    id uuid NOT NULL,
    candidate_name character varying(255) NOT NULL,
    candidate_email character varying(254) NOT NULL,
    language character varying(12) NOT NULL,
    accommodations jsonb NOT NULL,
    external_ref character varying(128) NOT NULL,
    token_hash character varying(64) NOT NULL,
    status character varying(8) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    emailed_at timestamp with time zone,
    reminded_at timestamp with time zone,
    opened_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    created_by_id integer,
    interview_id uuid,
    resume_id uuid,
    tenant_id uuid NOT NULL,
    job_id uuid NOT NULL
);

CREATE TABLE hiring_job (
    id uuid NOT NULL,
    title character varying(160) NOT NULL,
    department character varying(120) NOT NULL,
    location character varying(120) NOT NULL,
    description text NOT NULL,
    status character varying(8) NOT NULL,
    experience_level character varying(20) NOT NULL,
    language character varying(12) NOT NULL,
    duration_minutes smallint NOT NULL,
    require_resume boolean NOT NULL,
    require_screen_share boolean NOT NULL,
    policy_name character varying(20) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    created_by_id integer,
    tenant_id uuid NOT NULL,
    CONSTRAINT hiring_job_duration_minutes_check CHECK ((duration_minutes >= 0))
);

CREATE TABLE hiring_jobquestion (
    id uuid NOT NULL,
    "position" smallint NOT NULL,
    text text NOT NULL,
    competency character varying(120) NOT NULL,
    drafted_by_ai boolean NOT NULL,
    job_id uuid NOT NULL,
    CONSTRAINT hiring_jobquestion_position_check CHECK (("position" >= 0))
);

ALTER TABLE ONLY hiring_competency
    ADD CONSTRAINT hiring_competency_pkey PRIMARY KEY (id);

ALTER TABLE ONLY hiring_invite
    ADD CONSTRAINT hiring_invite_interview_id_key UNIQUE (interview_id);

ALTER TABLE ONLY hiring_invite
    ADD CONSTRAINT hiring_invite_pkey PRIMARY KEY (id);

ALTER TABLE ONLY hiring_invite
    ADD CONSTRAINT hiring_invite_token_hash_key UNIQUE (token_hash);

ALTER TABLE ONLY hiring_job
    ADD CONSTRAINT hiring_job_pkey PRIMARY KEY (id);

ALTER TABLE ONLY hiring_jobquestion
    ADD CONSTRAINT hiring_jobquestion_pkey PRIMARY KEY (id);

CREATE INDEX hiring_competency_job_id_f7358108 ON hiring_competency USING btree (job_id);

CREATE INDEX hiring_invite_created_by_id_f7d7bdc3 ON hiring_invite USING btree (created_by_id);

CREATE INDEX hiring_invite_job_id_c44aae02 ON hiring_invite USING btree (job_id);

CREATE INDEX hiring_invite_resume_id_ba9dcca5 ON hiring_invite USING btree (resume_id);

CREATE INDEX hiring_invite_tenant_id_a3f438ad ON hiring_invite USING btree (tenant_id);

CREATE INDEX hiring_invite_token_hash_168320cb_like ON hiring_invite USING btree (token_hash varchar_pattern_ops);

CREATE INDEX hiring_job_created_by_id_f013355e ON hiring_job USING btree (created_by_id);

CREATE INDEX hiring_job_tenant_id_93cef365 ON hiring_job USING btree (tenant_id);

CREATE INDEX hiring_jobquestion_job_id_1e039563 ON hiring_jobquestion USING btree (job_id);

CREATE INDEX invite_status_exp_idx ON hiring_invite USING btree (status, expires_at);

CREATE INDEX invite_tenant_idx ON hiring_invite USING btree (tenant_id, created_at DESC);

CREATE INDEX job_tenant_status_idx ON hiring_job USING btree (tenant_id, status, created_at DESC);

--rollback DROP TABLE hiring_competency, hiring_invite, hiring_job, hiring_jobquestion CASCADE;
