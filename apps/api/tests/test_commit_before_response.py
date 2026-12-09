"""Regression: routes must COMMIT before returning (a yield-dependency commits AFTER the response on recent FastAPI,
so a fast client could get 404 'conversation not found' right after creating one). Calls the route functions DIRECTLY and checks
from a second connection immediately after they return."""
import os, uuid, asyncpg, pytest
from types import SimpleNamespace as NS

pytestmark = pytest.mark.skipif(not (os.environ.get("ADMIN_DATABASE_URL") and os.environ.get("CHURCH_ADMIN_URL")
                                     and os.environ.get("DATA_DATABASE_URL")), reason="DB env not set")

async def _admin():
    return await asyncpg.connect(os.environ["ADMIN_DATABASE_URL"], server_settings={"search_path": "platform"})

async def test_conversation_and_message_are_visible_as_soon_as_the_route_returns(monkeypatch, tenant):
    from app.core.security import TenantCtx
    from app.modules.conversations import router as conv
    from app.modules.runtime import loop
    async def fake(messages, tools, model):
        return NS(choices=[NS(message=NS(content="تمام", tool_calls=None))], usage=NS(prompt_tokens=1, completion_tokens=1))
    monkeypatch.setattr(loop.llm, "complete", fake)
    ctx = TenantCtx(id=str(tenant["tid"]), scopes=["chat", "admin"], safe_mode=False)

    out = await conv.create_conversation(conv.NewConversation(agent_id=tenant["agent_id"]), ctx)
    admin = await _admin()
    try:
        assert await admin.fetchval("select count(*) from conversations where id=$1", uuid.UUID(out["conversation_id"])) == 1

        res = await conv.send_message(out["conversation_id"], conv.NewMessage(content="سؤال"), ctx)
        assert await admin.fetchval("select status from executions where id=$1", uuid.UUID(res["execution_id"])) == "done"
        assert await admin.fetchval("select count(*) from messages where conversation_id=$1", uuid.UUID(out["conversation_id"])) == 2
        trace = await conv.get_execution(res["execution_id"], ctx)           # readable immediately too
        assert trace["execution"]["status"] == "done"
    finally:
        await admin.close()

async def test_agent_admin_routes_commit_before_returning(tenant):
    from app.core.security import TenantCtx
    from app.modules.agents import router as ag
    ctx = TenantCtx(id=str(tenant["tid"]), scopes=["admin"], safe_mode=False)
    out = await ag.patch_agent(tenant["agent_id"], ag.AgentPatch(name="renamed"), ctx)
    admin = await _admin()
    try:
        assert out["updated"] == ["name"]
        assert await admin.fetchval("select name from agents where id=$1", uuid.UUID(tenant["agent_id"])) == "renamed"
    finally:
        await admin.close()
