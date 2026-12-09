import asyncio, os, pathlib, sys, uuid
import asyncpg, pytest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "scripts"))
from create_user import decode_name   # noqa: E402
from prune_tenants import prune        # noqa: E402

def test_decode_name_handles_ascii_escapes_for_windows_terminals():
    assert decode_name(None, "\\u0627\\u0644\\u0645\\u0633\\u0624\\u0648\\u0644") == "المسؤول"
    assert decode_name("Plain Name", None) == "Plain Name"
    assert decode_name("???", "\\u062e\\u0627\\u062f\\u0645 \\u062a\\u0627\\u0644\\u062a\\u0629") == "خادم تالتة"

@pytest.mark.skipif(not os.environ.get("ADMIN_DATABASE_URL"), reason="DB env not set")
async def test_prune_dry_run_then_delete_keeps_the_chosen_tenant():
    c = await asyncpg.connect(os.environ["ADMIN_DATABASE_URL"], server_settings={"search_path": "platform"})
    tag = uuid.uuid4().hex[:6]
    keep = await c.fetchval("insert into tenants(name,slug) values('prune-keep',$1) returning id", f"keep{tag}")
    junk = await c.fetchval("insert into tenants(name) values('prune-junk') returning id")
    await c.execute("insert into agents(tenant_id,name,instructions) values($1,'a','b')", junk)
    try:
        doomed, kept = await prune(c, keep_slugs=[f"keep{tag}"], yes=False)
        assert junk in [r["id"] for r in doomed] and await c.fetchval("select count(*) from tenants where id=$1", junk) == 1   # dry run
        await prune(c, keep_slugs=[f"keep{tag}"], yes=True)
        assert await c.fetchval("select count(*) from tenants where id=$1", junk) == 0
        assert await c.fetchval("select count(*) from agents where tenant_id=$1", junk) == 0
        assert await c.fetchval("select count(*) from tenants where id=$1", keep) == 1
    finally:
        await c.execute("delete from tenants where id = any($1::uuid[])", [keep, junk])
        await c.close()
