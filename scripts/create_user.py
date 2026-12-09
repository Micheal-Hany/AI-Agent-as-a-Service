"""Create a dashboard user (and optionally set the tenant slug) for an EXISTING tenant.
  docker compose run --rm api python /srv/scripts/create_user.py --tenant-id <id> --set-slug church --email admin@church.local --name-u "\\u0627\\u0644\\u0645\\u0633\\u0624\\u0648\\u0644" --role admin
  docker compose run --rm api python /srv/scripts/create_user.py --slug church --email s1@church.local --name-u "\\u062e\\u0627\\u062f\\u0645 \\u062a\\u0627\\u0644\\u062a\\u0629 \\u0628\\u0646\\u064a\\u0646" --classes g3_boys
Prints the generated password ONCE."""
import argparse, asyncio, os, sys, asyncpg
from bootstrap import create_user

def decode_name(plain, escaped):
    """Windows terminals mangle Arabic on the command line (it arrives as ???). --name-u takes ASCII \\uXXXX escapes instead."""
    if escaped:
        return escaped.encode("ascii").decode("unicode_escape")
    return plain

async def main(a):
    conn = await asyncpg.connect(os.environ["ADMIN_DATABASE_URL"], statement_cache_size=0, server_settings={"search_path": "platform"})
    async with conn.transaction():
        if a.tenant_id and a.set_slug:
            await conn.execute("update tenants set slug=$1 where id=$2", a.set_slug, a.tenant_id)
        tid = a.tenant_id or await conn.fetchval("select id from tenants where slug=$1", a.slug)
        if not tid:
            raise SystemExit("tenant not found (use --tenant-id or --slug)")
        classes = [c for c in (a.classes or "").split(",") if c]
        name = decode_name(a.name, a.name_u)
        uid, pw = await create_user(conn, tid, a.email, name, a.role, classes, a.password)
    print(f"created {a.role} {a.email} (classes: {classes or 'none'})  password: {pw}")
    await conn.close()

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant-id"); ap.add_argument("--slug"); ap.add_argument("--set-slug")
    ap.add_argument("--email", required=True); ap.add_argument("--name"); ap.add_argument("--name-u", help="display name as ASCII \\uXXXX escapes (use this for Arabic on Windows)")
    ap.add_argument("--role", choices=["admin", "servant"], default="servant")
    ap.add_argument("--classes", help="comma separated class ids for servants, e.g. g3_boys,g3_girls")
    ap.add_argument("--password")
    args = ap.parse_args()
    if not (args.name or args.name_u):
        ap.error("give --name or --name-u")
    asyncio.run(main(args))
