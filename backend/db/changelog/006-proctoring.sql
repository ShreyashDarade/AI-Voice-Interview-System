--liquibase formatted sql

--changeset platform:006-proctoring
--comment: Proctoring sessions, hash-chained events, evidence and webhook deliveries
CREATE TABLE proctoring_evidence (
    id uuid NOT NULL,
    source character varying(8) NOT NULL,
    file character varying(100) NOT NULL,
    sha256 character varying(64) NOT NULL,
    size integer NOT NULL,
    created_at timestamp with time zone NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    event_id uuid,
    session_id uuid NOT NULL,
    CONSTRAINT proctoring_evidence_size_check CHECK ((size >= 0))
);

CREATE TABLE proctoring_proctorevent (
    id uuid NOT NULL,
    seq integer NOT NULL,
    ts double precision NOT NULL,
    source character varying(12) NOT NULL,
    kind character varying(40) NOT NULL,
    category character varying(16) NOT NULL,
    severity smallint NOT NULL,
    confidence double precision NOT NULL,
    points double precision NOT NULL,
    strike boolean NOT NULL,
    counted boolean NOT NULL,
    action smallint NOT NULL,
    details jsonb NOT NULL,
    evidence_sha256 character varying(64) NOT NULL,
    prev_hash character varying(64) NOT NULL,
    hash character varying(64) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    session_id uuid NOT NULL,
    CONSTRAINT proctoring_proctorevent_action_check CHECK ((action >= 0)),
    CONSTRAINT proctoring_proctorevent_seq_check CHECK ((seq >= 0)),
    CONSTRAINT proctoring_proctorevent_severity_check CHECK ((severity >= 0))
);

CREATE TABLE proctoring_proctorsession (
    id uuid NOT NULL,
    external_ref character varying(128) NOT NULL,
    policy_name character varying(20) NOT NULL,
    policy_overrides jsonb NOT NULL,
    policy_fingerprint character varying(32) NOT NULL,
    policy_version character varying(20) NOT NULL,
    accommodations jsonb NOT NULL,
    state character varying(12) NOT NULL,
    verdict character varying(8) NOT NULL,
    risk_score double precision NOT NULL,
    cumulative_score double precision NOT NULL,
    strikes smallint NOT NULL,
    max_action smallint NOT NULL,
    termination_reason character varying(255) NOT NULL,
    consent_at timestamp with time zone,
    consent_version character varying(20) NOT NULL,
    consent_ip inet,
    owner_conn character varying(36) NOT NULL,
    baseline jsonb NOT NULL,
    detector_state jsonb NOT NULL,
    reference_embedding jsonb,
    first_ip inet,
    last_ip inet,
    ua_hash character varying(64) NOT NULL,
    last_heartbeat timestamp with time zone,
    disconnected_at timestamp with time zone,
    reconnect_count smallint NOT NULL,
    telemetry_seq bigint NOT NULL,
    frames_analyzed integer NOT NULL,
    frames_dropped integer NOT NULL,
    video_coverage double precision,
    event_seq integer NOT NULL,
    chain_head character varying(64) NOT NULL,
    started_at timestamp with time zone,
    ended_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    retention_until timestamp with time zone,
    interview_id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    CONSTRAINT proctoring_proctorsession_event_seq_check CHECK ((event_seq >= 0)),
    CONSTRAINT proctoring_proctorsession_frames_analyzed_check CHECK ((frames_analyzed >= 0)),
    CONSTRAINT proctoring_proctorsession_frames_dropped_check CHECK ((frames_dropped >= 0)),
    CONSTRAINT proctoring_proctorsession_max_action_check CHECK ((max_action >= 0)),
    CONSTRAINT proctoring_proctorsession_reconnect_count_check CHECK ((reconnect_count >= 0)),
    CONSTRAINT proctoring_proctorsession_strikes_check CHECK ((strikes >= 0))
);

CREATE TABLE proctoring_webhookdelivery (
    id uuid NOT NULL,
    event_type character varying(40) NOT NULL,
    payload jsonb NOT NULL,
    status character varying(8) NOT NULL,
    attempts smallint NOT NULL,
    last_error character varying(255) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    session_id uuid,
    tenant_id uuid NOT NULL,
    CONSTRAINT proctoring_webhookdelivery_attempts_check CHECK ((attempts >= 0))
);

