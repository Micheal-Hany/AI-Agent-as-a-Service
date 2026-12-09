"""Push the CURRENT default INSTRUCTIONS (scripts/bootstrap.py) into the agents of one or all tenants.
   docker compose run --rm api python /srv/scripts/sync_instructions.py            # all tenants
   docker compose run --rm api python /srv/scripts/sync_instructions.py <tenant_id>
"""
import asyncio, os, sys, asyncpg
from bootstrap import INSTRUCTIONS

async def main(tenant_id=None):
    conn = await asyncpg.connect(os.environ["ADMIN_DATABASE_URL"], statement_cache_size=0, server_settings={"search_path": "platform"})
    q = "update agents set instructions=$1" + (" where tenant_id=$2" if tenant_id else "") + " returning id"
    rows = await conn.fetch(q, INSTRUCTIONS, *([tenant_id] if tenant_id else []))
    print(f"updated {len(rows)} agent(s)")
    await conn.close()

if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else None))
