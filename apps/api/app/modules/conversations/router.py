from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from app.core.db import tenant_session
from app.core.security import TenantCtx, current_tenant, require_scope
from app.modules.runtime.loop import run_turn

# IMPORTANT: every route opens its own `async with tenant_session(...)` and RETURNS AFTER the block, so the transaction is
# committed BEFORE the response is built/sent. (A yield-dependency would commit AFTER the response is sent on recent FastAPI
# versions, and a fast client could then read data that is not committed yet.)
router = APIRouter(prefix="/v1")

class NewConversation(BaseModel):
    agent_id: str
    channel: str = "api"
    external_user_ref: str | None = None

class NewMessage(BaseModel):
    content: str = Field(min_length=1, max_length=4000)

async def _conversation(db, ctx, cid):
    """Servants only see their own conversations; admins and API keys see all of the tenant's."""
    row = (await db.execute(text("select agent_id, user_id from conversations where id=:i"), {"i": cid})).mappings().first()
    if not row or (ctx.user_id and ctx.role != "admin" and str(row["user_id"]) != ctx.user_id):
        raise HTTPException(404, "conversation not found")
    return row

async def _agent(db, agent_id):
    r = (await db.execute(text("select * from agents where id=:i and status='published'"),
                          {"i": agent_id})).mappings().first()
    if not r:
        raise HTTPException(404, "agent not found or not published")
    return dict(r)

@router.post("/conversations")
async def create_conversation(body: NewConversation, ctx: TenantCtx = Depends(current_tenant)):
    require_scope(ctx, "chat")
    async with tenant_session(ctx.id) as db:
        await _agent(db, body.agent_id)
        r = await db.execute(text(
            "insert into conversations(tenant_id,agent_id,channel,external_user_ref,user_id) "
            "values(:t,:a,:c,:e,cast(:u as uuid)) returning id"),
            {"t": ctx.id, "a": body.agent_id, "c": body.channel, "e": body.external_user_ref, "u": ctx.user_id})
        cid = r.scalar_one()
    return {"conversation_id": str(cid)}

@router.post("/conversations/{cid}/messages")
async def send_message(cid: str, body: NewMessage, ctx: TenantCtx = Depends(current_tenant)):
    require_scope(ctx, "chat")
    async with tenant_session(ctx.id) as db:
        conv = await _conversation(db, ctx, cid)
        agent = await _agent(db, str(conv["agent_id"]))
        res = await run_turn(ctx, db, agent, cid, body.content)
    return {"message_id": res.message_id, "execution_id": res.execution_id,
            "content": res.content, "status": res.status, "needs": None,
            "tools_used": res.tools_used or []}

@router.get("/conversations")
async def list_conversations(ctx: TenantCtx = Depends(current_tenant)):
    require_scope(ctx, "chat")
    async with tenant_session(ctx.id) as db:
        rows = (await db.execute(text(
            "select c.id, c.created_at, (select m.content from messages m where m.conversation_id = c.id and m.role = 'user' "
            "order by m.created_at limit 1) as title from conversations c "
            "where (cast(:u as uuid) is null or c.user_id = cast(:u as uuid)) order by c.created_at desc limit 50"),
            {"u": ctx.user_id})).mappings().all()
    return [{"id": str(r["id"]), "created_at": r["created_at"], "title": (r["title"] or "محادثة جديدة")[:80]} for r in rows]

@router.get("/conversations/{cid}/messages")
async def list_messages(cid: str, ctx: TenantCtx = Depends(current_tenant)):
    async with tenant_session(ctx.id) as db:
        await _conversation(db, ctx, cid)
        rows = (await db.execute(text(
            "select id, role, content, created_at from messages where conversation_id=:c order by created_at"),
            {"c": cid})).mappings().all()
    return [dict(r) for r in rows]

@router.get("/executions/{eid}")
async def get_execution(eid: str, ctx: TenantCtx = Depends(current_tenant)):
    require_scope(ctx, "admin")
    async with tenant_session(ctx.id) as db:
        ex = (await db.execute(text("select * from executions where id=:i"), {"i": eid})).mappings().first()
        if not ex:
            raise HTTPException(404)
        tools = (await db.execute(text(
            "select capability, capability_version, params, policy_decision, policy_reason, "
            "result_summary, error, duration_ms from tool_executions where execution_id=:i order by created_at"),
            {"i": eid})).mappings().all()
    return {"execution": dict(ex), "tool_calls": [dict(t) for t in tools]}