ALTER TABLE ONLY proctoring_proctorevent
    ADD CONSTRAINT proctor_event_seq_uniq UNIQUE (session_id, seq);

ALTER TABLE ONLY proctoring_evidence
    ADD CONSTRAINT proctoring_evidence_pkey PRIMARY KEY (id);

ALTER TABLE ONLY proctoring_proctorevent
    ADD CONSTRAINT proctoring_proctorevent_pkey PRIMARY KEY (id);

ALTER TABLE ONLY proctoring_proctorsession
    ADD CONSTRAINT proctoring_proctorsession_interview_id_key UNIQUE (interview_id);

ALTER TABLE ONLY proctoring_proctorsession
    ADD CONSTRAINT proctoring_proctorsession_pkey PRIMARY KEY (id);

ALTER TABLE ONLY proctoring_webhookdelivery
    ADD CONSTRAINT proctoring_webhookdelivery_pkey PRIMARY KEY (id);

CREATE INDEX proctor_event_counted_idx ON proctoring_proctorevent USING btree (session_id, counted, ts);

CREATE INDEX proctor_state_hb_idx ON proctoring_proctorsession USING btree (state, last_heartbeat);

CREATE INDEX proctor_tenant_idx ON proctoring_proctorsession USING btree (tenant_id, created_at DESC);

CREATE INDEX proctoring_evidence_event_id_fafc11f2 ON proctoring_evidence USING btree (event_id);

CREATE INDEX proctoring_evidence_expires_at_130e2aba ON proctoring_evidence USING btree (expires_at);

CREATE INDEX proctoring_evidence_session_id_ae356355 ON proctoring_evidence USING btree (session_id);

CREATE INDEX proctoring_proctorevent_kind_378f8bf1 ON proctoring_proctorevent USING btree (kind);

CREATE INDEX proctoring_proctorevent_kind_378f8bf1_like ON proctoring_proctorevent USING btree (kind varchar_pattern_ops);

CREATE INDEX proctoring_proctorevent_session_id_f4b6aefb ON proctoring_proctorevent USING btree (session_id);

CREATE INDEX proctoring_proctorsession_external_ref_b1b83a60 ON proctoring_proctorsession USING btree (external_ref);

CREATE INDEX proctoring_proctorsession_external_ref_b1b83a60_like ON proctoring_proctorsession USING btree (external_ref varchar_pattern_ops);

CREATE INDEX proctoring_proctorsession_last_heartbeat_e9961c41 ON proctoring_proctorsession USING btree (last_heartbeat);

CREATE INDEX proctoring_proctorsession_retention_until_3dba52e6 ON proctoring_proctorsession USING btree (retention_until);

CREATE INDEX proctoring_proctorsession_state_0e457415 ON proctoring_proctorsession USING btree (state);

CREATE INDEX proctoring_proctorsession_state_0e457415_like ON proctoring_proctorsession USING btree (state varchar_pattern_ops);

CREATE INDEX proctoring_proctorsession_tenant_id_e5b98170 ON proctoring_proctorsession USING btree (tenant_id);

CREATE INDEX proctoring_proctorsession_verdict_3003d1c7 ON proctoring_proctorsession USING btree (verdict);

CREATE INDEX proctoring_proctorsession_verdict_3003d1c7_like ON proctoring_proctorsession USING btree (verdict varchar_pattern_ops);

CREATE INDEX proctoring_webhookdelivery_session_id_db4e33a3 ON proctoring_webhookdelivery USING btree (session_id);

CREATE INDEX proctoring_webhookdelivery_status_bff099ac ON proctoring_webhookdelivery USING btree (status);

CREATE INDEX proctoring_webhookdelivery_status_bff099ac_like ON proctoring_webhookdelivery USING btree (status varchar_pattern_ops);

CREATE INDEX proctoring_webhookdelivery_tenant_id_ad7cdd9c ON proctoring_webhookdelivery USING btree (tenant_id);

--rollback DROP TABLE proctoring_evidence, proctoring_proctorevent, proctoring_proctorsession, proctoring_webhookdelivery CASCADE;
