"""Test server for ui.test.js: real app + real DB, but a scripted LLM. Needs ADMIN_DATABASE_URL, DATABASE_URL, DATA_DATABASE_URL (throwaway DBs)."""
import asyncio, json, os, pathlib, sys
from types import SimpleNamespace as NS
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT / "apps/api"))
import asyncpg, uvicorn
from bootstrap import create_tenant, create_user

async def seed():
    c = await asyncpg.connect(os.environ["ADMIN_DATABASE_URL"], server_settings={"search_path": "platform"})
    old = await c.fetchval("select id from tenants where slug='ui'")
    if old:
        for t in ("tool_executions","executions","messages","conversations","user_sessions","api_keys","agents","users","audit_events"):
            await c.execute(f"delete from {t} where tenant_id=$1", old)
        await c.execute("delete from tenants where id=$1", old)
    async with c.transaction():
        tid, key = await create_tenant(c, "UI Test", "ui")
        await create_user(c, tid, "admin@ui.test", "المسؤول", "admin", [], "Admin-Passw0rd-1")
        await create_user(c, tid, "s1@ui.test", "خادم تالتة بنين", "servant", ["g3_boys"], "Servant-Passw0rd-1")
    await c.close()
asyncio.run(seed())

from app.modules.runtime import loop
async def fake(messages, tools, model):
    mk = lambda content=None, calls=None: NS(choices=[NS(message=NS(content=content, tool_calls=calls))], usage=NS(prompt_tokens=5, completion_tokens=5))
    if messages[-1]["role"] == "tool":
        return mk(content="لقيت الطلاب المسموحين ليك: أحمد سامح واحمد عادل")
    return mk(calls=[NS(id="c1", function=NS(name="search_students", arguments=json.dumps({"name": "احمد"})))])
loop.llm.complete = fake
from app.main import app
uvicorn.run(app, port=int(os.environ.get("UI_TEST_PORT", "8770")), log_level="warning")
