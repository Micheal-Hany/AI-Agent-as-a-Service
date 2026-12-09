#!/bin/sh
set -e
# agent role: login, no superuser. Its privileges (agent_ro.* views only) are granted by 04_agent_views.sql
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
create role agent_readonly login password '${CHURCH_RO_PASSWORD}' nosuperuser nocreatedb nocreaterole;
create database church_test;   -- throwaway DB for the test-suite (it drops/recreates its public schema)
SQL
