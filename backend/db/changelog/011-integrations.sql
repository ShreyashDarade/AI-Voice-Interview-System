--liquibase formatted sql

--changeset platform:011-integrations
--comment: ATS connections (credentials encrypted by the application) and the links to their jobs and applications
CREATE TABLE integrations_atsconnection (
    id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES proctoring_tenant (id) DEFERRABLE INITIALLY DEFERRED,
    provider character varying(12) NOT NULL,
    credentials text NOT NULL,
    status character varying(12) NOT NULL,
    last_sync_at timestamp with time zone,
    last_error character varying(300) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    CONSTRAINT ats_connection_tenant_provider_uniq UNIQUE (tenant_id, provider)
);

CREATE TABLE integrations_atsjoblink (
    id uuid PRIMARY KEY,
    connection_id uuid NOT NULL REFERENCES integrations_atsconnection (id) DEFERRABLE INITIALLY DEFERRED,
    job_id uuid NOT NULL UNIQUE REFERENCES hiring_job (id) DEFERRABLE INITIALLY DEFERRED,
    external_job_id character varying(64) NOT NULL,
    external_job_title character varying(255) NOT NULL,
    stage_id character varying(64) NOT NULL,
    stage_name character varying(160) NOT NULL,
    invite_days smallint NOT NULL CHECK (invite_days >= 0),
    send_email boolean NOT NULL,
    auto_import boolean NOT NULL,
    import_status character varying(8) NOT NULL,
    import_summary jsonb NOT NULL,
    imported_at timestamp with time zone,
    imported_by_id integer REFERENCES auth_user (id) DEFERRABLE INITIALLY DEFERRED,
    created_at timestamp with time zone NOT NULL,
    CONSTRAINT ats_job_link_external_uniq UNIQUE (connection_id, external_job_id)
);

CREATE INDEX integrations_atsjoblink_imported_by_id_idx ON integrations_atsjoblink (imported_by_id);

CREATE INDEX integrations_atsjoblink_connection_id_idx ON integrations_atsjoblink (connection_id);

CREATE INDEX integrations_atsconnection_tenant_id_idx ON integrations_atsconnection (tenant_id);

CREATE TABLE integrations_atscandidatelink (
    id uuid PRIMARY KEY,
    job_link_id uuid NOT NULL REFERENCES integrations_atsjoblink (id) DEFERRABLE INITIALLY DEFERRED,
    invite_id uuid NOT NULL UNIQUE REFERENCES hiring_invite (id) DEFERRABLE INITIALLY DEFERRED,
    external_application_id character varying(64) NOT NULL,
    external_candidate_id character varying(64) NOT NULL,
    push_status character varying(8) NOT NULL,
    push_error character varying(300) NOT NULL,
    pushed_fingerprint character varying(64) NOT NULL,
    pushed_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    CONSTRAINT ats_candidate_link_external_uniq UNIQUE (job_link_id, external_application_id)
);

CREATE INDEX integrations_atscandidatelink_job_link_id_idx ON integrations_atscandidatelink (job_link_id);
--rollback DROP TABLE integrations_atscandidatelink, integrations_atsjoblink, integrations_atsconnection;
