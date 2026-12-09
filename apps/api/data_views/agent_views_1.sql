-- Safe, column-limited surface the AI agent may read. Run on the BUSINESS (church) DB as an admin.
-- The agent's DB user (agent_readonly) gets SELECT on THESE views only, never on public.*.
-- Deliberately NOT exposed: phone / parent_phone / address / birth_date / notes (students),
-- all of app_users + servants (password_plain / password_hash live there), donations, free-text notes.
create schema if not exists agent_ro;

create or replace view agent_ro.classes as
  select id, name_ar, name_en, grade, gender, sort_order, stage_id from public.classes;

create or replace view agent_ro.students as
  select id, full_name, gender, class_id, grade, class_gender, stage_id, is_active from public.students;

create or replace view agent_ro.attendance as
  select student_id, session_type, attendance_date, month, year, is_present from public.attendance;

create or replace view agent_ro.visitations as
  select student_id, visit_date, was_home, visited_by from public.visitations;

-- the role must already exist:  create role agent_readonly login password '...' nosuperuser;
revoke all on all tables in schema public from agent_readonly;
revoke all on schema public from agent_readonly;
grant usage on schema agent_ro to agent_readonly;
grant select on all tables in schema agent_ro to agent_readonly;
alter role agent_readonly set default_transaction_read_only = on;
