-- Faithful SUBSET of the real church schema (only tables the agent views touch). Test fixture.
create table stages (id text primary key, name_ar text not null, name_en text not null,
  sort_order int not null default 0, has_stage_leaders boolean not null default false,
  is_active boolean not null default true, created_at timestamptz not null default now());
create table classes (id text primary key, name_ar text not null, name_en text not null,
  grade int not null check (grade between 1 and 6), gender text not null check (gender in ('boys','girls')),
  sort_order int not null, stage_id text not null default 'elementary' references stages(id));
create table students (id uuid primary key default gen_random_uuid(), full_name text not null,
  gender text not null check (gender in ('male','female')), class_id text not null,
  grade int not null check (grade between 1 and 6), class_gender text not null check (class_gender in ('boys','girls')),
  is_active boolean default true, created_at timestamptz default now(), updated_at timestamptz default now(),
  address text, birth_date date, parent_name text, parent_phone text, phone text, notes text,
  stage_id text default 'elementary' references stages(id));
create table attendance (id uuid primary key default gen_random_uuid(),
  student_id uuid not null references students(id),
  session_type text not null check (session_type in ('mass','sunday_school','tasbeha')),
  attendance_date date not null, week_number int not null, year int not null, month int not null,
  day_of_week int not null, is_present boolean default true, marked_by text not null default 'admin',
  created_at timestamptz default now());
create table visitations (id uuid primary key default gen_random_uuid(),
  student_id uuid not null references students(id), visit_date date not null,
  visited_by text not null default 'admin', was_home boolean default true, notes text,
  created_at timestamptz default now());
