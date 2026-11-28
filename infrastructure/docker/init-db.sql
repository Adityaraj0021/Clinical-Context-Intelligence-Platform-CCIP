-- =============================================================================
-- CCIP Database Initialization
-- Creates per-service schemas within the shared PostgreSQL instance.
-- In production, each service would have its own database instance.
-- =============================================================================

-- Enable UUID extension
CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- Create schemas for each service
CREATE SCHEMA IF NOT EXISTS auth_schema;
CREATE SCHEMA IF NOT EXISTS patient_schema;
CREATE SCHEMA IF NOT EXISTS organization_schema;
CREATE SCHEMA IF NOT EXISTS fhir_schema;
CREATE SCHEMA IF NOT EXISTS clinical_schema;
CREATE SCHEMA IF NOT EXISTS kg_schema;
CREATE SCHEMA IF NOT EXISTS vector_schema;
CREATE SCHEMA IF NOT EXISTS graphrag_schema;
CREATE SCHEMA IF NOT EXISTS abdm_schema;
CREATE SCHEMA IF NOT EXISTS notif_schema;
CREATE SCHEMA IF NOT EXISTS audit_schema;

-- Grant usage (the service user will be refined per-service in production)
GRANT USAGE ON SCHEMA auth_schema TO ccip_admin;
GRANT USAGE ON SCHEMA patient_schema TO ccip_admin;
GRANT USAGE ON SCHEMA organization_schema TO ccip_admin;
GRANT USAGE ON SCHEMA fhir_schema TO ccip_admin;
GRANT USAGE ON SCHEMA clinical_schema TO ccip_admin;
GRANT USAGE ON SCHEMA kg_schema TO ccip_admin;
GRANT USAGE ON SCHEMA vector_schema TO ccip_admin;
GRANT USAGE ON SCHEMA graphrag_schema TO ccip_admin;
GRANT USAGE ON SCHEMA abdm_schema TO ccip_admin;
GRANT USAGE ON SCHEMA notif_schema TO ccip_admin;
GRANT USAGE ON SCHEMA audit_schema TO ccip_admin;

GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA auth_schema TO ccip_admin;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA patient_schema TO ccip_admin;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA organization_schema TO ccip_admin;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA fhir_schema TO ccip_admin;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA clinical_schema TO ccip_admin;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA kg_schema TO ccip_admin;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA vector_schema TO ccip_admin;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA graphrag_schema TO ccip_admin;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA abdm_schema TO ccip_admin;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA notif_schema TO ccip_admin;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA audit_schema TO ccip_admin;

-- Grant default privileges for future tables
ALTER DEFAULT PRIVILEGES IN SCHEMA auth_schema GRANT ALL ON TABLES TO ccip_admin;
ALTER DEFAULT PRIVILEGES IN SCHEMA patient_schema GRANT ALL ON TABLES TO ccip_admin;
ALTER DEFAULT PRIVILEGES IN SCHEMA organization_schema GRANT ALL ON TABLES TO ccip_admin;
ALTER DEFAULT PRIVILEGES IN SCHEMA fhir_schema GRANT ALL ON TABLES TO ccip_admin;
ALTER DEFAULT PRIVILEGES IN SCHEMA clinical_schema GRANT ALL ON TABLES TO ccip_admin;
ALTER DEFAULT PRIVILEGES IN SCHEMA kg_schema GRANT ALL ON TABLES TO ccip_admin;
ALTER DEFAULT PRIVILEGES IN SCHEMA vector_schema GRANT ALL ON TABLES TO ccip_admin;
ALTER DEFAULT PRIVILEGES IN SCHEMA graphrag_schema GRANT ALL ON TABLES TO ccip_admin;
ALTER DEFAULT PRIVILEGES IN SCHEMA abdm_schema GRANT ALL ON TABLES TO ccip_admin;
ALTER DEFAULT PRIVILEGES IN SCHEMA notif_schema GRANT ALL ON TABLES TO ccip_admin;
ALTER DEFAULT PRIVILEGES IN SCHEMA audit_schema GRANT ALL ON TABLES TO ccip_admin;
