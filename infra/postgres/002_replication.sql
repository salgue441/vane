-- Least-privilege replication role and the single publication for CDC.
-- The password comes from the container environment, never from this file.

\getenv dbz_password VANE_DEBEZIUM_PASSWORD
\if :{?dbz_password}
\else
    \echo 'VANE_DEBEZIUM_PASSWORD is not set'
    \quit
\endif

create role debezium with login replication password :'dbz_password';

grant connect on database :"DBNAME" to debezium;
grant usage on schema f1 to debezium;
grant select on all tables in schema f1 to debezium;
alter default privileges in schema f1 grant select on tables to debezium;

create publication vane_f1 for tables in schema f1;

-- Create the slot at initialisation so every change from this point is
-- retained, whatever the start-up order or timing of Debezium Server.
select pg_create_logical_replication_slot('vane_debezium', 'pgoutput');
