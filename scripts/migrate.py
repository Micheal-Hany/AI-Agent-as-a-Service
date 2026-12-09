"""Apply SQL migrations in order using the ADMIN url. Also creates app_user."""
import asyncio, collections, os, pathlib, re, sys, asyncpg

MIG = pathlib.Path(__file__).resolve().parents[1] / "apps/api/migrations"

async def main():
    conn = await asyncpg.connect(os.environ["ADMIN_DATABASE_URL"], statement_cache_size=0)  # use DIRECT or SESSION pooler (5432)
    pw = os.environ["APP_DB_PASSWORD"].replace("'", "''")
    await conn.execute(f"""
      do $$ begin
        if not exists (select 1 from pg_roles where rolname='app_user') then
          create role app_user login password '{pw}' nosuperuser nobypassrls;
        else
          alter role app_user password '{pw}';
        end if;
      end $$;""")
    await conn.execute("create schema if not exists platform")
    await conn.execute("create table if not exists platform.schema_migrations(name text primary key, applied_at timestamptz default now())")
    done = {r["name"] for r in await conn.fetch("select name from platform.schema_migrations")}
    # Self-heal: tables from 001 exist but the ledger doesn't know (e.g. an interrupted earlier run) -> adopt, don't re-create.
    if "001_init.sql" not in done:
        have = await conn.fetchval("select count(*) from unnest(array['platform.tenants','platform.executions','platform.audit_events']) t "
                                   "where to_regclass(t) is not null")
        if have == 3:
            print("platform schema already exists but 001_init.sql is not recorded -> adopting it")
            await conn.execute("insert into platform.schema_migrations(name) values('001_init.sql') on conflict do nothing")
            done.add("001_init.sql")
        elif have:
            raise SystemExit("platform schema is PARTIAL (some tables exist). Inspect it, or reset the dev volume: "
                             "docker compose down && docker volume rm agent-platform_platform_data")
    # Only files named NNN_name.sql are migrations; anything else (e.g. "001_init - Copy.sql") is ignored loudly.
    files = sorted(MIG.glob("*.sql"))
    stray = [f.name for f in files if not re.fullmatch(r"\d{3}_[A-Za-z0-9_]+\.sql", f.name)]
    files = [f for f in files if f.name not in stray]
    if stray:
        print("WARNING ignoring files that are not migrations:", stray)
    dup = {n: [f.name for f in files if f.name[:3] == n] for n, c in collections.Counter(f.name[:3] for f in files).items() if c > 1}
    if dup:
        raise SystemExit(f"duplicate migration numbers (delete the extra file): {dup}")
    print("migrations on disk:", [f.name for f in files], "| already applied:", sorted(done))
    for f in files:
        if f.name in done:
            continue
        print("applying", f.name, "...", flush=True)
        try:
            async with conn.transaction():
                await conn.execute(f.read_text())
                await conn.execute("insert into platform.schema_migrations(name) values($1)", f.name)
        except Exception as e:
            raise SystemExit(f"FAILED while applying {f.name}: {type(e).__name__}: {e}")
        print("applied", f.name)
    await conn.close()

asyncio.run(main())
