import hashlib, os, pathlib, secrets, asyncpg, pytest

ADMIN = os.environ.get("CHURCH_ADMIN_URL")
FIX = pathlib.Path(__file__).parent / "fixtures"
VIEWS = pathlib.Path(__file__).parents[1] / "data_views/agent_views.sql"

@pytest.fixture(scope="session", autouse=True)
async def seeded():
    if not ADMIN:
        yield
        return
    c = await asyncpg.connect(ADMIN)
    await c.execute("drop schema if exists agent_ro cascade; drop schema public cascade; create schema public;")
    await c.execute("""do $$ begin if not exists (select 1 from pg_roles where rolname='agent_readonly')
        then create role agent_readonly login password 'ro' nosuperuser; end if; end $$;""")
    for f in (FIX / "church_subset.sql", FIX / "church_seed.sql", VIEWS):
        await c.execute(f.read_text())
    await c.close()
    yield



@pytest.fixture
async def tenant():
    admin = await asyncpg.connect(os.environ["ADMIN_DATABASE_URL"], server_settings={"search_path": "platform"})
    tid = await admin.fetchval("insert into tenants(name) values('E2E') returning id")
    aid = await admin.fetchval("insert into agents(tenant_id,name,instructions,status,permission_mode) "
                               "values($1,'a','be brief','published','read_analyze') returning id", tid)
    key = "ak_" + secrets.token_urlsafe(16)
    await admin.execute("insert into api_keys(tenant_id,key_hash,prefix,scopes) values($1,$2,'ak_',$3)",
                        tid, hashlib.sha256(key.encode()).hexdigest(), ["chat", "admin"])
    yield {"key": key, "agent_id": str(aid), "tid": tid}
    for tbl in ("tool_executions", "executions", "messages", "conversations", "api_keys", "agents", "audit_events"):
        await admin.execute(f"delete from {tbl} where tenant_id=$1", tid)
    await admin.execute("delete from tenants where id=$1", tid)
    await admin.close()
