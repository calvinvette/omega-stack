-- Run as the bootstrap user on new and existing clusters. Never rotate another role's password.
\set ON_ERROR_STOP on
\getenv agent_password AGENT_DATABASE_PASSWORD
SELECT pg_advisory_lock(hashtext('omega-stack/agent-init'));
DO $guard$
BEGIN
  IF EXISTS (SELECT FROM pg_roles r WHERE rolname = 'omega_agent' AND (
      shobj_description(oid, 'pg_authid') IS DISTINCT FROM 'omega-stack agent memory'
      OR rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls
      OR NOT rolcanlogin OR EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid))) THEN
    RAISE EXCEPTION 'Refusing to reuse an unmanaged or privileged omega_agent role';
  END IF;
  IF EXISTS (SELECT FROM pg_database WHERE datname = 'omega_agent' AND (
      datdba <> current_user::regrole OR
      shobj_description(oid, 'pg_database') IS DISTINCT FROM 'omega-stack agent memory')) THEN
    RAISE EXCEPTION 'Refusing to reuse an unmanaged omega_agent database';
  END IF;
END
$guard$;
SELECT NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'omega_agent') AS new_role,
       NOT EXISTS (SELECT FROM pg_database WHERE datname = 'omega_agent') AS new_db \gset
\if :new_role
  BEGIN;
  CREATE ROLE omega_agent LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'agent_password';
  COMMENT ON ROLE omega_agent IS 'omega-stack agent memory';
  COMMIT;
\endif
\if :new_db
  CREATE DATABASE omega_agent;
  COMMENT ON DATABASE omega_agent IS 'omega-stack agent memory';
\endif
REVOKE ALL ON DATABASE omega_agent FROM PUBLIC;
GRANT CONNECT ON DATABASE omega_agent TO omega_agent;
\connect omega_agent
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO omega_agent;
-- Check the supplied credential over TCP, including on repeated initialization.
\setenv PGPASSWORD :agent_password
\connect omega_agent omega_agent
SELECT current_database(), current_user;
