-- Dashboard users: email+password login, sessions, per-user data scope, per-user conversations. All names schema-qualified.
alter table platform.tenants add column if not exists slug text;
create unique index if not exists tenants_slug_key on platform.tenants (slug) where slug is not null;

alter table platform.users
  add column if not exists password_hash text,
  add column if not exists display_name text,
  add column if not exists data_scope jsonb not null default '{"all": false, "class_ids": []}',
  add column if not exists is_active boolean not null default true,
  add column if not exists last_login_at timestamptz;

create table if not exists platform.user_sessions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references platform.tenants(id),
  user_id uuid not null references platform.users(id),
  token_hash text not null unique,          -- sha256 of the token; the token itself is never stored
  expires_at timestamptz not null,
  created_at timestamptz not null default now()
);
create index if not exists user_sessions_user_idx on platform.user_sessions (user_id);

alter table platform.user_sessions enable row level security;
alter table platform.user_sessions force row level security;
drop policy if exists tenant_isolation on platform.user_sessions;
create policy tenant_isolation on platform.user_sessions
  using (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
  with check (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

alter table platform.conversations add column if not exists user_id uuid references platform.users(id);
create index if not exists conversations_user_idx on platform.conversations (user_id, created_at desc);

-- Pre-tenant lookups (the tenant is not known yet) via narrow SECURITY DEFINER functions, like auth_lookup_api_key.
create or replace function platform.auth_login_lookup(p_slug text, p_email text)
returns table(tenant_id uuid, user_id uuid, password_hash text, role text, display_name text, data_scope jsonb, is_active boolean)
language sql security definer set search_path = platform as $$
  select u.tenant_id, u.id, u.password_hash, u.role, u.display_name, u.data_scope, u.is_active
  from users u join tenants t on t.id = u.tenant_id
  where t.slug = p_slug and t.status = 'active' and lower(u.email) = lower(p_email)
$$;

create or replace function platform.auth_lookup_session(p_hash text)
returns table(tenant_id uuid, user_id uuid, role text, display_name text, data_scope jsonb, status text, safe_mode boolean)
language sql security definer set search_path = platform as $$
  select s.tenant_id, u.id, u.role, u.display_name, u.data_scope, t.status, t.safe_mode
  from user_sessions s join users u on u.id = s.user_id join tenants t on t.id = s.tenant_id
  where s.token_hash = p_hash and s.expires_at > now() and u.is_active
$$;

revoke all on function platform.auth_login_lookup(text, text) from public;
revoke all on function platform.auth_lookup_session(text) from public;
grant execute on function platform.auth_login_lookup(text, text) to app_user;
grant execute on function platform.auth_lookup_session(text) to app_user;

do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    revoke all on function platform.auth_login_lookup(text, text) from anon;
    revoke all on function platform.auth_lookup_session(text) from anon;
    revoke all on platform.user_sessions from anon;
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    revoke all on function platform.auth_login_lookup(text, text) from authenticated;
    revoke all on function platform.auth_lookup_session(text) from authenticated;
    revoke all on platform.user_sessions from authenticated;
  end if;
end $$;
