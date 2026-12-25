-- Prepares a PostgreSQL server for brainy: its roles, its database with the vector extension,
-- and a database apart for the login program.
--
-- The bundled database runs this by itself the first time it starts. On a server of your own,
-- run it once as an administrator, with the passwords in the environment:
--
--     export BRAINY_DB_OWNER_PASSWORD=... BRAINY_DB_PASSWORD=... BRAINY_DB_LOGIN_PASSWORD=...
--     psql "postgresql://admin@db.example.com/postgres" -v ON_ERROR_STOP=1 -f create-roles.sql
--
-- brainy_owner owns the tables and is used only to migrate them. brainy_app is the service: it
-- owns nothing, so that row-level rules always apply to it. brainy_login is the login program:
-- it has its own database, and neither of the two can open the other's.

\getenv owner_password BRAINY_DB_OWNER_PASSWORD
\getenv app_password BRAINY_DB_PASSWORD
\getenv login_password BRAINY_DB_LOGIN_PASSWORD

CREATE ROLE brainy_owner LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE PASSWORD :'owner_password';
CREATE ROLE brainy_app LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB PASSWORD :'app_password';
CREATE ROLE brainy_login LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB PASSWORD :'login_password';

-- A managed server's administrator is not a superuser: it must belong to a role to give it a database.
GRANT brainy_owner, brainy_login TO CURRENT_USER;
CREATE DATABASE brainy_login OWNER brainy_login;
REVOKE ALL ON DATABASE brainy_login FROM PUBLIC;
CREATE DATABASE brainy OWNER brainy_owner;
REVOKE ALL ON DATABASE brainy FROM PUBLIC;
GRANT CONNECT ON DATABASE brainy TO brainy_app;

\connect brainy
CREATE EXTENSION IF NOT EXISTS vector;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO brainy_owner, brainy_app;
