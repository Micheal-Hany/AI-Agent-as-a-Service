"""DEV ONLY: delete test tenants (and ALL their data) except the ones you keep. Dry-run unless --yes.
  docker compose run --rm api python /srv/scripts/prune_tenants.py --keep-slug church          # shows what would be deleted
  docker compose run --rm api python /srv/scripts/prune_tenants.py --keep-slug church --yes    # deletes
"""
import argparse, asyncio, os, asyncpg

TABLES = ("tool_executions", "executions", "messages", "conversations", "user_sessions", "api_keys", "agents", "users", "audit_events")

async def prune(conn, keep_slugs=(), keep_ids=(), yes=False):
    rows = await conn.fetch("select id, name, slug, created_at from tenants order by created_at")
    doomed = [r for r in rows if r["slug"] not in keep_slugs and str(r["id"]) not in keep_ids]
    kept = [r for r in rows if r not in doomed]
    if yes:
        async with conn.transaction():
            for r in doomed:
                for t in TABLES:
                    await conn.execute(f"delete from {t} where tenant_id=$1", r["id"])
                await conn.execute("delete from tenants where id=$1", r["id"])
    return doomed, kept

async def main(a):
    conn = await asyncpg.connect(os.environ["ADMIN_DATABASE_URL"], statement_cache_size=0, server_settings={"search_path": "platform"})
    if not (a.keep_slug or a.keep_id):
        raise SystemExit("refusing to run without --keep-slug/--keep-id (would delete every tenant)")
    doomed, kept = await prune(conn, a.keep_slug, a.keep_id, a.yes)
    print("KEEP:  ", [(str(r["id"])[:8], r["name"], r["slug"]) for r in kept] or "nothing")
    print(("DELETED:" if a.yes else "WOULD DELETE (add --yes):"), [(str(r["id"])[:8], r["name"], r["slug"]) for r in doomed])
    await conn.close()

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep-slug", action="append", default=[]); ap.add_argument("--keep-id", action="append", default=[])
    ap.add_argument("--yes", action="store_true")
    asyncio.run(main(ap.parse_args()))
