
-- Supabase exposes only `public` through the REST API (anon key). Platform tables live in their own schema.
create schema if not exists platform;
set search_path to platform;

create table tenants (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  status text not null default 'active',
  safe_mode boolean not null default false,
  created_at timestamptz not null default now()
);

create table users (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  email text not null,
  role text not null check (role in ('owner','admin','member')),
  created_at timestamptz not null default now(),
  unique (tenant_id, email)
);

create table api_keys (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  key_hash text not null unique,
  prefix text not null,
  scopes text[] not null default '{}',
  revoked_at timestamptz,
  created_at timestamptz not null default now()
);

create table agents (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  name text not null,
  instructions text not null,
  model text not null default 'default',
  permission_mode text not null default 'read_only',
  status text not null default 'draft',
  config jsonb not null default '{}',
  created_at timestamptz not null default now()
);

create table conversations (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  agent_id uuid not null references agents(id),
  channel text not null default 'api',
  external_user_ref text,
  created_at timestamptz not null default now()
);

create table messages (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  conversation_id uuid not null references conversations(id),
  role text not null check (role in ('user','assistant','tool','system')),
  content text not null,
  created_at timestamptz not null default now()
);

create table executions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  conversation_id uuid not null references conversations(id),
  agent_id uuid not null references agents(id),
  model text,
  status text not null default 'running',
  reasoning_summary text,
  prompt_tokens int not null default 0,
  completion_tokens int not null default 0,
  cost_usd numeric(10,6) not null default 0,
  duration_ms int,
  created_at timestamptz not null default now()
);

create table tool_executions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  execution_id uuid not null references executions(id),
  capability text not null,
  capability_version int not null default 1,
  params jsonb not null,
  policy_decision text not null,
  policy_reason text,
  result_summary jsonb,
  error text,
  duration_ms int,
  created_at timestamptz not null default now()
);

create table audit_events (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references tenants(id),
  actor text not null,
  action text not null,
  details jsonb not null default '{}',
  created_at timestamptz not null default now()
);

create index on messages (conversation_id, created_at);
create index on tool_executions (execution_id);

do $$
declare t text;
begin
  foreach t in array array['users','api_keys','agents','conversations','messages',
                           'executions','tool_executions','audit_events'] loop
    execute format('alter table %I enable row level security', t);
    execute format('alter table %I force row level security', t);
    execute format($p$
      create policy tenant_isolation on %I
      using (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
      with check (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    $p$, t);
  end loop;
end $$;

-- tenants: the app may only see its own tenant row
alter table tenants enable row level security;
alter table tenants force row level security;
create policy tenant_self on tenants
  using (id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- API-key lookup happens BEFORE a tenant is known -> narrow SECURITY DEFINER function
create or replace function auth_lookup_api_key(p_hash text)
returns table(tenant_id uuid, scopes text[], status text, safe_mode boolean)
language sql security definer set search_path = platform as $$
  select k.tenant_id, k.scopes, t.status, t.safe_mode
  from api_keys k join tenants t on t.id = k.tenant_id
  where k.key_hash = p_hash and k.revoked_at is null
$$;
revoke all on function auth_lookup_api_key(text) from public;
grant execute on function auth_lookup_api_key(text) to app_user;

grant usage on schema platform to app_user;
grant select, insert, update, delete on all tables in schema platform to app_user;
alter default privileges in schema platform grant select, insert, update, delete on tables to app_user;
alter role app_user set search_path = platform;

-- Supabase API roles (absent on plain Postgres) must never touch this schema
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    revoke all on schema platform from anon;
    revoke all on all tables in schema platform from anon;
    revoke all on all functions in schema platform from anon;
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    revoke all on schema platform from authenticated;
    revoke all on all tables in schema platform from authenticated;
    revoke all on all functions in schema platform from authenticated;
  end if;
end $$;
