"""Apply SQL migrations in order using the ADMIN url. Also creates app_user."""
import asyncio, os, pathlib, asyncpg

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
    for f in sorted(MIG.glob("*.sql")):
        if f.name in done:
            continue
        async with conn.transaction():
            await conn.execute(f.read_text())
            await conn.execute("insert into platform.schema_migrations(name) values($1)", f.name)
        print("applied", f.name)
    await conn.close()

asyncio.run(main())
