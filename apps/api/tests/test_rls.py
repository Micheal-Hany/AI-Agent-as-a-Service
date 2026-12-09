"""Tenant isolation: needs the DB up + migrated. Uses ADMIN url to seed, app_user to verify."""
import os, asyncpg, pytest

ADMIN = os.environ.get("ADMIN_DATABASE_URL")
APP = os.environ.get("DATABASE_URL", "").replace("postgresql+asyncpg", "postgresql")
pytestmark = pytest.mark.skipif(not ADMIN or not APP, reason="DB env not set")

async def test_cross_tenant_isolation():
    admin = await asyncpg.connect(ADMIN, server_settings={"search_path": "platform"})
    a = await admin.fetchval("insert into tenants(name) values('A') returning id")
    b = await admin.fetchval("insert into tenants(name) values('B') returning id")
    for t in (a, b):
        await admin.execute("insert into agents(tenant_id,name,instructions) values($1,'x','y')", t)
    app = await asyncpg.connect(APP)
    try:
        async with app.transaction():
            await app.execute("select set_config('app.tenant_id',$1,true)", str(a))
            tids = {r["tenant_id"] for r in await app.fetch("select tenant_id from agents")}
            assert tids == {a}, "tenant A must only see A's rows"
        async with app.transaction():
            n = await app.fetchval("select count(*) from agents")      # no tenant set
            assert n == 0, "no tenant context => zero rows (fail-closed)"
        async with app.transaction():
            await app.execute("select set_config('app.tenant_id',$1,true)", str(a))
            with pytest.raises(asyncpg.PostgresError):
                await app.execute("insert into agents(tenant_id,name,instructions) values($1,'z','z')", b)
    finally:
        await app.close()
        await admin.execute("delete from agents where tenant_id in ($1,$2)", a, b)
        await admin.execute("delete from tenants where id in ($1,$2)", a, b)
        await admin.close()
