-- 001 only allowed ('owner','admin','member'); dashboard users also need 'servant'.
alter table platform.users drop constraint if exists users_role_check;
alter table platform.users add constraint users_role_check check (role in ('owner', 'admin', 'member', 'servant'));
